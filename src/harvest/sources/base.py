"""Source adapter base: shared HTTP, pacing and wall handling. Subclasses only map kinds -> URLs."""
from __future__ import annotations

import time
from typing import Any

import httpx

from ..core import detect
from ..core.limiter import Pacer
from ..core.models import SourceResult, Status


class Source:
    name = "base"
    #: request kinds this source can serve
    capabilities: frozenset[str] = frozenset()

    def __init__(self, client: httpx.Client, min_interval_s: float, max_wait_s: float = 30.0, pacer: Pacer | None = None):
        self.client = client
        self.pacer = pacer or Pacer(min_interval_s)
        self.max_wait_s = max_wait_s

    # -- to implement ---------------------------------------------------------------------------
    def fetch(self, kind: str, params: dict[str, Any]) -> SourceResult:  # pragma: no cover - interface
        raise NotImplementedError

    # -- shared ---------------------------------------------------------------------------------
    def _get_json(self, kind: str, url: str, query: dict[str, Any]) -> tuple[Any | None, SourceResult | None]:
        """GET -> (json, None) on success, or (None, failure SourceResult). Never raises on HTTP issues."""
        query = {k: v for k, v in query.items() if v is not None and v != ""}
        if not self.pacer.acquire(max_wait_s=self.max_wait_s):
            wait = self.pacer.wait_time()
            return None, SourceResult(
                Status.RATE_LIMITED, self.name, kind, network=False, retry_after_s=wait,
                message=f"pacer: {self.name} is cooling down; retry in ~{wait:.0f}s (no request was sent)",
            )
        t0 = time.monotonic()
        try:
            resp = self.client.get(url, params=query)
        except httpx.HTTPError as e:
            return None, SourceResult(
                Status.ERROR, self.name, kind, message=f"{type(e).__name__}: {e}"[:200],
                latency_ms=int((time.monotonic() - t0) * 1000),
            )
        latency = int((time.monotonic() - t0) * 1000)
        wall = detect.classify(resp.status_code, dict(resp.headers), resp.content)
        if wall:
            status = {"blocked": Status.BLOCKED, "captcha": Status.BLOCKED, "rate_limit": Status.RATE_LIMITED,
                      "slow_down": Status.RATE_LIMITED}.get(wall.kind, Status.ERROR)
            message = f"{wall.kind}: {wall.message}"
            penalty = wall.retry_after_s
            if wall.kind == "slow_down" and any(k in query for k in ("query", "title", "selftext", "body")):
                # archive refuses expensive full-text queries (e.g. very active subreddit); not a true rate limit
                message = f"query_rejected: {wall.message}"
                penalty = 3.0
            if penalty:
                self.pacer.penalize(penalty)
            return None, SourceResult(
                status, self.name, kind, message=message, latency_ms=latency,
                retry_after_s=wall.retry_after_s, meta={"wall": wall.kind, "hard": wall.counts_for_breaker},
            )
        try:
            body = resp.json()
        except ValueError:
            return None, SourceResult(Status.ERROR, self.name, kind, message="invalid JSON", latency_ms=latency)
        # honour server-provided reset hints when present (Arctic Shift sends x-ratelimit-reset)
        remaining = resp.headers.get("x-ratelimit-remaining")
        reset = resp.headers.get("x-ratelimit-reset")
        if remaining is not None and reset and remaining.isdigit() and int(remaining) <= 1:
            try:
                self.pacer.penalize(min(float(reset), 120.0))
            except ValueError:
                pass
        return {"body": body, "latency_ms": latency}, None
