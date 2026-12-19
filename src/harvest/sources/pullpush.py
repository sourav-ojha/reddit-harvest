"""PullPush.io: second archive. In our 2026-12-19 test its newest r/python post was ~67 days old and one
request took 30 s, so it is a fallback for OLD history only (the service tags results accordingly)."""
from __future__ import annotations

from typing import Any

import httpx

from ..core.models import SourceResult, Status
from .base import Source


class PullPush(Source):
    name = "pullpush"
    capabilities = frozenset({"posts_search", "posts_ids", "comments_flat"})
    #: do not use this source for windows newer than this many days (it lags badly)
    min_age_days = 30

    def __init__(self, client: httpx.Client, base_url: str, min_interval_s: float = 4.0, **kw: Any):
        super().__init__(client, min_interval_s, **kw)
        self.base = base_url.rstrip("/")

    def fetch(self, kind: str, params: dict[str, Any]) -> SourceResult:
        if kind == "posts_search":
            return self._search("submission", kind, params)
        if kind == "comments_flat":
            return self._search("comment", kind, params)
        if kind == "posts_ids":
            got, fail = self._get_json(kind, f"{self.base}/submission/", {"ids": ",".join(params["ids"])})
            return fail or SourceResult(Status.OK, self.name, kind, items=got["body"].get("data") or [], latency_ms=got["latency_ms"])
        return SourceResult(Status.SKIPPED, self.name, kind, message="unsupported kind")

    def _search(self, what: str, kind: str, p: dict[str, Any]) -> SourceResult:
        query = {
            "subreddit": p.get("subreddit"), "author": p.get("author"), "q": p.get("query"),
            "after": p.get("after"), "before": p.get("before"),
            "sort": p.get("sort", "desc"), "size": min(int(p.get("limit", 100)), 100),
        }
        if what == "comment":
            query["link_id"] = p.get("link_id")
        got, fail = self._get_json(kind, f"{self.base}/{what}/", query)
        if fail:
            return fail
        return SourceResult(
            Status.OK, self.name, kind, items=got["body"].get("data") or [], latency_ms=got["latency_ms"],
            meta={"min_age_days": self.min_age_days},
        )
