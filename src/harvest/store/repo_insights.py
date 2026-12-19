"""SQL for phases C and D (v2): entities, tag management, trends, digest, global search, subreddit explorer, exports.
Mixed into Repo (store/repo.py). Nothing outside store/ writes SQL."""
from __future__ import annotations

import re
import time
from typing import Any

from . import fts
from .repo_ws import norm_sub, norm_tag

DAY = 86400
ENTITY_KINDS = ("tool", "competitor", "price", "persona", "term")
_POS = "EXISTS (SELECT 1 FROM project_subreddits ps WHERE ps.project_id=:pid AND ps.role!='rejected' AND ps.subreddit=p.subreddit_lc)"


class InsightsRepo:
    # ---- entities -----------------------------------------------------------------------------
    def upsert_entity(self, pid: int, kind: str, name: str, note: str | None = None) -> int:
        now = int(time.time())
        with self.conn:
            self.conn.execute(
                "INSERT INTO entities(project_id, kind, name, note, created_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(project_id, kind, name) DO UPDATE SET note=COALESCE(excluded.note, note)",
                (pid, kind, name, note, now))
        return self.conn.execute("SELECT id FROM entities WHERE project_id=? AND kind=? AND name=?", (pid, kind, name)).fetchone()[0]

    def add_entity_mentions(self, eid: int, rows: list[dict[str, Any]]) -> int:
        now = int(time.time())
        with self.conn:
            self.conn.executemany(
                "INSERT INTO entity_mentions(entity_id, item_kind, item_id, sentiment, quote, quote_verified, created_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(entity_id, item_kind, item_id) DO UPDATE SET "
                "sentiment=COALESCE(excluded.sentiment, sentiment), quote=COALESCE(excluded.quote, quote), "
                "quote_verified=COALESCE(excluded.quote_verified, quote_verified)",
                [(eid, r["kind"], r["ref_id"], r.get("sentiment"), r.get("quote"), r.get("quote_verified"), now) for r in rows])
        return len(rows)

    def delete_entity(self, eid: int) -> bool:
        with self.conn:
            return self.conn.execute("DELETE FROM entities WHERE id=?", (eid,)).rowcount > 0

    def get_entity(self, eid: int) -> dict[str, Any] | None:
        r = self.conn.execute("SELECT * FROM entities WHERE id=?", (eid,)).fetchone()
        return dict(r) if r else None

    def project_entities(self, pid: int, kind: str | None = None) -> list[dict[str, Any]]:
        sql = ("SELECT e.*, COUNT(m.item_id) AS mentions, SUM(m.sentiment='positive') AS pos, SUM(m.sentiment='negative') AS neg, "
               "SUM(m.sentiment='neutral') AS neu FROM entities e LEFT JOIN entity_mentions m ON m.entity_id=e.id WHERE e.project_id=?")
        args: list[Any] = [pid]
        if kind:
            sql += " AND e.kind=?"
            args.append(kind)
        sql += " GROUP BY e.id ORDER BY mentions DESC, e.name"
        return [dict(r) for r in self.conn.execute(sql, args)]

    def entity_mentions(self, eid: int, limit: int = 6) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT m.item_kind, m.item_id, m.sentiment, m.quote, m.quote_verified, COALESCE(p.subreddit, pc.subreddit) AS subreddit, "
            "COALESCE(p.title, pc.title) AS title, COALESCE(p.id, pc.id) AS post_id, COALESCE(p.permalink, pc.permalink) AS permalink "
            "FROM entity_mentions m LEFT JOIN posts p ON m.item_kind='post' AND p.id=m.item_id "
            "LEFT JOIN comments c ON m.item_kind='comment' AND c.id=m.item_id LEFT JOIN posts pc ON pc.id=c.post_id "
            "WHERE m.entity_id=? ORDER BY m.created_at DESC LIMIT ?", (eid, limit))
        return [dict(r) for r in rows]

    # ---- tag management -----------------------------------------------------------------------
    def tag_overview(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT t.id, t.name, COUNT(*) AS uses, SUM(it.item_kind='post') AS posts, SUM(it.item_kind='comment') AS comments, "
            "SUM(it.item_kind='finding') AS findings, SUM(it.item_kind='idea') AS ideas, SUM(it.item_kind='subreddit') AS subs "
            "FROM tags t LEFT JOIN item_tags it ON it.tag_id=t.id GROUP BY t.id ORDER BY uses DESC, t.name")
        return [dict(r) for r in rows]

    def rename_tag(self, old: str, new: str) -> str:
        """Rename, or merge into an existing tag. Returns 'renamed' | 'merged' | 'missing'."""
        a = self.conn.execute("SELECT id FROM tags WHERE name=?", (old,)).fetchone()
        if not a:
            return "missing"
        b = self.conn.execute("SELECT id FROM tags WHERE name=?", (new,)).fetchone()
        with self.conn:
            if not b:
                self.conn.execute("UPDATE tags SET name=? WHERE id=?", (new, a["id"]))
                return "renamed"
            self.conn.execute("UPDATE OR IGNORE item_tags SET tag_id=? WHERE tag_id=?", (b["id"], a["id"]))
            self.conn.execute("DELETE FROM tags WHERE id=?", (a["id"],))  # leftover duplicate rows cascade away
        return "merged"

    def delete_tag(self, name: str) -> bool:
        with self.conn:
            return self.conn.execute("DELETE FROM tags WHERE name=?", (name,)).rowcount > 0

    def tagged_items(self, name: str, limit: int = 100) -> dict[str, list[dict[str, Any]]]:
        posts = self.conn.execute(
            "SELECT p.id, p.title, p.subreddit, p.created_utc, p.score, p.num_comments FROM item_tags it "
            "JOIN tags t ON t.id=it.tag_id JOIN posts p ON p.id=it.item_id WHERE t.name=? AND it.item_kind='post' "
            "GROUP BY p.id ORDER BY p.created_utc DESC LIMIT ?", (name, limit))
        findings = self.conn.execute(
            "SELECT f.id, f.title, f.status, f.project_id FROM item_tags it JOIN tags t ON t.id=it.tag_id "
            "JOIN findings f ON CAST(f.id AS TEXT)=it.item_id WHERE t.name=? AND it.item_kind='finding' GROUP BY f.id", (name,))
        ideas = self.conn.execute(
            "SELECT i.id, i.title, i.status FROM item_tags it JOIN tags t ON t.id=it.tag_id "
            "JOIN ideas i ON CAST(i.id AS TEXT)=it.item_id WHERE t.name=? AND it.item_kind='idea' GROUP BY i.id", (name,))
        return {"posts": [dict(r) for r in posts], "findings": [dict(r) for r in findings], "ideas": [dict(r) for r in ideas]}

    def bulk_tag_posts(self, post_ids: list[str], tags: list[str], pid: int, added_by: str) -> int:
        return self.tag_items([("post", i) for i in post_ids], tags, pid, added_by)

    # ---- global search ------------------------------------------------------------------------
    def search_posts_facets(self, q: str, subreddit: str | None = None, pid: int | None = None, tag: str | None = None,
                            after: int | None = None, before: int | None = None, limit: int = 40, offset: int = 0) -> dict[str, Any]:
        match = fts.to_match_query(q)
        if not match:
            return {"total": 0, "rows": []}
        where, args = ["posts_fts MATCH :m"], {"m": match}
        if subreddit:
            where.append("p.subreddit_lc=:sub"); args["sub"] = norm_sub(subreddit)
        if pid:
            where.append(_POS); args["pid"] = pid
        if tag:
            where.append("EXISTS (SELECT 1 FROM item_tags it JOIN tags t ON t.id=it.tag_id WHERE it.item_kind='post' AND it.item_id=p.id AND t.name=:tag)")
            args["tag"] = tag
        if after:
            where.append("p.created_utc>=:after"); args["after"] = after
        if before:
            where.append("p.created_utc<:before"); args["before"] = before
        w = " AND ".join(where)
        total = self.conn.execute(f"SELECT COUNT(*) FROM posts_fts JOIN posts p ON p.rowid=posts_fts.rowid WHERE {w}", args).fetchone()[0]
        rows = self.conn.execute(
            "SELECT p.id, p.title, p.subreddit, p.score, p.num_comments, p.created_utc, p.is_removed, "
            "snippet(posts_fts, -1, char(2), char(3), '…', 30) AS snip FROM posts_fts JOIN posts p ON p.rowid=posts_fts.rowid "
            f"WHERE {w} ORDER BY rank LIMIT :limit OFFSET :offset", {**args, "limit": limit, "offset": offset})
        return {"total": total, "rows": [dict(r) for r in rows]}

    def search_comments_facets(self, q: str, subreddit: str | None = None, pid: int | None = None,
                               after: int | None = None, before: int | None = None, limit: int = 40, offset: int = 0) -> dict[str, Any]:
        match = fts.to_match_query(q)
        if not match:
            return {"total": 0, "rows": []}
        where, args = ["comments_fts MATCH :m"], {"m": match}
        if subreddit:
            where.append("p.subreddit_lc=:sub"); args["sub"] = norm_sub(subreddit)
        if pid:
            where.append(_POS); args["pid"] = pid
        if after:
            where.append("c.created_utc>=:after"); args["after"] = after
        if before:
            where.append("c.created_utc<:before"); args["before"] = before
        w = " AND ".join(where)
        join = "FROM comments_fts JOIN comments c ON c.rowid=comments_fts.rowid JOIN posts p ON p.id=c.post_id"
        total = self.conn.execute(f"SELECT COUNT(*) {join} WHERE {w}", args).fetchone()[0]
        rows = self.conn.execute(
            "SELECT c.id, c.post_id, c.author, c.score, c.created_utc, p.title AS post_title, p.subreddit, "
            f"snippet(comments_fts, -1, char(2), char(3), '…', 36) AS snip {join} WHERE {w} ORDER BY rank LIMIT :limit OFFSET :offset",
            {**args, "limit": limit, "offset": offset})
        return {"total": total, "rows": [dict(r) for r in rows]}

    def search_findings_ideas(self, q: str, pid: int | None = None) -> dict[str, list[dict[str, Any]]]:
        words = [w for w in re.findall(r"[\w'\-]+", q.lower())][:6]
        if not words:
            return {"findings": [], "ideas": []}
        def like(cols: list[str]) -> tuple[str, list[str]]:
            parts, args = [], []
            for w in words:
                parts.append("(" + " OR ".join(f"lower(COALESCE({c},'')) LIKE ? ESCAPE '\\'" for c in cols) + ")")
                esc = w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                args += [f"%{esc}%"] * len(cols)
            return " AND ".join(parts), args
        fw, fa = like(["f.title", "f.body_md", "f.why_it_matters"])
        iw, ia = like(["i.title", "i.problem_statement", "i.notes_md"])
        fs = self.conn.execute(f"SELECT f.id, f.title, f.status, f.type, f.project_id FROM findings f WHERE {fw}"
                               + (" AND f.project_id=?" if pid else "") + " LIMIT 30", [*fa, *([pid] if pid else [])])
        ids = self.conn.execute(f"SELECT i.id, i.title, i.status, i.total_score FROM ideas i WHERE {iw}"
                                + (" AND i.project_id=?" if pid else "") + " LIMIT 30", [*ia, *([pid] if pid else [])])
        return {"findings": [dict(r) for r in fs], "ideas": [dict(r) for r in ids]}

    # ---- subreddit explorer -------------------------------------------------------------------
    def subreddit_list(self, tid: int | None = None) -> list[dict[str, Any]]:
        """tid=None: reviewed = distinct posts labelled under any taxonomy, positives hidden (the meaning of 'positive'
        differs per taxonomy). With tid: both counted under that taxonomy only."""
        flt = " AND c.taxonomy_id=?" if tid is not None else ""
        rev = "COUNT(*)" if tid is not None else "COUNT(DISTINCT c.item_id)"
        pos = ("(SELECT COUNT(*) FROM classifications c JOIN posts q ON c.item_kind='post' AND q.id=c.item_id "
               "  WHERE q.subreddit_lc=p.subreddit_lc AND c.is_positive=1" + flt + ")") if tid is not None else "NULL"
        rows = self.conn.execute(
            "SELECT p.subreddit_lc AS name, MIN(p.subreddit) AS display, COUNT(*) AS posts, SUM(p.is_removed) AS removed, "
            "MAX(p.created_utc) AS newest, MIN(p.created_utc) AS oldest, "
            "(SELECT t.subscribers FROM subreddits t WHERE t.name_lc=p.subreddit_lc) AS subscribers, "
            f"(SELECT {rev} FROM classifications c JOIN posts q ON c.item_kind='post' AND q.id=c.item_id "
            f"  WHERE q.subreddit_lc=p.subreddit_lc AND c.classified_by IS NOT 'prefilter'{flt}) AS reviewed, "
            f"{pos} AS positives, "
            "(SELECT GROUP_CONCAT(pr.name || ':' || ps.role, ', ') FROM project_subreddits ps JOIN projects pr ON pr.id=ps.project_id "
            "  WHERE ps.subreddit=p.subreddit_lc) AS used_by "
            "FROM posts p WHERE p.subreddit_lc IS NOT NULL GROUP BY p.subreddit_lc ORDER BY posts DESC",
            [tid, tid] if tid is not None else [])
        return [dict(r) for r in rows]

    def subreddit_detail(self, name: str, tid: int | None = None) -> dict[str, Any] | None:
        name = norm_sub(name)
        stats = self.conn.execute(
            "SELECT COUNT(*) AS posts, SUM(is_removed) AS removed, MAX(created_utc) AS newest, MIN(created_utc) AS oldest, "
            "MIN(subreddit) AS display FROM posts WHERE subreddit_lc=?", (name,)).fetchone()
        meta = self.conn.execute("SELECT * FROM subreddits WHERE name_lc=?", (name,)).fetchone()
        if not stats["posts"] and not meta:
            return None
        if tid is None:  # any taxonomy: distinct posts reviewed, 'positive' has no single meaning
            cls = self.conn.execute(
                "SELECT COUNT(DISTINCT c.item_id) AS reviewed, NULL AS positives FROM classifications c "
                "JOIN posts p ON c.item_kind='post' AND p.id=c.item_id WHERE p.subreddit_lc=? AND c.classified_by IS NOT 'prefilter'",
                (name,)).fetchone()
        else:
            cls = self.conn.execute(
                "SELECT COUNT(*) AS reviewed, SUM(COALESCE(c.is_positive,0)) AS positives FROM classifications c "
                "JOIN posts p ON c.item_kind='post' AND p.id=c.item_id WHERE p.subreddit_lc=? AND c.taxonomy_id=? "
                "AND c.classified_by IS NOT 'prefilter'", (name, tid)).fetchone()
        used = self.conn.execute(
            "SELECT pr.id, pr.name, ps.role, ps.why FROM project_subreddits ps JOIN projects pr ON pr.id=ps.project_id WHERE ps.subreddit=?", (name,))
        watch = self.conn.execute("SELECT * FROM watches WHERE lower(subreddit)=? ORDER BY id LIMIT 1", (name,)).fetchone()
        return {"name": name, "stats": dict(stats), "meta": dict(meta) if meta else None, "classified": dict(cls),
                "projects": [dict(r) for r in used], "watch": dict(watch) if watch else None}

    def subreddit_top_posts(self, name: str, positives_only: bool = False, limit: int = 8, tid: int | None = None) -> list[dict[str, Any]]:
        tid = -1 if tid is None else tid   # no taxonomy chosen: no label-based ranking
        extra = "AND EXISTS (SELECT 1 FROM classifications c WHERE c.item_kind='post' AND c.item_id=p.id AND c.taxonomy_id=:tid AND c.is_positive=1)" if positives_only else ""
        rows = self.conn.execute(
            "SELECT p.id, p.title, p.score, p.num_comments, p.created_utc, p.is_removed, "
            "(SELECT MAX(c.score) FROM classifications c WHERE c.item_kind='post' AND c.item_id=p.id AND c.taxonomy_id=:tid AND c.is_positive=1) AS pain_score "
            f"FROM posts p WHERE p.subreddit_lc=:name {extra} ORDER BY COALESCE(p.num_comments,0) DESC, COALESCE(p.score,0) DESC LIMIT :limit",
            {"name": norm_sub(name), "limit": limit, "tid": tid})
        return [dict(r) for r in rows]

    # ---- trends and digest --------------------------------------------------------------------
    def _subs_clause(self, subs: list[str]) -> tuple[str, list[str]]:
        return (",".join("?" for _ in subs) or "''"), subs

    def newest_post_ts(self, subs: list[str]) -> int | None:
        ph, args = self._subs_clause(subs)
        return self.conn.execute(f"SELECT MAX(created_utc) FROM posts WHERE subreddit_lc IN ({ph})", args).fetchone()[0]

    def unlink_finding_evidence(self, fid: int, kind: str, ref: str) -> int:
        with self.conn:
            return self.conn.execute("DELETE FROM finding_evidence WHERE finding_id=? AND kind=? AND ref_id=?", (fid, kind, ref)).rowcount

    def daily_counts(self, subs: list[str], after: int, before: int, tid: int = -1) -> list[dict[str, Any]]:
        ph, args = self._subs_clause(subs)
        rows = self.conn.execute(
            f"SELECT (p.created_utc/{DAY})*{DAY} AS day, COUNT(*) AS posts, "
            "SUM(EXISTS (SELECT 1 FROM classifications c WHERE c.item_kind='post' AND c.item_id=p.id AND c.taxonomy_id=? AND c.is_positive=1)) AS positives "
            f"FROM posts p WHERE p.subreddit_lc IN ({ph}) AND p.created_utc>=? AND p.created_utc<? GROUP BY day ORDER BY day",
            [tid, *args, after, before])
        return [dict(r) for r in rows]

    def weekly_source_signal(self, subs: list[str], after: int, before: int, tid: int = -1) -> list[dict[str, Any]]:
        ph, args = self._subs_clause(subs)
        rows = self.conn.execute(
            f"SELECT p.subreddit_lc AS sub, (p.created_utc/{7 * DAY})*{7 * DAY} AS week, COUNT(*) AS reviewed, "
            "SUM(COALESCE(c.is_positive,0)) AS positives FROM classifications c JOIN posts p ON c.item_kind='post' AND p.id=c.item_id "
            f"WHERE c.taxonomy_id=? AND c.classified_by IS NOT 'prefilter' AND p.subreddit_lc IN ({ph}) AND p.created_utc>=? AND p.created_utc<? "
            "GROUP BY sub, week ORDER BY sub, week", [tid, *args, after, before])
        return [dict(r) for r in rows]

    def post_texts(self, subs: list[str], after: int, before: int, limit: int = 6000) -> list[tuple[str, str]]:
        ph, args = self._subs_clause(subs)
        rows = self.conn.execute(
            f"SELECT p.title, substr(COALESCE(p.selftext,''),1,400) AS body FROM posts p WHERE p.subreddit_lc IN ({ph}) "
            "AND p.created_utc>=? AND p.created_utc<? AND p.is_removed=0 LIMIT ?", [*args, after, before, limit])
        return [(r["title"] or "", r["body"] or "") for r in rows]

    def tag_weekly(self, pid: int, after: int, before: int, top: int = 6) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            f"SELECT t.name, (p.created_utc/{7 * DAY})*{7 * DAY} AS week, COUNT(DISTINCT p.id) AS n FROM item_tags it "
            "JOIN tags t ON t.id=it.tag_id JOIN posts p ON it.item_kind='post' AND p.id=it.item_id "
            "WHERE it.project_id IN (0,?) AND p.created_utc>=? AND p.created_utc<? "
            "AND t.name IN (SELECT t2.name FROM item_tags i2 JOIN tags t2 ON t2.id=i2.tag_id WHERE i2.project_id IN (0,?) "
            "GROUP BY t2.id ORDER BY COUNT(*) DESC LIMIT ?) GROUP BY t.name, week ORDER BY t.name, week", (pid, after, before, pid, top))
        return [dict(r) for r in rows]

    def digest_posts(self, subs: list[str], after: int, before: int, limit: int = 8, tid: int = -1, pid: int = 0) -> dict[str, Any]:
        ph, args = self._subs_clause(subs)
        per_sub = self.conn.execute(
            f"SELECT p.subreddit_lc AS sub, COUNT(*) AS posts, SUM(p.is_removed) AS removed FROM posts p WHERE p.subreddit_lc IN ({ph}) "
            "AND p.created_utc>=? AND p.created_utc<? GROUP BY sub ORDER BY posts DESC", [*args, after, before])
        top = self.conn.execute(
            "SELECT p.id, p.subreddit, p.title, p.score, p.num_comments, p.created_utc, "
            "(SELECT MAX(c.score) FROM classifications c WHERE c.item_kind='post' AND c.item_id=p.id AND c.taxonomy_id=? AND c.is_positive=1) AS pain_score, "
            "(SELECT ii.takeaway FROM item_insights ii WHERE ii.item_kind='post' AND ii.item_id=p.id "
            " AND ii.project_id IN (0, ?) ORDER BY ii.project_id DESC LIMIT 1) AS takeaway "
            f"FROM posts p WHERE p.subreddit_lc IN ({ph}) AND p.created_utc>=? AND p.created_utc<? AND p.is_removed=0 "
            "ORDER BY (pain_score IS NULL), pain_score DESC, COALESCE(p.num_comments,0) DESC LIMIT ?",
            [tid, pid, *args, after, before, limit])
        unrev = self.conn.execute(
            f"SELECT COUNT(*) FROM posts p WHERE p.subreddit_lc IN ({ph}) AND p.created_utc>=? AND p.created_utc<? AND p.is_removed=0 "
            "AND NOT EXISTS (SELECT 1 FROM classifications c WHERE c.item_kind='post' AND c.item_id=p.id AND c.taxonomy_id=?)",
            [*args, after, before, tid]).fetchone()[0] if tid != -1 else 0
        return {"per_sub": [dict(r) for r in per_sub], "top": [dict(r) for r in top], "unreviewed": unrev}

    def findings_since(self, pid: int, ts: int) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT id, type, title, status, confidence, created_at FROM findings WHERE project_id=? AND created_at>=? ORDER BY id DESC", (pid, ts))]

    def actions_changed_since(self, pid: int, ts: int) -> dict[str, list[dict[str, Any]]]:
        q = lambda w, *a: [dict(r) for r in self.conn.execute(  # noqa: E731
            f"SELECT id, title, status, owner, due FROM action_items WHERE project_id=? AND {w} ORDER BY id DESC", (pid, *a))]
        return {"done": q("done_at>=?", ts), "created": q("created_at>=?", ts)}

    # ---- export -------------------------------------------------------------------------------
    def export_posts(self, pid: int, limit: int = 20000) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT p.id, p.subreddit, p.title, p.created_utc, p.score, p.num_comments, p.permalink, p.is_removed, "
            "(SELECT MAX(c.score) FROM classifications c WHERE c.item_kind='post' AND c.item_id=p.id AND c.taxonomy_id=:tid AND c.is_positive=1) AS pain_score, "
            "(SELECT ii.takeaway FROM item_insights ii WHERE ii.item_kind='post' AND ii.item_id=p.id AND ii.project_id IN (0,:pid) ORDER BY ii.project_id DESC LIMIT 1) AS takeaway, "
            "(SELECT GROUP_CONCAT(t.name, ' ') FROM item_tags it JOIN tags t ON t.id=it.tag_id WHERE it.item_kind='post' AND it.item_id=p.id AND it.project_id IN (0,:pid)) AS tags "
            f"FROM posts p WHERE {_POS} ORDER BY p.created_utc DESC LIMIT :limit", {"pid": pid, "limit": limit, "tid": self._tid(pid)})
        return [dict(r) for r in rows]

    def thread_stats(self, post_id: str) -> dict[str, Any] | None:
        """Seeded-thread signal: how much of a thread's stored comments the original poster wrote."""
        r = self.conn.execute(
            "SELECT p.author AS op, COUNT(c.id) AS n, SUM(c.author = p.author) AS by_op, COUNT(DISTINCT c.author) AS authors "
            "FROM posts p JOIN comments c ON c.post_id=p.id WHERE p.id=? GROUP BY p.id", (post_id,)).fetchone()
        if not r or not r["n"]:
            return None
        d = dict(r)
        d["op_share"] = round((d["by_op"] or 0) / d["n"], 3)
        return d
