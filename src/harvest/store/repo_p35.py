"""SQL for phase 3.5: taxonomies, classifications, request queue, watches/sync runs, ideas.
Mixed into Repo (store/repo.py). Same rule: nothing outside store/ writes SQL."""
from __future__ import annotations

import json
import re
import time
from typing import Any

_FIELD_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


class Phase35Repo:
    # ---- taxonomies ---------------------------------------------------------------------------
    def get_taxonomy(self, name: str, version: int | None = None) -> dict[str, Any] | None:
        if version is None:
            r = self.conn.execute("SELECT * FROM taxonomies WHERE name=? ORDER BY version DESC LIMIT 1", (name,)).fetchone()
        else:
            r = self.conn.execute("SELECT * FROM taxonomies WHERE name=? AND version=?", (name, version)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["schema"] = json.loads(d.pop("schema_json"))
        return d

    def list_taxonomies(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT t.id, t.name, t.version, t.created_at, "
            "(SELECT COUNT(*) FROM classifications c WHERE c.taxonomy_id=t.id) AS classified, "
            "(SELECT COUNT(*) FROM classifications c WHERE c.taxonomy_id=t.id AND c.is_positive=1) AS positives "
            "FROM taxonomies t ORDER BY t.name, t.version DESC"
        )
        return [dict(r) for r in rows]

    def insert_taxonomy(self, name: str, version: int, rubric_md: str, schema: dict[str, Any]) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO taxonomies(name, version, rubric_md, schema_json, created_at) VALUES (?,?,?,?,?)",
                (name, version, rubric_md, json.dumps(schema), int(time.time())),
            )
        return cur.lastrowid

    def update_taxonomy(self, taxonomy_id: int, rubric_md: str, schema: dict[str, Any]) -> None:
        """In-place update for NON-breaking changes only (new optional fields, rubric addendum)."""
        with self.conn:
            self.conn.execute("UPDATE taxonomies SET rubric_md=?, schema_json=? WHERE id=?",
                              (rubric_md, json.dumps(schema), taxonomy_id))

    # ---- classifications ----------------------------------------------------------------------
    def unclassified_posts(
        self, taxonomy_id: int, subreddit: str | None, after: int | None, before: int | None,
        min_comments: int, min_score: int | None, limit: int, offset: int, subs: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        where = [
            "p.is_removed = 0", "COALESCE(p.selftext,'') NOT IN ('[removed]', '[deleted]')",
            "NOT EXISTS (SELECT 1 FROM classifications c WHERE c.item_kind='post' AND c.item_id=p.id AND c.taxonomy_id=?)",
        ]
        args: list[Any] = [taxonomy_id]
        if subreddit:
            where.append("p.subreddit_lc=?"); args.append(subreddit.lower().removeprefix("r/"))
        elif subs is not None:   # project scope: only the project's sources (an empty list matches nothing)
            where.append(f"p.subreddit_lc IN ({','.join('?' for _ in subs) or 'NULL'})"); args.extend(subs)
        if after is not None:
            where.append("p.created_utc>=?"); args.append(after)
        if before is not None:
            where.append("p.created_utc<=?"); args.append(before)
        if min_comments:
            where.append("p.num_comments>=?"); args.append(min_comments)
        if min_score is not None:
            where.append("p.score>=?"); args.append(min_score)
        sql = (
            "SELECT p.id, p.subreddit, p.title, p.selftext, p.score, p.num_comments, p.created_utc, p.permalink "
            f"FROM posts p WHERE {' AND '.join(where)} ORDER BY p.created_utc DESC LIMIT ? OFFSET ?"
        )
        return [dict(r) for r in self.conn.execute(sql, (*args, limit, offset))]

    def count_unclassified_posts(self, taxonomy_id: int, subreddit: str | None = None, subs: list[str] | None = None) -> int:
        sql = ("SELECT COUNT(*) FROM posts p WHERE p.is_removed=0 AND COALESCE(p.selftext,'') NOT IN ('[removed]', '[deleted]') "
               "AND NOT EXISTS (SELECT 1 FROM classifications c "
               "WHERE c.item_kind='post' AND c.item_id=p.id AND c.taxonomy_id=?)")
        args: list[Any] = [taxonomy_id]
        if subreddit:
            sql += " AND p.subreddit_lc=?"; args.append(subreddit.lower().removeprefix("r/"))
        elif subs is not None:
            sql += f" AND p.subreddit_lc IN ({','.join('?' for _ in subs) or 'NULL'})"; args.extend(subs)
        return self.conn.execute(sql, args).fetchone()[0]

    def reset_prefilter_skips(self, taxonomy_id: int, subreddit: str | None = None, min_comments: int | None = None) -> int:
        """Delete rows written by the automatic pre-filter (never Claude's or a human's labels), so those posts
        become unclassified again."""
        where = ["c.taxonomy_id=?", "c.classified_by='prefilter'", "c.review_status='auto'", "c.item_kind='post'"]
        args: list[Any] = [taxonomy_id]
        if subreddit:
            where.append("p.subreddit_lc=?"); args.append(subreddit.lower().removeprefix("r/"))
        if min_comments is not None:
            where.append("p.num_comments>=?"); args.append(min_comments)
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM classifications WHERE id IN (SELECT c.id FROM classifications c "
                f"JOIN posts p ON p.id=c.item_id WHERE {' AND '.join(where)})", args)
        return cur.rowcount

    def normalize_prefilter_rows(self) -> int:
        """Older versions stored pre-filter rejects as real negatives (is_positive=0, score 0). Make them distinguishable."""
        with self.conn:
            cur = self.conn.execute(
                "UPDATE classifications SET is_positive=NULL, score=NULL WHERE classified_by='prefilter' AND is_positive=0")
        return cur.rowcount

    def existing_post_ids(self, ids: list[str]) -> set[str]:
        if not ids:
            return set()
        q = ",".join("?" for _ in ids)
        return {r[0] for r in self.conn.execute(f"SELECT id FROM posts WHERE id IN ({q})", ids)}

    def upsert_classification(
        self, taxonomy_id: int, item_kind: str, item_id: str, labels: dict[str, Any], is_positive: int | None,
        score: float | None, rationale: str | None, by: str,
    ) -> str:
        """Returns 'saved' or 'skipped_human_reviewed' (we never overwrite confirmed/overridden labels)."""
        row = self.conn.execute(
            "SELECT review_status FROM classifications WHERE item_kind=? AND item_id=? AND taxonomy_id=?",
            (item_kind, item_id, taxonomy_id),
        ).fetchone()
        if row and row[0] in ("confirmed", "overridden"):
            return "skipped_human_reviewed"
        with self.conn:
            self.conn.execute(
                "INSERT INTO classifications(item_kind, item_id, taxonomy_id, labels_json, is_positive, score, rationale, "
                "classified_by, classified_at, review_status) VALUES (?,?,?,?,?,?,?,?,?, 'auto') "
                "ON CONFLICT(item_kind, item_id, taxonomy_id) DO UPDATE SET labels_json=excluded.labels_json, "
                "is_positive=excluded.is_positive, score=excluded.score, rationale=excluded.rationale, "
                "classified_by=excluded.classified_by, classified_at=excluded.classified_at, review_status='auto'",
                (item_kind, item_id, taxonomy_id, json.dumps(labels, ensure_ascii=False), is_positive, score,
                 rationale, by, int(time.time())),
            )
        return "saved"

    def query_classified(
        self, taxonomy_id: int, positive_only: bool, min_score: float | None, review_status: list[str] | None,
        label_filters: dict[str, list[Any]], allowed_fields: set[str], subreddit: str | None, limit: int, offset: int = 0,
    ) -> list[dict[str, Any]]:
        where, args = ["c.taxonomy_id=?"], [taxonomy_id]
        if positive_only:
            where.append("c.is_positive=1")
        if min_score is not None:
            where.append("c.score>=?"); args.append(min_score)
        if review_status:
            where.append(f"c.review_status IN ({','.join('?' for _ in review_status)})"); args += review_status
        for field, values in label_filters.items():
            if field not in allowed_fields or not _FIELD_NAME.match(field):
                raise ValueError(f"unknown label field {field!r}")
            where.append(f"json_extract(c.labels_json, '$.{field}') IN ({','.join('?' for _ in values)})")
            args += [int(v) if isinstance(v, bool) else v for v in values]
        if subreddit:
            where.append("p.subreddit_lc=?"); args.append(subreddit.lower())
        sql = (
            "SELECT c.id AS classification_id, c.item_kind, c.item_id, c.labels_json, c.score, c.rationale, c.review_status, "
            "p.subreddit, p.title, p.score AS post_score, p.num_comments, p.created_utc, p.permalink "
            "FROM classifications c LEFT JOIN posts p ON c.item_kind='post' AND p.id=c.item_id "
            f"WHERE {' AND '.join(where)} ORDER BY c.score DESC, c.id DESC LIMIT ? OFFSET ?"
        )
        out = []
        for r in self.conn.execute(sql, (*args, limit, offset)):
            d = dict(r)
            d["labels"] = json.loads(d.pop("labels_json"))
            out.append(d)
        return out

    def review_classification(self, taxonomy_id: int, item_kind: str, item_id: str, status: str,
                              labels: dict[str, Any] | None = None, note: str | None = None) -> bool:
        with self.conn:
            if labels is not None:
                cur = self.conn.execute(
                    "UPDATE classifications SET review_status=?, review_note=?, labels_json=? "
                    "WHERE taxonomy_id=? AND item_kind=? AND item_id=?",
                    (status, note, json.dumps(labels, ensure_ascii=False), taxonomy_id, item_kind, item_id),
                )
            else:
                cur = self.conn.execute(
                    "UPDATE classifications SET review_status=?, review_note=? WHERE taxonomy_id=? AND item_kind=? AND item_id=?",
                    (status, note, taxonomy_id, item_kind, item_id),
                )
        return cur.rowcount > 0

    def classification_stats(self, taxonomy_id: int) -> dict[str, Any]:
        q = lambda s, *a: self.conn.execute(s, a).fetchone()[0]  # noqa: E731
        return {
            "classified": q("SELECT COUNT(*) FROM classifications WHERE taxonomy_id=?", taxonomy_id),
            "positives": q("SELECT COUNT(*) FROM classifications WHERE taxonomy_id=? AND is_positive=1", taxonomy_id),
            "confirmed": q("SELECT COUNT(*) FROM classifications WHERE taxonomy_id=? AND review_status IN ('confirmed','overridden')", taxonomy_id),
            "rejected": q("SELECT COUNT(*) FROM classifications WHERE taxonomy_id=? AND review_status='rejected'", taxonomy_id),
            "prefilter_skipped": q("SELECT COUNT(*) FROM classifications WHERE taxonomy_id=? AND classified_by='prefilter'", taxonomy_id),
            "labelled_negatives": q("SELECT COUNT(*) FROM classifications WHERE taxonomy_id=? AND is_positive=0 "
                                    "AND COALESCE(classified_by,'')!='prefilter'", taxonomy_id),
            "unclassified_posts": self.count_unclassified_posts(taxonomy_id),
        }

    # ---- requests (work queue) ----------------------------------------------------------------
    def create_request(self, kind: str, payload: dict[str, Any], by: str) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO requests(kind, payload_json, created_by, created_at) VALUES (?,?,?,?)",
                (kind, json.dumps(payload), by, int(time.time())),
            )
        return cur.lastrowid

    def pending_requests(self, kinds: list[str] | None = None, limit: int = 20) -> list[dict[str, Any]]:
        sql, args = "SELECT * FROM requests WHERE status='pending'", []
        if kinds:
            sql += f" AND kind IN ({','.join('?' for _ in kinds)})"; args += kinds
        sql += " ORDER BY id LIMIT ?"
        out = []
        for r in self.conn.execute(sql, (*args, limit)):
            d = dict(r)
            d["payload"] = json.loads(d.pop("payload_json"))
            out.append(d)
        return out

    def claim_request(self, request_id: int) -> bool:
        with self.conn:
            cur = self.conn.execute(
                "UPDATE requests SET status='in_progress', claimed_at=? WHERE id=? AND status='pending'",
                (int(time.time()), request_id),
            )
        return cur.rowcount == 1

    def complete_request(self, request_id: int, status: str, result: dict[str, Any] | None) -> bool:
        with self.conn:
            cur = self.conn.execute(
                "UPDATE requests SET status=?, completed_at=?, result_json=? WHERE id=? AND status IN ('pending','in_progress')",
                (status, int(time.time()), json.dumps(result or {}, default=str), request_id),
            )
        return cur.rowcount == 1

    # ---- watches + sync runs ------------------------------------------------------------------
    def upsert_watch(self, name: str, **f: Any) -> dict[str, Any]:
        now = int(time.time())
        existing = self.get_watch(name)
        if existing is None:
            with self.conn:
                self.conn.execute(
                    "INSERT INTO watches(name, subreddit, query, author, backfill_after, schedule_s, max_age_s, enabled, created_at, next_run_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (name, f.get("subreddit"), f.get("query"), f.get("author"), f["backfill_after"],
                     f.get("schedule_s", 86400), f.get("max_age_s", 21600), int(f.get("enabled", True)), now, now),
                )
        else:
            allowed = {"subreddit", "query", "author", "backfill_after", "schedule_s", "max_age_s", "enabled"}
            sets = {k: (int(v) if k == "enabled" else v) for k, v in f.items() if k in allowed and v is not None}
            if sets:
                with self.conn:
                    self.conn.execute(
                        f"UPDATE watches SET {', '.join(f'{k}=?' for k in sets)} WHERE name=?", (*sets.values(), name)
                    )
        return self.get_watch(name)

    def get_watch(self, name: str) -> dict[str, Any] | None:
        r = self.conn.execute("SELECT * FROM watches WHERE name=?", (name,)).fetchone()
        return dict(r) if r else None

    def list_watches(self, due_before: int | None = None, enabled_only: bool = False) -> list[dict[str, Any]]:
        where, args = ["1=1"], []
        if enabled_only:
            where.append("enabled=1")
        if due_before is not None:
            where.append("(next_run_at IS NULL OR next_run_at<=?)"); args.append(due_before)
        return [dict(r) for r in self.conn.execute(
            f"SELECT * FROM watches WHERE {' AND '.join(where)} ORDER BY COALESCE(next_run_at,0), id", args)]

    def delete_watch(self, name: str) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM watches WHERE name=?", (name,))
        return cur.rowcount > 0

    def start_sync_run(self, watch_id: int) -> int:
        with self.conn:
            cur = self.conn.execute("INSERT INTO sync_runs(watch_id, started_at) VALUES (?,?)", (watch_id, int(time.time())))
        return cur.lastrowid

    def finish_sync_run(self, run_id: int, watch_id: int, status: str, new_posts: int, requests: int,
                        sources: list[str], error: str | None, next_run_at: int) -> None:
        now = int(time.time())
        with self.conn:
            self.conn.execute(
                "UPDATE sync_runs SET finished_at=?, status=?, new_posts=?, requests=?, sources=?, error=? WHERE id=?",
                (now, status, new_posts, requests, ",".join(sources), error, run_id),
            )
            self.conn.execute(
                "UPDATE watches SET last_run_at=?, last_status=?, last_error=?, next_run_at=?, "
                "new_items_total=new_items_total+? WHERE id=?",
                (now, status, error, next_run_at, new_posts, watch_id),
            )

    def recent_sync_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT s.*, w.name AS watch FROM sync_runs s JOIN watches w ON w.id=s.watch_id ORDER BY s.id DESC LIMIT ?", (limit,))]

    # ---- ideas --------------------------------------------------------------------------------
    def upsert_idea(self, idea_id: int | None, f: dict[str, Any]) -> int:
        now = int(time.time())
        cols = ["title", "problem_statement", "personas", "domain", "status", "maintenance_profile", "revenue_model",
                "build_effort", "demand_score", "feasibility_score", "total_score", "notes_md", "project", "project_id"]
        if idea_id is None:
            with self.conn:
                cur = self.conn.execute(
                    f"INSERT INTO ideas({', '.join(cols)}, created_at, updated_at) "
                    f"VALUES ({', '.join('?' for _ in cols)}, ?, ?)",
                    (*[f.get(c) if c != "status" else (f.get(c) or "new") for c in cols], now, now),
                )
            return cur.lastrowid
        sets = {c: f[c] for c in cols if c in f}
        if sets:
            with self.conn:
                self.conn.execute(
                    f"UPDATE ideas SET {', '.join(f'{k}=?' for k in sets)}, updated_at=? WHERE id=?",
                    (*sets.values(), now, idea_id),
                )
        return idea_id

    def get_idea(self, idea_id: int) -> dict[str, Any] | None:
        r = self.conn.execute("SELECT * FROM ideas WHERE id=?", (idea_id,)).fetchone()
        return dict(r) if r else None

    def link_idea_evidence(self, idea_id: int, items: list[dict[str, Any]]) -> int:
        now = int(time.time())
        with self.conn:
            self.conn.executemany(
                "INSERT INTO idea_evidence(idea_id, kind, ref_id, quote, created_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(idea_id, kind, ref_id) DO UPDATE SET quote=excluded.quote",
                [(idea_id, i["kind"], str(i["ref_id"]), i.get("quote"), now) for i in items],
            )
        return len(items)

    def idea_evidence(self, idea_id: int) -> list[dict[str, Any]]:
        """Evidence rows; comment evidence is joined through its post so subreddit and permalink are never null."""
        rows = self.conn.execute(
            "SELECT e.kind, e.ref_id, e.quote, COALESCE(p.subreddit, pc.subreddit) AS subreddit, "
            "COALESCE(p.title, pc.title) AS title, COALESCE(p.score, c.score) AS score, "
            "COALESCE(p.num_comments, pc.num_comments) AS num_comments, "
            "COALESCE(p.permalink, pc.permalink) AS permalink, COALESCE(p.created_utc, c.created_utc) AS created_utc, "
            "COALESCE(c.post_id, p.id) AS post_id "
            "FROM idea_evidence e "
            "LEFT JOIN posts p ON e.kind='post' AND p.id=e.ref_id "
            "LEFT JOIN comments c ON e.kind='comment' AND c.id=e.ref_id "
            "LEFT JOIN posts pc ON pc.id=c.post_id "
            "WHERE e.idea_id=? ORDER BY COALESCE(p.num_comments, pc.num_comments, 0) DESC", (idea_id,))
        return [dict(r) for r in rows]

    def ideas_for_scoring(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT id, demand_score, feasibility_score, maintenance_profile, total_score FROM ideas")]

    def set_idea_total(self, idea_id: int, total: float | None) -> None:
        with self.conn:
            self.conn.execute("UPDATE ideas SET total_score=? WHERE id=?", (total, idea_id))

    def list_ideas(self, status: str | None, profiles: list[str] | None, min_total: float | None, limit: int) -> list[dict[str, Any]]:
        where, args = ["1=1"], []
        if status:
            where.append("i.status=?"); args.append(status)
        if profiles:
            where.append(f"i.maintenance_profile IN ({','.join('?' for _ in profiles)})"); args += profiles
        if min_total is not None:
            where.append("i.total_score>=?"); args.append(min_total)
        sql = (
            "SELECT i.id, i.title, i.problem_statement, i.domain, i.status, i.maintenance_profile, i.revenue_model, "
            "i.build_effort, i.demand_score, i.feasibility_score, i.total_score, i.project, "
            "(SELECT COUNT(*) FROM idea_evidence e WHERE e.idea_id=i.id) AS evidence "
            f"FROM ideas i WHERE {' AND '.join(where)} ORDER BY COALESCE(i.total_score,-1) DESC, i.id DESC LIMIT ?"
        )
        return [dict(r) for r in self.conn.execute(sql, (*args, limit))]
