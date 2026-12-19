"""Typed results shared by sources, router and service."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Status(str, Enum):
    OK = "ok"
    PARTIAL = "partial"          # some data, stopped early (budget, rate limit, ...)
    RATE_LIMITED = "rate_limited"
    BLOCKED = "blocked"          # wall / captcha / 403 block page
    ERROR = "error"              # network error, 5xx, bad payload
    SKIPPED = "skipped"          # breaker open / capability missing


@dataclass
class SourceResult:
    status: Status
    source: str
    kind: str
    items: list[dict[str, Any]] = field(default_factory=list)
    message: str = ""
    latency_ms: int = 0
    retry_after_s: float | None = None
    meta: dict[str, Any] = field(default_factory=dict)
    #: False when the attempt never left the machine (e.g. our own pacer refused the slot).
    network: bool = True

    @property
    def ok(self) -> bool:
        return self.status in (Status.OK, Status.PARTIAL)


@dataclass
class Attempt:
    source: str
    status: str
    message: str = ""
    latency_ms: int = 0
    items: int = 0
    network: bool = False
    retry_after_s: float | None = None

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "source": self.source,
            "status": self.status,
            "message": self.message,
            "latency_ms": self.latency_ms,
            "items": self.items,
        }
        if self.retry_after_s:
            d["retry_after_s"] = round(self.retry_after_s)
        return d


@dataclass
class Routed:
    """Outcome of routing one request through the source chain."""

    result: SourceResult | None
    attempts: list[Attempt]

    @property
    def ok(self) -> bool:
        return self.result is not None and self.result.ok

    @property
    def requests(self) -> int:
        """Real network requests this routing made (pacer refusals and skipped sources do not count)."""
        return sum(1 for a in self.attempts if a.network)

    @property
    def retry_after_s(self) -> float | None:
        vals = [a.retry_after_s for a in self.attempts if a.retry_after_s]
        return max(vals) if vals else None

    @property
    def source(self) -> str | None:
        return self.result.source if self.result else None

    @property
    def items(self) -> list[dict[str, Any]]:
        return self.result.items if self.result else []

    def failure_summary(self) -> str:
        return "; ".join(f"{a.source}:{a.status}" + (f"({a.message})" if a.message else "") for a in self.attempts)
