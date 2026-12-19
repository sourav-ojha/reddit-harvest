"""Arctic Shift (https://arctic-shift.photon-reddit.com): keyless Reddit archive. No uptime guarantee.

Notes learned from live tests (2026-12-19):
  * `title`/`selftext`/`query` full-text params only work when scoped by `subreddit` or `author`, and are
    rejected ("Timeout") for very active subreddits such as r/python.
  * rate-limit headers: only `x-ratelimit-reset` is sent (no `-remaining`).
  * score / num_comments are ingest-time snapshots: fresh posts often show 0 comments.
"""
from __future__ import annotations

from typing import Any

import httpx

from ..core.models import SourceResult, Status
from ..normalize import flatten_comment_tree
from .base import Source


class ArcticShift(Source):
    name = "arctic"
    capabilities = frozenset({"posts_search", "posts_ids", "comments_tree", "comments_flat", "subreddits_search"})

    def __init__(self, client: httpx.Client, base_url: str, min_interval_s: float = 2.0, **kw: Any):
        super().__init__(client, min_interval_s, **kw)
        self.base = base_url.rstrip("/")

    def fetch(self, kind: str, params: dict[str, Any]) -> SourceResult:
        if kind == "posts_search":
            return self._search("posts", kind, params)
        if kind == "comments_flat":
            return self._search("comments", kind, params)
        if kind == "posts_ids":
            got, fail = self._get_json(kind, f"{self.base}/posts/ids", {"ids": ",".join(params["ids"])})
            return fail or self._ok(kind, got, got["body"].get("data") or [])
        if kind == "subreddits_search":
            got, fail = self._get_json(
                kind, f"{self.base}/subreddits/search",
                {"subreddit_prefix": params.get("prefix"), "limit": params.get("limit", 10)},
            )
            return fail or self._ok(kind, got, got["body"].get("data") or [])
        if kind == "comments_tree":
            return self._tree(kind, params)
        return SourceResult(Status.SKIPPED, self.name, kind, message="unsupported kind")

    # ------------------------------------------------------------------------------------------
    def _ok(self, kind: str, got: dict[str, Any], items: list[dict[str, Any]], **meta: Any) -> SourceResult:
        return SourceResult(Status.OK, self.name, kind, items=items, latency_ms=got["latency_ms"], meta=meta)

    def _search(self, what: str, kind: str, p: dict[str, Any]) -> SourceResult:
        query = {
            "subreddit": p.get("subreddit"), "author": p.get("author"),
            "after": p.get("after"), "before": p.get("before"),
            "sort": p.get("sort", "desc"), "limit": min(int(p.get("limit", 100)), 100),
        }
        if what == "posts":
            query["query"] = p.get("query")
        else:
            query["link_id"] = p.get("link_id")
            query["body"] = p.get("query")
        got, fail = self._get_json(kind, f"{self.base}/{what}/search", query)
        if fail:
            return fail
        return self._ok(kind, got, got["body"].get("data") or [])

    def _tree(self, kind: str, p: dict[str, Any]) -> SourceResult:
        post_id = p["post_id"]
        got, fail = self._get_json(
            kind, f"{self.base}/comments/tree",
            {"link_id": f"t3_{post_id}", "limit": min(int(p.get("limit", 2000)), 25000)},
        )
        if fail:
            return fail
        nodes = got["body"].get("data") or []
        flat, more = flatten_comment_tree(nodes, post_id)
        return SourceResult(
            Status.PARTIAL if more else Status.OK, self.name, kind, items=flat, latency_ms=got["latency_ms"],
            message=f"{more} comments collapsed ('more' stubs)" if more else "",
            meta={"collapsed": more, "normalized": True},
        )
