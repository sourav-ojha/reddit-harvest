"""All SQL for the app. Nothing else in the codebase writes SQL (portability rule)."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from . import db, fts
from .repo_p35 import Phase35Repo
from .repo_engine import EngineRepo
from .repo_eval import EvalRepo
from .repo_insights import InsightsRepo
from .repo_ws import WorkspaceRepo


class QueryRejected(Exception):
    pass


# sqlite authorizer action codes we allow in read-only user SQL
_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
    getattr(sqlite3, "SQLITE_RECURSIVE", 33),
}


class Repo(Phase35Repo, WorkspaceRepo, InsightsRepo, EvalRepo, EngineRepo):
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._local = threading.local()
        self._memory_conn: sqlite3.Connection | None = None
        if self.path == ":memory:":
            self._memory_conn = db.connect(":memory:")
        db.migrate(self.conn)

    # ---- connection -------------------------------------------------------------------------
    @property
    def conn(self) -> sqlite3.Connection:
        if self._memory_conn is not None:
            return self._memory_conn
        c = getattr(self._local, "conn", None)
        if c is None:
            c = db.connect(self.path)
            self._local.conn = c
        return c

    # ---- posts --------------------------------------------------------------------------------
    _POST_COLS = (
        "id subreddit subreddit_lc author title selftext url permalink domain score num_comments upvote_ratio "
        "created_utc link_flair_text over_18 is_self is_removed raw_json"
    ).split()

    def upsert_posts(self, posts: list[dict[str, Any]], source: str, now: int | None = None) -> int:
        now = now or int(time.time())
        cols = self._POST_COLS
        keep_text = "(excluded.is_removed = 1 AND posts.selftext NOT IN ('', '[removed]', '[deleted]'))"
        sql = (
            f"INSERT INTO posts ({', '.join(cols)}, source, fetched_at) "
            f"VALUES ({', '.join('?' for _ in cols)}, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "subreddit=excluded.subreddit, subreddit_lc=excluded.subreddit_lc, author=excluded.author, "
            "title=excluded.title, "
            f"selftext=CASE WHEN {keep_text} THEN posts.selftext ELSE excluded.selftext END, "
            f"raw_json=CASE WHEN {keep_text} THEN posts.raw_json ELSE excluded.raw_json END, "
            "url=excluded.url, permalink=excluded.permalink, domain=excluded.domain, score=excluded.score, "
            "num_comments=excluded.num_comments, upvote_ratio=excluded.upvote_ratio, "
            "created_utc=excluded.created_utc, link_flair_text=excluded.link_flair_text, "
            "over_18=excluded.over_18, is_self=excluded.is_self, "
            "is_removed=MAX(excluded.is_removed, posts.is_removed), source=excluded.source, "
            "fetched_at=excluded.fetched_at"
        )
        rows = [tuple(p[c] for c in cols) + (source, now) for p in posts if p.get("id")]
        with self.conn:
            self.conn.executemany(sql, rows)
        return len(rows)

    def get_post(self, post_id: str) -> dict[str, Any] | None:
        r = self.conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
        return dict(r) if r else None

    def query_posts(
        self,
        subreddit: str | None = None,
        author: str | None = None,
        after: int | None = None,
        before: int | None = None,
        text: str | None = None,
        sort: str = "new",
        limit: int = 25,
        min_score: int | None = None,
        include_removed: bool = True,
    ) -> list[dict[str, Any]]:
        where, args = ["1=1"], []
        if subreddit:
            where.append("p.subreddit_lc = ?"); args.append(subreddit.lower().removeprefix("r/"))
        if author:
            where.append("p.author = ?"); args.append(author)
        if after is not None:
            where.append("p.created_utc >= ?"); args.append(after)
        if before is not None:
            where.append("p.created_utc <= ?"); args.append(before)
        if min_score is not None:
            where.append("p.score >= ?"); args.append(min_score)
        if not include_removed:
            where.append("p.is_removed = 0")
        order = {"new": "p.created_utc DESC", "old": "p.created_utc ASC", "top": "p.score DESC",
                 "comments": "p.num_comments DESC"}.get(sort, "p.created_utc DESC")
        match = fts.to_match_query(text) if text else ""
        if match:
            where.append(fts.POSTS_MATCH_SQL); args.append(match)
            if sort == "relevance":
                order = "p.created_utc DESC"
        sql = (
            "SELECT p.id, p.subreddit, p.author, p.title, p.selftext, p.score, p.num_comments, p.created_utc, "
            "p.permalink, p.link_flair_text, p.is_removed, p.source, p.fetched_at, p.comments_fetched_at, p.comments_stored "
            f"FROM posts p WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ?"
        )
        return [dict(r) for r in self.conn.execute(sql, (*args, limit))]

    def count_posts(self, subreddit: str | None = None) -> int:
        if subreddit:
            return self.conn.execute("SELECT COUNT(*) FROM posts WHERE subreddit_lc=?", (subreddit.lower(),)).fetchone()[0]
        return self.conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0]

    # ---- comments -----------------------------------------------------------------------------
    _COMMENT_COLS = "id post_id parent_id author body score created_utc depth is_removed raw_json".split()

    def upsert_comments(self, comments: list[dict[str, Any]], source: str, now: int | None = None) -> int:
        now = now or int(time.time())
        cols = self._COMMENT_COLS
        sets = ", ".join(f"{c}=excluded.{c}" for c in cols if c != "id")
        sql = (
            f"INSERT INTO comments ({', '.join(cols)}, source, fetched_at) "
            f"VALUES ({', '.join('?' for _ in cols)}, ?, ?) "
            f"ON CONFLICT(id) DO UPDATE SET {sets}, source=excluded.source, fetched_at=excluded.fetched_at"
        )
        rows = [tuple(c[k] for k in cols) + (source, now) for c in comments if c.get("id")]
        with self.conn:
            self.conn.executemany(sql, rows)
        return len(rows)

    def mark_comments_fetched(self, post_id: str, now: int | None = None) -> int:
        now = now or int(time.time())
        n = self.conn.execute("SELECT COUNT(*) FROM comments WHERE post_id=?", (post_id,)).fetchone()[0]
        with self.conn:
            self.conn.execute(
                "UPDATE posts SET comments_fetched_at=?, comments_stored=? WHERE id=?", (now, n, post_id)
            )
        return n

    def get_comments(self, post_id: str, limit: int = 50, order: str = "score") -> list[dict[str, Any]]:
        order_sql = {"score": "score DESC", "new": "created_utc DESC", "old": "created_utc ASC",
                     "tree": "created_utc ASC"}.get(order, "score DESC")
        rows = self.conn.execute(
            "SELECT id, parent_id, author, body, score, created_utc, depth, is_removed "
            f"FROM comments WHERE post_id=? ORDER BY {order_sql} LIMIT ?",
            (post_id, limit),
        )
        return [dict(r) for r in rows]

    def search_comments(self, text: str, post_id: str | None = None, limit: int = 25) -> list[dict[str, Any]]:
        match = fts.to_match_query(text)
        if not match:
            return []
        where, args = [fts.COMMENTS_MATCH_SQL], [match]
        if post_id:
            where.append("c.post_id = ?"); args.append(post_id)
        sql = (
            "SELECT c.id, c.post_id, c.author, c.body, c.score, c.created_utc, c.depth FROM comments c "
            f"WHERE {' AND '.join(where)} ORDER BY c.score DESC LIMIT ?"
        )
        return [dict(r) for r in self.conn.execute(sql, (*args, limit))]

    # ---- subreddits ---------------------------------------------------------------------------
    def upsert_subreddit(self, sub: dict[str, Any], source: str, now: int | None = None) -> None:
        now = now or int(time.time())
        cols = ["name_lc", "id", "name", "title", "public_description", "subscribers", "created_utc", "over18", "raw_json"]
        sets = ", ".join(f"{c}=excluded.{c}" for c in cols if c != "name_lc")
        with self.conn:
            self.conn.execute(
                f"INSERT INTO subreddits ({', '.join(cols)}, source, fetched_at) "
                f"VALUES ({', '.join('?' for _ in cols)}, ?, ?) "
                f"ON CONFLICT(name_lc) DO UPDATE SET {sets}, source=excluded.source, fetched_at=excluded.fetched_at",
                tuple(sub[c] for c in cols) + (source, now),
            )

    def get_subreddit(self, name: str) -> dict[str, Any] | None:
        r = self.conn.execute(
            "SELECT name_lc, id, name, title, public_description, subscribers, created_utc, over18, source, fetched_at "
            "FROM subreddits WHERE name_lc=?", (name.lower().removeprefix("r/"),)
        ).fetchone()
        return dict(r) if r else None

    # ---- coverage (local-first) ---------------------------------------------------------------
    def add_coverage(self, scope: str, after: int, before: int, source: str, count: int, now: int | None = None) -> None:
        if before < after:
            return
        with self.conn:
            self.conn.execute(
                "INSERT INTO coverage(scope, after_utc, before_utc, fetched_at, source, item_count) VALUES (?,?,?,?,?,?)",
                (scope, after, before, now or int(time.time()), source, count),
            )

    def gaps(self, scope: str, after: int, before: int, now: int, max_age_s: int, lag_s: int) -> list[tuple[int, int]]:
        """Sub-windows of [after, before] NOT covered by trustworthy prior fetches.

        A fetched window is trusted if it was fetched recently (<= max_age) OR it was fetched long after the
        window ended (>= lag), i.e. the archive had time to ingest it.
        """
        rows = self.conn.execute(
            "SELECT after_utc, before_utc, fetched_at FROM coverage WHERE scope=? AND before_utc >= ? AND after_utc <= ? "
            "ORDER BY after_utc",
            (scope, after, before),
        ).fetchall()
        trusted = [
            (r["after_utc"], r["before_utc"]) for r in rows
            if (now - r["fetched_at"] <= max_age_s) or (r["fetched_at"] - r["before_utc"] >= lag_s)
        ]
        merged: list[list[int]] = []
        for a, b in sorted(trusted):
            if merged and a <= merged[-1][1] + 1:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        gaps, cursor = [], after
        for a, b in merged:
            if a > cursor:
                gaps.append((cursor, min(a - 1, before)))
            cursor = max(cursor, b + 1)
            if cursor > before:
                break
        if cursor <= before:
            gaps.append((cursor, before))
        return [g for g in gaps if g[0] <= g[1]]

    # ---- ops: fetch log + source health -------------------------------------------------------
    def log_fetch(self, source: str, kind: str, status: str, latency_ms: int, items: int, message: str, params: dict) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO fetch_log(ts, source, kind, status, latency_ms, items, message, params_json) VALUES (?,?,?,?,?,?,?,?)",
                (int(time.time()), source, kind, status, latency_ms, items, message[:300], json.dumps(params, default=str)[:500]),
            )

    def recent_fetch_log(self, limit: int = 20) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM fetch_log ORDER BY id DESC LIMIT ?", (limit,))]

    def get_health(self, key: str) -> dict | None:
        r = self.conn.execute("SELECT * FROM source_health WHERE key=?", (key,)).fetchone()
        return dict(r) if r else None

    def set_health(self, key: str, **fields: Any) -> None:
        allowed = {"state", "failures", "cooldown_s", "opened_at", "last_error", "last_ok_at"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        fields["updated_at"] = time.time()
        cols = list(fields)
        with self.conn:
            self.conn.execute(
                f"INSERT INTO source_health(key, {', '.join(cols)}) VALUES (?, {', '.join('?' for _ in cols)}) "
                f"ON CONFLICT(key) DO UPDATE SET {', '.join(f'{c}=excluded.{c}' for c in cols)}",
                (key, *fields.values()),
            )

    def all_health(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM source_health ORDER BY key")]

    # ---- research layer -----------------------------------------------------------------------
    def create_project(self, name: str, question: str | None = None) -> dict[str, Any]:
        with self.conn:
            self.conn.execute(
                "INSERT INTO projects(name, question, created_at) VALUES (?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET question=COALESCE(excluded.question, projects.question)",
                (name, question, int(time.time())),
            )
        return dict(self.conn.execute("SELECT * FROM projects WHERE name=?", (name,)).fetchone())

    def list_projects(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT p.*, (SELECT COUNT(*) FROM project_items i WHERE i.project_id=p.id) AS items, "
            "(SELECT COUNT(*) FROM notes n WHERE n.project_id=p.id) AS notes FROM projects p ORDER BY p.id DESC"
        )
        return [dict(r) for r in rows]

    def add_project_items(self, project: str, items: list[dict[str, Any]], added_by: str = "claude") -> int:
        pid = self.create_project(project)["id"]
        now = int(time.time())
        rows = [
            (pid, i["kind"], str(i["ref_id"]), i.get("relevance"), ",".join(i.get("tags") or []), i.get("note"), added_by, now)
            for i in items
        ]
        with self.conn:
            self.conn.executemany(
                "INSERT INTO project_items(project_id, kind, ref_id, relevance, tags, note, added_by, created_at) "
                "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(project_id, kind, ref_id) DO UPDATE SET "
                "relevance=excluded.relevance, tags=excluded.tags, note=excluded.note",
                rows,
            )
        return len(rows)

    def add_note(self, project: str, title: str, body_md: str) -> int:
        pid = self.create_project(project)["id"]
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO notes(project_id, title, body_md, created_at) VALUES (?,?,?,?)",
                (pid, title, body_md, int(time.time())),
            )
        return cur.lastrowid

    def project_detail(self, project: str, item_limit: int = 50) -> dict[str, Any] | None:
        p = self.conn.execute("SELECT * FROM projects WHERE name=?", (project,)).fetchone()
        if not p:
            return None
        items = self.conn.execute(
            "SELECT i.kind, i.ref_id, i.relevance, i.tags, i.note, po.title, po.subreddit, po.score, po.num_comments "
            "FROM project_items i LEFT JOIN posts po ON i.kind='post' AND po.id=i.ref_id "
            "WHERE i.project_id=? ORDER BY COALESCE(i.relevance,0) DESC LIMIT ?", (p["id"], item_limit)
        )
        notes = self.conn.execute(
            "SELECT id, title, body_md, created_at FROM notes WHERE project_id=? ORDER BY id DESC", (p["id"],)
        )
        return {**dict(p), "items": [dict(r) for r in items], "notes": [dict(r) for r in notes]}

    # ---- read-only SQL for Claude / power users -----------------------------------------------
    def readonly_query(self, sql: str, params: tuple = (), max_rows: int = 200, timeout_s: float = 5.0) -> dict[str, Any]:
        """Run ONE SELECT on a read-only connection with an authorizer + time limit."""
        stripped = sql.strip().rstrip(";")
        if ";" in stripped:
            raise QueryRejected("only a single statement is allowed")
        if not stripped.lower().startswith(("select", "with")):
            raise QueryRejected("only SELECT / WITH queries are allowed")
        if self.path == ":memory:":
            conn = self._memory_conn  # tests only
        else:
            conn = db.connect(self.path, readonly=True)
        try:
            conn.execute("PRAGMA query_only = ON")
            deadline = time.monotonic() + timeout_s

            def authorizer(action, arg1, arg2, dbname, source):
                if action in _ALLOWED_ACTIONS:
                    return sqlite3.SQLITE_OK
                # FTS5 reads issue this harmless pragma internally; every other pragma stays denied
                if action == sqlite3.SQLITE_PRAGMA and arg1 == "data_version":
                    return sqlite3.SQLITE_OK
                return sqlite3.SQLITE_DENY

            conn.set_authorizer(authorizer)
            conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
            try:
                cur = conn.execute(stripped, params)
                rows = cur.fetchmany(max_rows + 1)
            except sqlite3.DatabaseError as e:
                raise QueryRejected(str(e)) from e
            cols = [d[0] for d in cur.description or []]
            truncated = len(rows) > max_rows
            return {"columns": cols, "rows": [list(r) for r in rows[:max_rows]], "truncated": truncated}
        finally:
            if self.path != ":memory:":
                conn.close()
            else:
                conn.set_authorizer(None)
                conn.set_progress_handler(None, 0)
                conn.execute("PRAGMA query_only = OFF")

    # ---- stats --------------------------------------------------------------------------------
    def stats(self) -> dict[str, Any]:
        q = lambda s: self.conn.execute(s).fetchone()[0]  # noqa: E731
        return {
            "posts": q("SELECT COUNT(*) FROM posts"),
            "comments": q("SELECT COUNT(*) FROM comments"),
            "subreddits": q("SELECT COUNT(*) FROM subreddits"),
            "posts_with_comments": q("SELECT COUNT(*) FROM posts WHERE comments_fetched_at IS NOT NULL"),
            "projects": q("SELECT COUNT(*) FROM projects"),
            "db_path": self.path,
        }
