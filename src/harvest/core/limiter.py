"""Thread-safe pacing: minimum interval between requests, plus penalties from server hints."""
from __future__ import annotations

import threading
import time
from collections.abc import Callable


class Pacer:
    """Allows one request per `min_interval_s`. `penalize()` pushes the next slot out further."""

    def __init__(
        self,
        min_interval_s: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.min_interval_s = min_interval_s
        self._clock = clock
        self._sleep = sleep
        self._next_slot = 0.0
        self._lock = threading.Lock()

    def wait_time(self) -> float:
        return max(0.0, self._next_slot - self._clock())

    def acquire(self, max_wait_s: float | None = None) -> bool:
        """Block until a slot is free. Returns False (without waiting) if it would exceed max_wait_s."""
        with self._lock:
            now = self._clock()
            wait = max(0.0, self._next_slot - now)
            if max_wait_s is not None and wait > max_wait_s:
                return False
            self._next_slot = max(self._next_slot, now) + self.min_interval_s
        if wait > 0:
            self._sleep(wait)
        return True

    def penalize(self, seconds: float) -> None:
        with self._lock:
            self._next_slot = max(self._next_slot, self._clock() + seconds)


class SharedPacer(Pacer):
    """The same pacing, kept in the database: command line, MCP servers, dashboard and research runs share one queue per
    archive instead of each keeping its own."""

    def __init__(self, source: str, min_interval_s: float, store, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        super().__init__(min_interval_s, clock, sleep)
        self.source, self.store = source, store

    def wait_time(self) -> float:
        return self.store.source_slot_wait(self.source, self._clock())

    def acquire(self, max_wait_s: float | None = None) -> bool:
        wait = self.store.reserve_source_slot(self.source, self.min_interval_s, self._clock(), max_wait_s)
        if wait is None:
            return False
        if wait > 0:
            self._sleep(wait)
        return True

    def penalize(self, seconds: float) -> None:
        self.store.push_source_slot(self.source, self._clock() + seconds)
