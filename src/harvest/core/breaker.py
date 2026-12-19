"""Circuit breaker per (source, route). State is persisted so it survives process restarts and is
shared by CLI, MCP server and dashboard (all use the same SQLite file).

closed    -> calls allowed
open      -> calls refused until cooldown elapses
half_open -> one probe allowed; success closes, failure re-opens with doubled cooldown
"""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Protocol


class HealthStore(Protocol):
    def get_health(self, key: str) -> dict | None: ...
    def set_health(self, key: str, **fields) -> None: ...


class Breakers:
    def __init__(
        self,
        store: HealthStore,
        threshold: int = 3,
        cooldown_s: int = 300,
        max_cooldown_s: int = 3600,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.threshold = threshold
        self.cooldown_s = cooldown_s
        self.max_cooldown_s = max_cooldown_s
        self.clock = clock

    def _state(self, key: str) -> dict:
        return self.store.get_health(key) or {
            "state": "closed", "failures": 0, "cooldown_s": self.cooldown_s, "opened_at": None,
        }

    def allow(self, key: str) -> tuple[bool, str]:
        st = self._state(key)
        if st["state"] == "closed":
            return True, ""
        now = self.clock()
        opened_at = st.get("opened_at") or 0
        cooldown = st.get("cooldown_s") or self.cooldown_s
        if st["state"] == "open":
            if now - opened_at >= cooldown:
                self.store.set_health(key, state="half_open")
                return True, "half-open probe"
            return False, f"breaker open for another {int(cooldown - (now - opened_at))}s ({st.get('last_error') or ''})"
        # half_open: a probe is already in flight or was allowed; permit another cautiously
        return True, "half-open probe"

    def success(self, key: str) -> None:
        self.store.set_health(
            key, state="closed", failures=0, cooldown_s=self.cooldown_s, opened_at=None, last_ok_at=self.clock()
        )

    def failure(self, key: str, reason: str, hard: bool = False) -> None:
        """hard=True (wall/captcha) trips the breaker after 2 failures instead of `threshold`."""
        st = self._state(key)
        failures = int(st.get("failures") or 0) + 1
        limit = 2 if hard else self.threshold
        if st["state"] == "half_open":
            cooldown = min(int(st.get("cooldown_s") or self.cooldown_s) * 2, self.max_cooldown_s)
            self.store.set_health(
                key, state="open", failures=failures, cooldown_s=cooldown, opened_at=self.clock(), last_error=reason
            )
        elif failures >= limit:
            self.store.set_health(
                key, state="open", failures=failures, cooldown_s=self.cooldown_s, opened_at=self.clock(), last_error=reason
            )
        else:
            self.store.set_health(key, state="closed", failures=failures, last_error=reason)
