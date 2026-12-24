"""Service layer: the one API used by CLI, MCP server and (via the DB) the dashboard.

Local-first: reads come from SQLite; the network is used only to fill gaps (windows not yet fetched,
or fetched too recently to be trusted), and every response says where data came from and how complete it is.
"""
from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

import httpx

from .config import Settings
from .core.breaker import Breakers
from .core.limiter import SharedPacer
from .core.models import Routed
from .core.router import Router
from .normalize import normalize_comment, normalize_post, normalize_subreddit, reddit_url
from .sources.arctic import ArcticShift
from .service_eval import EvalService
from .service_insights import InsightsService
from .service_p35 import Phase35Service
from .service_ws import WorkspaceService
from .store.repo_ws import norm_sub
from .sources.pullpush import PullPush
from .store.repo import QueryRejected, Repo
from .timeutil import iso, parse_when

DAY = 86400


class HarvestService(Phase35Service, WorkspaceService, InsightsService, EvalService):
    def __init__(
        self,
        settings: Settings | None = None,
        repo: Repo | None = None,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.s = settings or Settings()
        if repo is None:
            self.s.ensure_dirs()
            repo = Repo(self.s.db_path)
        self.repo = repo
        self.clock = clock
        self.client = client or httpx.Client(
            headers={"User-Agent": self.s.user_agent}, timeout=self.s.http_timeout_s, follow_redirects=False
        )
        self.sources = {
            "arctic": ArcticShift(self.client, self.s.arctic_base, self.s.arctic_min_interval_s,
                                  pacer=SharedPacer("arctic", self.s.arctic_min_interval_s, repo)),
            "pullpush": PullPush(self.client, self.s.pullpush_base, self.s.pullpush_min_interval_s,
                                 pacer=SharedPacer("pullpush", self.s.pullpush_min_interval_s, repo)),
        }
        self.breakers = Breakers(
            repo, self.s.breaker_threshold, self.s.breaker_cooldown_s, self.s.breaker_max_cooldown_s, clock
        )
        self.router = Router(self.sources, self.s.routes, self.breakers, repo)
        self.ensure_default_taxonomies()

    # ================================================================================ helpers ==
    def _now(self) -> int:
        return int(self.clock())

    def _accept(self, source: str, params: dict[str, Any]) -> bool:
        """PullPush lags badly: never let it answer for recent windows (it would look 'complete' but be stale)."""
        if source == "pullpush":
            window_end = params.get("before")
            if window_end is None:
                return False
            return int(window_end) <= self._now() - PullPush.min_age_days * DAY
        return True

    @staticmethod
    def _scope(subreddit: str | None, author: str | None, query: str | None) -> str:
        return f"posts|sub={(subreddit or '').lower()}|author={(author or '').lower()}|q={(query or '').strip().lower()}"

    def _compact_post(self, p: dict[str, Any], snippet_chars: int = 300) -> dict[str, Any]:
        text = (p.get("selftext") or "").strip()
        return {
            "id": p["id"],
            "subreddit": p["subreddit"],
            "title": p["title"],
            "author": p["author"],
            "score": p["score"],
            "num_comments": p["num_comments"],
            "created": iso(p["created_utc"]),
            "age_days": round((self._now() - (p["created_utc"] or 0)) / DAY, 1),
            "snippet": text[:snippet_chars] + ("…" if len(text) > snippet_chars else ""),
            "removed": bool(p["is_removed"]),
            "url": reddit_url(p.get("permalink")),
            "comments_stored": p.get("comments_stored"),
            "source": p.get("source"),
        }

    # ===================================================================== posts: fill + search ==
    def _fill_posts(
        self, scope: str, gap: tuple[int, int], filters: dict[str, Any], direction: str, budget: int, info: dict[str, Any]
    ) -> int:
        """Fetch one gap page by page. Records coverage for what was actually retrieved. Returns requests used."""
        lo, hi = gap
        used = 0
        page = self.s.page_size
        seen_before: set[str] = set()
        while used < budget and lo <= hi:
            params = {**filters, "after": lo, "before": hi, "sort": direction, "limit": page}
            routed: Routed = self.router.fetch("posts_search", params, accept=self._accept)
            used += routed.requests
            if routed.retry_after_s:
                info["retry_after_s"] = max(info.get("retry_after_s") or 0, routed.retry_after_s)
            info["attempts"].extend(a.as_dict() for a in routed.attempts)
            if not routed.ok:
                info["partial"] = True
                info["errors"].append(routed.failure_summary())
                if filters.get("query") and any("query_rejected" in a.message for a in routed.attempts):
                    info["query_rejected"] = True
                break
            src = routed.source
            posts = [normalize_post(r) for r in routed.items]
            posts = [p for p in posts if p["id"]]
            self.repo.upsert_posts(posts, src, self._now())
            info["fetched_posts"] += len(posts)
            if src not in info["sources"]:
                info["sources"].append(src)
            if len(routed.items) < page:
                self.repo.add_coverage(scope, lo, hi, src, len(posts), self._now())
                return used  # whole remaining gap covered
            created = [p["created_utc"] for p in posts]
            ids = {p["id"] for p in posts}
            if ids <= seen_before:  # no progress guard
                info["partial"] = True
                break
            seen_before |= ids
            if direction == "desc":
                edge = min(created)
                self.repo.add_coverage(scope, edge + 1, hi, src, len(posts), self._now())
                hi = edge
            else:
                edge = max(created)
                self.repo.add_coverage(scope, lo, edge - 1, src, len(posts), self._now())
                lo = edge
        if lo <= hi and used >= budget:
            info["partial"] = True
            info["notes"].append(
                f"stopped at request budget ({budget}); still uncovered: {iso(lo)} .. {iso(hi)} — call again to "
                "continue, or raise max_requests (<=10)")
        return used

    def search_posts(
        self,
        query: str | None = None,
        subreddit: str | None = None,
        author: str | None = None,
        after: Any = None,
        before: Any = None,
        sort: str = "new",
        limit: int = 25,
        min_score: int | None = None,
        max_age_hours: float | None = None,
        local_only: bool = False,
        max_requests: int | None = None,
        snippet_chars: int = 300,
    ) -> dict[str, Any]:
        now = self._now()
        subreddit = subreddit.removeprefix("r/") if subreddit else None
        before_ts = parse_when(before, now, now)
        after_ts = parse_when(after, before_ts - 30 * DAY, now)
        if after_ts > before_ts:
            raise ValueError("after must be earlier than before")
        budget = min(max_requests or self.s.default_max_requests, self.s.hard_max_requests)
        max_age_s = int((max_age_hours if max_age_hours is not None else self.s.default_max_age_s / 3600) * 3600)
        info: dict[str, Any] = {
            "requests": 0, "fetched_posts": 0, "sources": [], "attempts": [], "errors": [], "notes": [],
            "partial": False, "local_only": local_only,
        }
        scoped = bool(subreddit or author)
        if not local_only and not scoped:
            info["notes"].append("remote search needs a subreddit or author scope; answered from local store only")
        if not local_only and scoped:
            direction = "desc" if sort == "new" else "asc"
            base = {"subreddit": subreddit, "author": author}
            scope_noq = self._scope(subreddit, author, None)
            covered_by_full = not self.repo.gaps(scope_noq, after_ts, before_ts, now, max_age_s, self.s.archive_lag_s)
            if query and covered_by_full:
                info["notes"].append("window fully stored locally; text search done by local full-text index")
            else:
                scope = self._scope(subreddit, author, query)
                gaps = self.repo.gaps(scope, after_ts, before_ts, now, max_age_s, self.s.archive_lag_s)
                gaps.sort(key=lambda g: g[1], reverse=(direction == "desc"))
                for gap in gaps:
                    if info["requests"] >= budget:
                        info["partial"] = True
                        info["notes"].append("request budget reached; remaining windows not fetched")
                        break
                    info["requests"] += self._fill_posts(scope, gap, {**base, "query": query}, direction,
                                                        budget - info["requests"], info)
                    if info.get("query_rejected"):
                        break
                if info.get("query_rejected"):
                    info["notes"].append(
                        "archive rejected the full-text query (usually: subreddit too active). "
                        "Fetching the window without the query and searching locally instead."
                    )
                    info["query_rejected"] = False
                    info["errors"].clear()
                    gaps = self.repo.gaps(scope_noq, after_ts, before_ts, now, max_age_s, self.s.archive_lag_s)
                    for gap in sorted(gaps, key=lambda g: g[1], reverse=True):
                        if info["requests"] >= budget:
                            info["partial"] = True
                            break
                        info["requests"] += self._fill_posts(scope_noq, gap, base, "desc", budget - info["requests"], info)
        rows = self.repo.query_posts(
            subreddit=subreddit, author=author, after=after_ts, before=before_ts, text=query, sort=sort,
            limit=min(limit, 200), min_score=min_score,
        )
        items = [self._compact_post(r, snippet_chars) for r in rows]
        if info["partial"] and sort != "new":
            info["notes"].append(f"ranking by '{sort}' covers only the posts fetched so far, not the whole window")
        return {
            "count": len(items),
            "items": items,
            "window": {"after": iso(after_ts), "before": iso(before_ts)},
            "provenance": self._provenance(info),
        }

    def _provenance(self, info: dict[str, Any]) -> dict[str, Any]:
        notes = list(info["notes"])
        notes.append(
            "Archive data lags ~1-3 days; score and num_comments are ingest-time snapshots "
            "(fresh posts often show 0 comments)."
        )
        return {
            "status": "partial" if info["partial"] or info["errors"] else "ok",
            "requests_made": info["requests"],
            "new_or_updated_posts": info["fetched_posts"],
            "sources_used": info["sources"],
            "errors": info["errors"],
            "attempts": info["attempts"][-6:],
            "notes": notes,
            **({"retry_after_s": round(info["retry_after_s"])} if info.get("retry_after_s") else {}),
        }

    # ===================================================================================== post ==
    def _ensure_post(self, post_id: str) -> tuple[dict[str, Any] | None, str | None]:
        post = self.repo.get_post(post_id)
        if post:
            return post, None
        routed = self.router.fetch("posts_ids", {"ids": [post_id]}, accept=lambda s, p: s != "pullpush")
        if not routed.ok or not routed.items:
            return None, routed.failure_summary() or "not found in any source"
        rows = [normalize_post(r) for r in routed.items]
        self.repo.upsert_posts(rows, routed.source, self._now())
        return self.repo.get_post(post_id), None

    def get_post(self, post_id: str, comments: int = 20, max_chars: int = 4000, comment_chars: int = 600) -> dict[str, Any]:
        post_id = post_id.removeprefix("t3_")
        post, err = self._ensure_post(post_id)
        if not post:
            return {"error": f"post {post_id} not available", "detail": err}
        text = post["selftext"] or ""
        out = self._compact_post(post, snippet_chars=0)
        out.pop("snippet", None)
        out["selftext"] = text[:max_chars] + ("…[truncated]" if len(text) > max_chars else "")
        out["comments_fetched"] = bool(post["comments_fetched_at"])
        if comments:
            rows = self.repo.get_comments(post_id, limit=comments, order="score")
            for r in rows:
                body = r["body"] or ""
                r["body"] = body[:comment_chars] + ("…" if len(body) > comment_chars else "")
                r["created"] = iso(r.pop("created_utc"))
            out["top_comments"] = rows
            if not post["comments_fetched_at"]:
                out["hint"] = "comments not stored yet — call fetch_comments(post_id) to pull them"
        return out

    def fetch_comments(
        self, post_id: str, force: bool = False, max_age_hours: float | None = None, limit: int = 2000
    ) -> dict[str, Any]:
        post_id = post_id.removeprefix("t3_")
        now = self._now()
        post, err = self._ensure_post(post_id)
        if not post:
            return {"error": f"post {post_id} not available", "detail": err}
        max_age_s = int((max_age_hours if max_age_hours is not None else self.s.default_max_age_s / 3600) * 3600)
        fetched_at = post["comments_fetched_at"]
        if fetched_at and not force:
            trusted = (now - fetched_at <= max_age_s) or (fetched_at - post["created_utc"] >= self.s.archive_lag_s)
            if trusted:
                return self._comment_summary(post_id, cached=True, notes=["served from local store"])
        info: dict[str, Any] = {"attempts": [], "notes": []}
        routed = self.router.fetch("comments_tree", {"post_id": post_id, "limit": limit})
        info["attempts"] += [a.as_dict() for a in routed.attempts]
        items: list[dict[str, Any]] = []
        collapsed = 0
        if routed.ok:
            items = routed.items
            collapsed = routed.result.meta.get("collapsed", 0)
            src = routed.source
        else:
            flat = self.router.fetch("comments_flat", {"link_id": post_id, "limit": 100, "sort": "asc",
                                                      "before": post["created_utc"] + 7 * DAY, "after": post["created_utc"] - 1},
                                     accept=self._accept)
            info["attempts"] += [a.as_dict() for a in flat.attempts]
            if not flat.ok:
                return {"error": "could not fetch comments from any source", "attempts": info["attempts"]}
            items = [normalize_comment(r, post_id=post_id) for r in flat.items]
            src = flat.source
            info["notes"].append("tree endpoint unavailable; used flat comment search (max 100, depth unknown)")
        self.repo.upsert_comments(items, src, now)
        self.repo.mark_comments_fetched(post_id, now)
        notes = info["notes"]
        if collapsed:
            notes.append(f"{collapsed} comments were collapsed by the source ('more' stubs) and are NOT stored")
        if now - post["created_utc"] < self.s.archive_lag_s:
            notes.append("post is newer than the archive lag: comment set is likely incomplete; re-fetch later with force=true")
        return self._comment_summary(post_id, cached=False, notes=notes, attempts=info["attempts"], source=src)

    def _comment_summary(self, post_id: str, cached: bool, notes: list[str], attempts=None, source=None) -> dict[str, Any]:
        post = self.repo.get_post(post_id)
        stored = self.repo.conn.execute("SELECT COUNT(*) FROM comments WHERE post_id=?", (post_id,)).fetchone()[0]
        reported = post["num_comments"] or 0
        return {
            "post_id": post_id,
            "title": post["title"],
            "comments_stored": stored,
            "num_comments_reported_by_archive": reported,
            "completeness": (round(min(stored / reported, 1.0), 2) if reported else None),
            "from_cache": cached,
            "source": source or post.get("source"),
            "notes": notes,
            "attempts": attempts or [],
        }

    # ============================================================================= subreddits ==
    def find_subreddits(self, names: list[str] | None = None, prefix: str | None = None,
                        check_activity: bool = True, max_age_days: float = 7,
                        max_requests: int = 12) -> dict[str, Any]:
        """Vet subreddit names. Cost control: known subs cost 0 requests; activity is read from locally
        stored posts when they are fresh (<3d); otherwise at most `max_requests` network calls in total."""
        out: list[dict[str, Any]] = []
        errors: list[str] = []
        now = self._now()
        used = 0
        budget = max(0, min(max_requests, self.s.hard_max_requests * 3))
        skipped = 0
        for raw in names or []:
            name = raw.removeprefix("r/").strip()
            sub = self.repo.get_subreddit(name)
            if not sub or now - (sub["fetched_at"] or 0) > max_age_days * DAY:
                if used >= budget:
                    out.append({"query": name, "found": bool(sub), "skipped": "request budget reached; call again"})
                    skipped += 1
                    continue
                routed = self.router.fetch("subreddits_search", {"prefix": name, "limit": 5})
                used += routed.requests
                if routed.ok:
                    for r in routed.items:
                        n = normalize_subreddit(r)
                        if n["name_lc"]:
                            self.repo.upsert_subreddit(n, routed.source, now)
                    sub = self.repo.get_subreddit(name)
                else:
                    errors.append(f"{name}: {routed.failure_summary()}")
            entry: dict[str, Any] = {"query": name, "found": bool(sub and sub["name_lc"] == name.lower())}
            if entry["found"]:
                entry.update({k: sub[k] for k in ("name", "title", "public_description", "subscribers")})
                if check_activity:
                    last = self._local_last_post(sub["name"])
                    if last and last["age_days"] <= 3:
                        entry["last_post"], entry["activity_from"] = last, "local"
                    elif used < budget:
                        before = used
                        entry["last_post"], n_req = self._last_post(sub["name"])
                        used += n_req
                        entry["activity_from"] = "fetched" if used > before else "none"
                    else:
                        entry["last_post"] = last
                        entry["activity_from"] = "local-stale" if last else "skipped (budget)"
            out.append(entry)
        if prefix:
            routed = self.router.fetch("subreddits_search", {"prefix": prefix, "limit": 15})
            used += routed.requests
            cands = []
            if routed.ok:
                for r in routed.items:
                    n = normalize_subreddit(r)
                    self.repo.upsert_subreddit(n, routed.source, now)
                    cands.append({k: n[k] for k in ("name", "title", "public_description", "subscribers")})
                cands.sort(key=lambda c: -(c["subscribers"] or 0))
            else:
                errors.append(f"prefix {prefix}: {routed.failure_summary()}")
            out.append({"prefix": prefix, "candidates": cands})
        res: dict[str, Any] = {"results": out, "errors": errors, "requests_made": used}
        if skipped:
            res["notes"] = [f"{skipped} name(s) not checked: request budget {budget} reached. Call again for the rest."]
        return res

    def _local_last_post(self, subreddit: str) -> dict[str, Any] | None:
        rows = self.repo.query_posts(subreddit=subreddit, sort="new", limit=1)
        if not rows:
            return None
        p = rows[0]
        return {"created": iso(p["created_utc"]), "age_days": round((self._now() - p["created_utc"]) / DAY, 1),
                "title": (p["title"] or "")[:100]}

    def _last_post(self, subreddit: str) -> tuple[dict[str, Any] | None, int]:
        routed = self.router.fetch("posts_search", {"subreddit": subreddit, "sort": "desc", "limit": 1}, accept=self._accept)
        if not routed.ok or not routed.items:
            return None, routed.requests
        p = normalize_post(routed.items[0])
        self.repo.upsert_posts([p], routed.source, self._now())
        age = round((self._now() - p["created_utc"]) / DAY, 1)
        return {"created": iso(p["created_utc"]), "age_days": age, "title": p["title"][:100]}, routed.requests

    # ================================================================================== local ==
    def search_local(self, text: str, kind: str = "posts", limit: int = 25) -> dict[str, Any]:
        if kind == "comments":
            return {"items": self.repo.search_comments(text, limit=limit)}
        rows = self.repo.query_posts(text=text, limit=limit)
        return {"items": [self._compact_post(r) for r in rows]}

    def query_local(self, sql: str, max_rows: int = 200, max_chars: int = 40_000) -> dict[str, Any]:
        """Read-only SELECT. Output is capped at ~max_chars (JSON size) so one `select *` cannot flood the context."""
        try:
            res = self.repo.readonly_query(sql, max_rows=max_rows)
        except QueryRejected as e:
            return {"error": f"query rejected: {e}"}
        rows, size = [], 0
        for row in res["rows"]:
            size += len(json.dumps(row, default=str))
            if size > max_chars and rows:
                res["truncated"] = True
                res["note"] = (f"output capped at ~{max_chars} chars after {len(rows)} rows; select fewer columns, "
                               "add LIMIT/WHERE, or substr() long text")
                break
            rows.append(row)
        res["rows"] = rows
        return res

    # ================================================================================= status ==
    def source_status(self) -> dict[str, Any]:
        return {
            "now": iso(self._now()),
            "sources": {
                name: {"capabilities": sorted(src.capabilities), "next_request_in_s": round(src.pacer.wait_time(), 1)}
                for name, src in self.sources.items()
            },
            "breakers": self.repo.all_health(),
            "recent_fetches": [
                {**r, "ts": iso(r["ts"])} for r in self.repo.recent_fetch_log(10)
            ],
            "store": self.repo.stats(),
        }

    # =============================================================================== projects ==
    def project_create(self, name: str, question: str | None = None, goal: str | None = None,
                       default_taxonomy: str | None = None, method_md: str | None = None) -> dict[str, Any]:
        if default_taxonomy and not self.repo.get_taxonomy(default_taxonomy):
            return {"error": f"unknown taxonomy {default_taxonomy!r}",
                    "known": sorted({t["name"] for t in self.repo.list_taxonomies()}),
                    "hint": "create it first with define_taxonomy"}
        existed = self.repo.project_row(name) is not None
        p = self.repo.create_project(name, question)
        note = None
        if not existed and not default_taxonomy and self.repo.get_taxonomy("pain_point"):
            default_taxonomy = "pain_point"   # legacy default so a bare project_create keeps working
            note = ("default_taxonomy set to 'pain_point' (legacy default). For another research method: "
                    "define_taxonomy(...) then project_update(project, default_taxonomy=...)")
        extra = {k: v for k, v in (("goal", goal), ("default_taxonomy", default_taxonomy), ("method_md", method_md)) if v}
        if extra:
            self.repo.update_project(p["id"], extra)
        if not existed:
            self.repo.log(p["id"], "claude", "project created", goal or question)
        return {**self.repo.project_row(p["id"]), "created": not existed, **({"note": note} if note else {})}

    def project_add_items(self, project: str, items: list[dict[str, Any]], added_by: str = "claude") -> dict[str, Any]:
        for i in items:
            if i.get("kind") not in ("post", "comment", "subreddit") or not i.get("ref_id"):
                return {"error": f"bad item {i!r}; need kind in post|comment|subreddit and ref_id"}
        n = self.repo.add_project_items(project, items, added_by)
        p = self.repo.project_row(project)
        for i in items:  # a subreddit attached this way becomes a source (candidate) so the project remembers it
            if i["kind"] == "subreddit" and p:
                self.repo.upsert_project_subreddit(p["id"], norm_sub(str(i["ref_id"])), None, i.get("note"), None, added_by)
        return {"added": n}

    def project_note(self, project: str, title: str, body_md: str) -> dict[str, Any]:
        nid = self.repo.add_note(project, title, body_md)
        p = self.repo.project_row(project)
        if p:
            self.repo.log(p["id"], "claude", "note saved", title)
        return {"note_id": nid}

    def project_get(self, project: str) -> dict[str, Any]:
        return self.repo.project_detail(project) or {"error": f"no project {project!r}"}

    def project_list(self) -> dict[str, Any]:
        rows = self.repo.projects_overview()
        return {"projects": [{"id": r["id"], "name": r["name"], "goal": r["goal"], "status": r["status"],
                              "sources": r["sources"], "findings": r["findings"], "open_actions": r["open_actions"],
                              "ideas": r["ideas"], "updated": iso(r["updated_at"])} for r in rows]}
