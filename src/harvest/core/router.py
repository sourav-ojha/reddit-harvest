"""Capability router: try sources in preference order, skip open breakers, record every attempt."""
from __future__ import annotations

from typing import Any

from ..sources.base import Source
from .breaker import Breakers
from .models import Attempt, Routed, SourceResult, Status


class Router:
    def __init__(self, sources: dict[str, Source], routes: dict[str, list[str]], breakers: Breakers, repo: Any):
        self.sources = sources
        self.routes = routes
        self.breakers = breakers
        self.repo = repo

    def fetch(
        self,
        kind: str,
        params: dict[str, Any],
        accept: callable | None = None,
        only: list[str] | None = None,
    ) -> Routed:
        """Return the first usable result. `accept(source_name, params)` can veto a source for this request
        (e.g. PullPush for recent windows). `only` restricts the chain."""
        attempts: list[Attempt] = []
        order = [s for s in self.routes.get(kind, []) if (only is None or s in only)]
        if not order:
            return Routed(None, [Attempt("-", "skipped", f"no source configured for {kind}")])
        for name in order:
            src = self.sources.get(name)
            if src is None or kind not in src.capabilities:
                attempts.append(Attempt(name, Status.SKIPPED.value, "capability missing"))
                continue
            if accept is not None and not accept(name, params):
                attempts.append(Attempt(name, Status.SKIPPED.value, "not suitable for this request"))
                continue
            key = f"{name}:{kind}"
            allowed, why = self.breakers.allow(key)
            if not allowed:
                attempts.append(Attempt(name, Status.SKIPPED.value, why))
                continue
            res: SourceResult = src.fetch(kind, params)
            self.repo.log_fetch(name, kind, res.status.value, res.latency_ms, len(res.items), res.message, params)
            attempts.append(Attempt(name, res.status.value, res.message, res.latency_ms, len(res.items),
                                    network=res.network, retry_after_s=res.retry_after_s))
            if res.ok:
                self.breakers.success(key)
                return Routed(res, attempts)
            if res.status == Status.RATE_LIMITED:
                continue  # pacing problem: not a source failure, but try the next source
            hard = bool(res.meta.get("hard")) and res.status == Status.BLOCKED
            self.breakers.failure(key, res.message, hard=hard)
        return Routed(None, attempts)
