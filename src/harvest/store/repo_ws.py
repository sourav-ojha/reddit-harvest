"""SQL for phase A (v2): the research workspace: project memory, sources with roles, tags, insights, findings,
action items, versioned summaries, activity log. Mixed into Repo (store/repo.py). Nothing outside store/ writes SQL."""
from __future__ import annotations

import json
import re
import time
from typing import Any

TAG_RE = re.compile(r"^[a-z0-9][a-z0-9_.:\-]{0,39}$")
_WS = re.compile(r"\s+")


def norm_tag(raw: str) -> str | None:
    t = _WS.sub("-", str(raw).strip().lower()).strip("-#")
    return t if TAG_RE.match(t) else None


def norm_sub(raw: str) -> str:
    return str(raw).strip().lower().removeprefix("/").removeprefix("r/").strip("/")


def _squash(s: str | None) -> str:
    return _WS.sub(" ", (s or "")).strip().lower()


class WorkspaceRepo:
    # ---- projects -----------------------------------------------------------------------------
    def project_row(self, project: str | int) -> dict[str, Any] | None:
        if isinstance(project, int) or (isinstance(project, str) and project.isdigit()):
            r = self.conn.execute("SELECT * FROM projects WHERE id=?", (int(project),)).fetchone()
            if r:
                return dict(r)
        r = self.conn.execute("SELECT * FROM projects WHERE name=?", (str(project),)).fetchone()
        return dict(r) if r else None

    def _tid(self, pid: int) -> int:
        """Current-version id of the project's taxonomy; -1 (matches nothing) when it has none."""
        t = self.project_taxonomy(pid)
        return t["id"] if t else -1

    def project_taxonomy(self, pid: int) -> dict[str, Any] | None:
        """Latest version of the project's default taxonomy, or None when the project has none."""
        r = self.conn.execute(
            "SELECT t.id, t.name, t.version, t.schema_json FROM projects p JOIN taxonomies t ON t.name=p.default_taxonomy "
            "WHERE p.id=? ORDER BY t.version DESC LIMIT 1", (pid,)).fetchone()
        return dict(r) if r else None

    def touch_project(self, pid: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (int(time.time()), pid))

    def update_project(self, pid: int, fields: dict[str, Any]) -> None:
        allowed = {"goal", "status", "question", "last_reviewed_at", "default_taxonomy", "method_md"}
        sets = {k: v for k, v in fields.items() if k in allowed}
        if not sets:
            return
        with self.conn:
            self.conn.execute(
                f"UPDATE projects SET {', '.join(f'{k}=?' for k in sets)}, updated_at=? WHERE id=?",
                (*sets.values(), int(time.time()), pid),
            )

    def log(self, pid: int, actor: str, what: str, detail: str | None = None) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO activity_log(project_id, ts, actor, what, detail) VALUES (?,?,?,?,?)",
                (pid, int(time.time()), actor, what, (detail or "")[:500] or None),
            )

    def activity(self, pid: int, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT ts, actor, what, detail FROM activity_log WHERE project_id=? ORDER BY id DESC LIMIT ?", (pid, limit)
        )
        return [dict(r) for r in rows]

    def projects_overview(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT p.*, "
            "(SELECT COUNT(*) FROM project_subreddits s WHERE s.project_id=p.id AND s.role!='rejected') AS sources, "
            "(SELECT COUNT(*) FROM findings f WHERE f.project_id=p.id AND f.status!='rejected') AS findings, "
            "(SELECT COUNT(*) FROM action_items a WHERE a.project_id=p.id AND a.status IN ('todo','doing')) AS open_actions, "
            "(SELECT COUNT(*) FROM ideas i WHERE i.project_id=p.id AND i.status!='dropped') AS ideas, "
            "(SELECT MAX(ts) FROM activity_log l WHERE l.project_id=p.id) AS last_activity "
            "FROM projects p ORDER BY CASE p.status WHEN 'active' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END, "
            "COALESCE(p.updated_at, p.created_at) DESC"
        )
        return [dict(r) for r in rows]

    def merge_projects(self, src_ids: list[int], dst_id: int) -> dict[str, int]:
        """Move everything owned by the source projects into dst, then delete the (now empty) source projects.
        Rows that would collide on a primary key stay with dst (the source copy is dropped with its project)."""
        moved: dict[str, int] = {}
        with self.conn:
            for sid in src_ids:
                if sid == dst_id:
                    continue
                for table, ignore in (("project_items", True), ("project_subreddits", True), ("notes", False),
                                      ("findings", False), ("action_items", False), ("project_summaries", False),
                                      ("activity_log", False)):
                    if table == "project_summaries":  # versions are per project: renumber after the current max
                        base = self.conn.execute("SELECT COALESCE(MAX(version),0) FROM project_summaries WHERE project_id=?",
                                                 (dst_id,)).fetchone()[0]
                        ids = [r[0] for r in self.conn.execute(
                            "SELECT id FROM project_summaries WHERE project_id=? ORDER BY version", (sid,))]
                        for i, rid in enumerate(ids, 1):
                            self.conn.execute("UPDATE project_summaries SET project_id=?, version=? WHERE id=?",
                                              (dst_id, base + i, rid))
                        moved[table] = moved.get(table, 0) + len(ids)
                        continue
                    cur = self.conn.execute(f"UPDATE {'OR IGNORE ' if ignore else ''}{table} SET project_id=? WHERE project_id=?",
                                            (dst_id, sid))
                    moved[table] = moved.get(table, 0) + cur.rowcount
                src_name = self.conn.execute("SELECT name FROM projects WHERE id=?", (sid,)).fetchone()
                cur = self.conn.execute("UPDATE ideas SET project_id=? WHERE project_id=? OR project=?",
                                        (dst_id, sid, src_name["name"] if src_name else None))
                moved["ideas"] = moved.get("ideas", 0) + cur.rowcount
                self.conn.execute("UPDATE item_tags SET project_id=? WHERE project_id=?", (dst_id, sid))
                self.conn.execute("UPDATE OR IGNORE item_insights SET project_id=? WHERE project_id=?", (dst_id, sid))
                self.conn.execute("DELETE FROM projects WHERE id=?", (sid,))
            dst = self.conn.execute("SELECT name FROM projects WHERE id=?", (dst_id,)).fetchone()
            if dst:
                self.conn.execute("UPDATE ideas SET project=? WHERE project_id=?", (dst["name"], dst_id))
            self.conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (int(time.time()), dst_id))
        return moved

    # ---- sources ------------------------------------------------------------------------------
    def upsert_project_subreddit(self, pid: int, name: str, role: str | None, why: str | None,
                                 yield_note: str | None, added_by: str) -> None:
        now = int(time.time())
        with self.conn:
            self.conn.execute(
                "INSERT INTO project_subreddits(project_id, subreddit, role, why, yield_note, added_by, added_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(project_id, subreddit) DO UPDATE SET "
                "role=COALESCE(?, role), why=COALESCE(?, why), yield_note=COALESCE(?, yield_note), updated_at=?",
                (pid, name, role or "candidate", why, yield_note, added_by, now, now, role, why, yield_note, now),
            )

    def remove_project_subreddit(self, pid: int, name: str) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM project_subreddits WHERE project_id=? AND subreddit=?", (pid, name))
        return cur.rowcount > 0

    def project_sources(self, pid: int) -> list[dict[str, Any]]:
        """Sources with live stats computed from the store (never stale): posts stored, review coverage, signal rate."""
        rows = self.conn.execute(
            "SELECT s.subreddit, s.role, s.why, s.yield_note, s.updated_at, "
            "  COALESCE(a.posts, 0) AS posts_stored, a.newest, a.oldest, "
            "  COALESCE(a.removed, 0) AS removed, COALESCE(c.reviewed, 0) AS reviewed, COALESCE(c.positives, 0) AS positives, "
            "  w.name AS watch, w.enabled AS watch_enabled, w.last_run_at, w.last_status, "
            "  (SELECT t.subscribers FROM subreddits t WHERE t.name_lc = s.subreddit) AS subscribers "
            "FROM project_subreddits s "
            "LEFT JOIN (SELECT subreddit_lc, COUNT(*) posts, MAX(created_utc) newest, MIN(created_utc) oldest, "
            "           SUM(is_removed) removed FROM posts GROUP BY subreddit_lc) a ON a.subreddit_lc = s.subreddit "
            "LEFT JOIN (SELECT p.subreddit_lc, COUNT(*) reviewed, SUM(COALESCE(cl.is_positive, 0)) positives "
            "           FROM classifications cl JOIN posts p ON cl.item_kind='post' AND p.id = cl.item_id "
            "           WHERE cl.classified_by IS NOT 'prefilter' AND cl.taxonomy_id = ? "
            "           GROUP BY p.subreddit_lc) c ON c.subreddit_lc = s.subreddit "
            "LEFT JOIN (SELECT subreddit, MIN(name) name, MAX(enabled) enabled, MAX(last_run_at) last_run_at, "
            "           MAX(last_status) last_status FROM watches WHERE subreddit IS NOT NULL "
            "           GROUP BY lower(subreddit)) w ON lower(w.subreddit) = s.subreddit "
            "WHERE s.project_id=? ORDER BY CASE s.role WHEN 'core' THEN 0 WHEN 'candidate' THEN 1 ELSE 2 END, "
            "COALESCE(a.posts,0) DESC",
            (self._tid(pid), pid),
        )
        out = []
        for r in rows:
            d = dict(r)
            n = d["posts_stored"]
            d["removed_ratio"] = round(d["removed"] / n, 3) if n else None
            d["signal_rate"] = round(d["positives"] / d["reviewed"], 3) if d["reviewed"] else None
            out.append(d)
        return out

    def subreddit_backlog(self, subs: list[str], taxonomy_id: int | None = None) -> dict[str, int]:
        """Posts per subreddit still unclassified under this taxonomy: the same rule as unclassified_posts, so the
        dashboard and get_unclassified agree. No taxonomy -> empty (nothing can be 'unreviewed')."""
        if not subs or taxonomy_id is None:
            return {}
        ph = ",".join("?" for _ in subs)
        rows = self.conn.execute(
            f"SELECT p.subreddit_lc s, COUNT(*) n FROM posts p WHERE p.subreddit_lc IN ({ph}) AND p.is_removed=0 "
            "AND COALESCE(p.selftext,'') NOT IN ('[removed]', '[deleted]') AND NOT EXISTS "
            "(SELECT 1 FROM classifications c WHERE c.item_kind='post' AND c.item_id=p.id AND c.taxonomy_id=?) "
            "GROUP BY p.subreddit_lc",
            [*subs, taxonomy_id],
        )
        return {r["s"]: r["n"] for r in rows}

    def all_subreddits_overview(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT p.subreddit_lc AS subreddit, MIN(p.subreddit) AS display, COUNT(*) AS posts, SUM(p.is_removed) AS removed, "
            "MAX(p.created_utc) AS newest, MIN(p.created_utc) AS oldest, "
            "(SELECT GROUP_CONCAT(pr.name || ':' || ps.role, ', ') FROM project_subreddits ps "
            " JOIN projects pr ON pr.id = ps.project_id WHERE ps.subreddit = p.subreddit_lc) AS used_by "
            "FROM posts p WHERE p.subreddit_lc IS NOT NULL GROUP BY p.subreddit_lc HAVING COUNT(*) > 1 ORDER BY posts DESC"
        )
        return [dict(r) for r in rows]

    # ---- tags & insights ----------------------------------------------------------------------
    def _tag_id(self, name: str) -> int:
        self.conn.execute("INSERT OR IGNORE INTO tags(name, created_at) VALUES (?,?)", (name, int(time.time())))
        return self.conn.execute("SELECT id FROM tags WHERE name=?", (name,)).fetchone()[0]

    def tag_items(self, items: list[tuple[str, str]], tags: list[str], project_id: int, added_by: str) -> int:
        now = int(time.time())
        n = 0
        with self.conn:
            for tag in tags:
                tid = self._tag_id(tag)
                for kind, ref in items:
                    cur = self.conn.execute(
                        "INSERT OR IGNORE INTO item_tags(item_kind, item_id, tag_id, project_id, added_by, created_at) "
                        "VALUES (?,?,?,?,?,?)", (kind, ref, tid, project_id, added_by, now),
                    )
                    n += cur.rowcount
        return n

    def untag_item(self, kind: str, ref: str, tag: str, project_id: int | None = None) -> int:
        sql = ("DELETE FROM item_tags WHERE item_kind=? AND item_id=? AND tag_id=(SELECT id FROM tags WHERE name=?)")
        args: list[Any] = [kind, ref, tag]
        if project_id is not None:
            sql += " AND project_id=?"
            args.append(project_id)
        with self.conn:
            return self.conn.execute(sql, args).rowcount

    def item_tags(self, kind: str, ref: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT t.name, it.project_id, it.added_by FROM item_tags it JOIN tags t ON t.id=it.tag_id "
            "WHERE it.item_kind=? AND it.item_id=? ORDER BY t.name", (kind, ref),
        )
        return [dict(r) for r in rows]

    def list_tags(self, project_id: int | None = None, limit: int = 200) -> list[dict[str, Any]]:
        if project_id is None:
            rows = self.conn.execute(
                "SELECT t.name, COUNT(*) AS uses FROM item_tags it JOIN tags t ON t.id=it.tag_id "
                "GROUP BY t.id ORDER BY uses DESC, t.name LIMIT ?", (limit,))
        else:
            rows = self.conn.execute(
                "SELECT t.name, COUNT(*) AS uses FROM item_tags it JOIN tags t ON t.id=it.tag_id "
                "WHERE it.project_id IN (0, ?) GROUP BY t.id ORDER BY uses DESC, t.name LIMIT ?", (project_id, limit))
        return [dict(r) for r in rows]

    def item_text(self, kind: str, ref: str) -> str | None:
        """Stored text of a post (title + selftext) or comment (body); None if the item is not stored."""
        if kind == "post":
            r = self.conn.execute("SELECT title, selftext FROM posts WHERE id=?", (ref,)).fetchone()
            return f"{r['title'] or ''}\n{r['selftext'] or ''}" if r else None
        r = self.conn.execute("SELECT body FROM comments WHERE id=?", (ref,)).fetchone()
        return (r["body"] or "") if r else None

    def verify_quote(self, kind: str, ref: str, quote: str | None) -> int | None:
        """1 = quote appears verbatim (whitespace/case-insensitive) in the stored text, 0 = it does not, None = no quote."""
        if not quote:
            return None
        text = self.item_text(kind, ref)
        return 1 if text is not None and _squash(quote) in _squash(text) else 0

    def save_insights(self, pid: int, rows: list[dict[str, Any]], created_by: str) -> int:
        now = int(time.time())
        with self.conn:
            for r in rows:
                self.conn.execute(
                    "INSERT INTO item_insights(item_kind, item_id, project_id, takeaway, quote, quote_verified, "
                    "worth_acting_on, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(item_kind, item_id, project_id) DO UPDATE SET takeaway=COALESCE(excluded.takeaway, takeaway), "
                    "quote=COALESCE(excluded.quote, quote), quote_verified=COALESCE(excluded.quote_verified, quote_verified), "
                    "worth_acting_on=excluded.worth_acting_on, created_by=excluded.created_by, created_at=excluded.created_at",
                    (r["kind"], r["ref_id"], pid, r.get("takeaway"), r.get("quote"), r.get("quote_verified"),
                     1 if r.get("worth_acting_on") else 0, created_by, now),
                )
        return len(rows)

    def set_worth_acting(self, pid: int, kind: str, ref: str, flag: bool, created_by: str) -> None:
        """Toggle 'worth acting on' without touching an existing takeaway or quote."""
        with self.conn:
            self.conn.execute(
                "INSERT INTO item_insights(item_kind, item_id, project_id, worth_acting_on, created_by, created_at) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(item_kind, item_id, project_id) DO UPDATE SET worth_acting_on=excluded.worth_acting_on",
                (kind, ref, pid, 1 if flag else 0, created_by, int(time.time())))

    def item_insights(self, kind: str, ref: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT i.*, p.name AS project FROM item_insights i LEFT JOIN projects p ON p.id=i.project_id "
            "WHERE i.item_kind=? AND i.item_id=?", (kind, ref))
        return [dict(r) for r in rows]

    def existing_items(self, kind: str, ids: list[str]) -> set[str]:
        if not ids:
            return set()
        ph = ",".join("?" for _ in ids)
        table = "posts" if kind == "post" else "comments"
        return {r[0] for r in self.conn.execute(f"SELECT id FROM {table} WHERE id IN ({ph})", ids)}

    # ---- findings -----------------------------------------------------------------------------
    def insert_finding(self, pid: int, f: dict[str, Any], created_by: str) -> int:
        now = int(time.time())
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO findings(project_id, type, title, body_md, why_it_matters, confidence, status, idea_id, "
                "created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (pid, f.get("type", "signal"), f["title"], f.get("body_md"), f.get("why_it_matters"),
                 f.get("confidence"), f.get("status", "new"), f.get("idea_id"), created_by, now, now),
            )
        return cur.lastrowid

    def update_finding(self, fid: int, fields: dict[str, Any]) -> None:
        allowed = {"type", "title", "body_md", "why_it_matters", "confidence", "status", "idea_id"}
        sets = {k: v for k, v in fields.items() if k in allowed}
        if not sets:
            return
        with self.conn:
            self.conn.execute(
                f"UPDATE findings SET {', '.join(f'{k}=?' for k in sets)}, updated_at=? WHERE id=?",
                (*sets.values(), int(time.time()), fid),
            )

    def link_finding_evidence(self, fid: int, rows: list[dict[str, Any]]) -> int:
        now = int(time.time())
        with self.conn:
            self.conn.executemany(
                "INSERT INTO finding_evidence(finding_id, kind, ref_id, stance, quote, quote_verified, created_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(finding_id, kind, ref_id) DO UPDATE SET "
                "stance=excluded.stance, quote=excluded.quote, quote_verified=excluded.quote_verified",
                [(fid, r["kind"], r["ref_id"], r.get("stance", "support"), r.get("quote"), r.get("quote_verified"), now)
                 for r in rows],
            )
        return len(rows)

    def get_finding(self, fid: int) -> dict[str, Any] | None:
        r = self.conn.execute("SELECT * FROM findings WHERE id=?", (fid,)).fetchone()
        return dict(r) if r else None

    def finding_evidence(self, fid: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT e.kind, e.ref_id, e.stance, e.quote, e.quote_verified, "
            "COALESCE(p.subreddit, pc.subreddit) AS subreddit, COALESCE(p.title, pc.title) AS title, "
            "COALESCE(p.permalink, pc.permalink) AS permalink, COALESCE(p.id, pc.id) AS post_id, "
            "c.author AS comment_author "
            "FROM finding_evidence e "
            "LEFT JOIN posts p ON e.kind='post' AND p.id=e.ref_id "
            "LEFT JOIN comments c ON e.kind='comment' AND c.id=e.ref_id "
            "LEFT JOIN posts pc ON pc.id=c.post_id WHERE e.finding_id=? ORDER BY e.stance, e.created_at", (fid,))
        return [dict(r) for r in rows]

    def project_findings(self, pid: int, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        sql = ("SELECT f.*, (SELECT COUNT(*) FROM finding_evidence e WHERE e.finding_id=f.id AND e.stance='support') AS support, "
               "(SELECT COUNT(*) FROM finding_evidence e WHERE e.finding_id=f.id AND e.stance='counter') AS counter "
               "FROM findings f WHERE f.project_id=?")
        args: list[Any] = [pid]
        if status:
            sql += " AND f.status=?"
            args.append(status)
        sql += " ORDER BY CASE f.status WHEN 'confirmed' THEN 0 WHEN 'new' THEN 1 ELSE 2 END, COALESCE(f.confidence,0) DESC, f.id DESC LIMIT ?"
        args.append(limit)
        return [dict(r) for r in self.conn.execute(sql, args)]

    # ---- actions ------------------------------------------------------------------------------
    def insert_action(self, pid: int, a: dict[str, Any], created_by: str) -> int:
        now = int(time.time())
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO action_items(project_id, title, detail, status, priority, owner, due, related_finding_id, "
                "related_idea_id, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, a["title"], a.get("detail"), a.get("status", "todo"), a.get("priority", 2), a.get("owner", "you"),
                 a.get("due"), a.get("related_finding_id"), a.get("related_idea_id"), created_by, now, now),
            )
        return cur.lastrowid

    def get_action(self, aid: int) -> dict[str, Any] | None:
        r = self.conn.execute("SELECT * FROM action_items WHERE id=?", (aid,)).fetchone()
        return dict(r) if r else None

    def update_action(self, aid: int, fields: dict[str, Any]) -> None:
        allowed = {"title", "detail", "status", "priority", "owner", "due", "related_finding_id", "related_idea_id"}
        sets = {k: v for k, v in fields.items() if k in allowed}
        now = int(time.time())
        if "status" in sets:
            sets["done_at"] = now if sets["status"] == "done" else None
        if not sets:
            return
        with self.conn:
            self.conn.execute(
                f"UPDATE action_items SET {', '.join(f'{k}=?' for k in sets)}, updated_at=? WHERE id=?",
                (*sets.values(), now, aid),
            )

    def project_actions(self, pid: int, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        sql = ("SELECT a.*, f.title AS finding_title, i.title AS idea_title FROM action_items a "
               "LEFT JOIN findings f ON f.id=a.related_finding_id LEFT JOIN ideas i ON i.id=a.related_idea_id "
               "WHERE a.project_id=?")
        args: list[Any] = [pid]
        if status == "open":
            sql += " AND a.status IN ('todo','doing')"
        elif status:
            sql += " AND a.status=?"
            args.append(status)
        sql += (" ORDER BY CASE a.status WHEN 'doing' THEN 0 WHEN 'todo' THEN 1 WHEN 'done' THEN 2 ELSE 3 END, a.priority, "
                "COALESCE(a.due, 9999999999), a.id LIMIT ?")
        args.append(limit)
        return [dict(r) for r in self.conn.execute(sql, args)]

    # ---- summaries ----------------------------------------------------------------------------
    def add_summary(self, pid: int, summary_md: str, key_findings: list[str], open_questions: list[str],
                    created_by: str) -> int:
        now = int(time.time())
        with self.conn:
            ver = self.conn.execute(
                "SELECT COALESCE(MAX(version),0)+1 FROM project_summaries WHERE project_id=?", (pid,)).fetchone()[0]
            self.conn.execute(
                "INSERT INTO project_summaries(project_id, version, summary_md, key_findings_json, open_questions_json, "
                "created_by, created_at) VALUES (?,?,?,?,?,?,?)",
                (pid, ver, summary_md, json.dumps(key_findings), json.dumps(open_questions), created_by, now),
            )
            self.conn.execute("UPDATE projects SET summary_md=?, updated_at=?, last_reviewed_at=? WHERE id=?",
                              (summary_md, now, now, pid))
        return ver

    def latest_summary(self, pid: int) -> dict[str, Any] | None:
        r = self.conn.execute(
            "SELECT * FROM project_summaries WHERE project_id=? ORDER BY version DESC LIMIT 1", (pid,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["key_findings"] = json.loads(d.pop("key_findings_json") or "[]")
        d["open_questions"] = json.loads(d.pop("open_questions_json") or "[]")
        return d

    def summaries(self, pid: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT version, created_by, created_at, summary_md FROM project_summaries WHERE project_id=? "
            "ORDER BY version DESC", (pid,))
        return [dict(r) for r in rows]

    # ---- project posts / ideas ----------------------------------------------------------------
    def project_posts(self, pid: int, subreddit: str | None = None, tag: str | None = None, label: str = "all",
                      q: str | None = None, sort: str = "recent", limit: int = 50, offset: int = 0) -> dict[str, Any]:
        """Posts from the project's non-rejected sources, with review state, insight and tags."""
        where = ["p.subreddit_lc IN (SELECT subreddit FROM project_subreddits WHERE project_id=:pid AND role!='rejected')"]
        args: dict[str, Any] = {"pid": pid, "tid": self._tid(pid)}
        if subreddit:
            where.append("p.subreddit_lc=:sub")
            args["sub"] = norm_sub(subreddit)
        if tag:
            where.append("EXISTS (SELECT 1 FROM item_tags it JOIN tags t ON t.id=it.tag_id WHERE it.item_kind='post' "
                         "AND it.item_id=p.id AND t.name=:tag AND it.project_id IN (0,:pid))")
            args["tag"] = tag
        if q:
            where.append("p.rowid IN (SELECT rowid FROM posts_fts WHERE posts_fts MATCH :q)")
            args["q"] = q
        reviewed = ("EXISTS (SELECT 1 FROM classifications c WHERE c.item_kind='post' AND c.item_id=p.id "
                    "AND c.taxonomy_id=:tid AND c.classified_by IS NOT 'prefilter')")
        if label == "positive":
            where.append("EXISTS (SELECT 1 FROM classifications c WHERE c.item_kind='post' AND c.item_id=p.id AND c.taxonomy_id=:tid AND c.is_positive=1)")
        elif label == "reviewed":
            where.append(reviewed)
        elif label == "unreviewed":
            where.append(f"NOT {reviewed} AND p.is_removed=0")
        elif label == "insight":
            where.append("EXISTS (SELECT 1 FROM item_insights ii WHERE ii.item_kind='post' AND ii.item_id=p.id AND ii.project_id IN (0,:pid))")
        elif label == "actionable":
            where.append("EXISTS (SELECT 1 FROM item_insights ii WHERE ii.item_kind='post' AND ii.item_id=p.id AND ii.worth_acting_on=1 AND ii.project_id IN (0,:pid))")
        order = {"recent": "p.created_utc DESC", "comments": "COALESCE(p.num_comments,0) DESC", "score": "COALESCE(p.score,0) DESC",
                 "signal": "COALESCE((SELECT MAX(c.score) FROM classifications c WHERE c.item_kind='post' AND c.item_id=p.id AND c.taxonomy_id=:tid AND c.is_positive=1),-1) DESC, p.created_utc DESC"}.get(sort, "p.created_utc DESC")
        total = self.conn.execute(f"SELECT COUNT(*) FROM posts p WHERE {' AND '.join(where)}", args).fetchone()[0]
        rows = self.conn.execute(
            "SELECT p.id, p.subreddit, p.title, p.score, p.num_comments, p.created_utc, p.permalink, p.is_removed, "
            "p.comments_stored, "
            "(SELECT MAX(c.score) FROM classifications c WHERE c.item_kind='post' AND c.item_id=p.id AND c.taxonomy_id=:tid AND c.is_positive=1) AS pain_score, "
            f"{reviewed} AS reviewed, "
            "(SELECT ii.takeaway FROM item_insights ii WHERE ii.item_kind='post' AND ii.item_id=p.id AND ii.project_id IN (0,:pid) "
            " ORDER BY ii.project_id DESC LIMIT 1) AS takeaway, "
            "(SELECT GROUP_CONCAT(t.name, ',') FROM item_tags it JOIN tags t ON t.id=it.tag_id WHERE it.item_kind='post' "
            " AND it.item_id=p.id AND it.project_id IN (0,:pid)) AS tags "
            f"FROM posts p WHERE {' AND '.join(where)} ORDER BY {order} LIMIT :limit OFFSET :offset",
            {**args, "limit": limit, "offset": offset},
        )
        return {"total": total, "rows": [dict(r) for r in rows]}

    def project_ideas(self, pid: int, name: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT id, title, status, maintenance_profile, demand_score, feasibility_score, total_score, domain "
            "FROM ideas WHERE project_id=? OR project=? ORDER BY COALESCE(total_score,0) DESC", (pid, name))
        return [dict(r) for r in rows]

    def project_counts(self, pid: int) -> dict[str, int]:
        subs = "SELECT subreddit FROM project_subreddits WHERE project_id=? AND role!='rejected'"
        tid = self._tid(pid)
        q = lambda s, *a: self.conn.execute(s, a).fetchone()[0]  # noqa: E731
        return {
            "posts": q(f"SELECT COUNT(*) FROM posts WHERE subreddit_lc IN ({subs})", pid),
            "reviewed": q(f"SELECT COUNT(*) FROM classifications c JOIN posts p ON c.item_kind='post' AND p.id=c.item_id "
                          f"WHERE c.taxonomy_id=? AND c.classified_by IS NOT 'prefilter' AND p.subreddit_lc IN ({subs})", tid, pid),
            "positives": q(f"SELECT COUNT(*) FROM classifications c JOIN posts p ON c.item_kind='post' AND p.id=c.item_id "
                           f"WHERE c.taxonomy_id=? AND c.is_positive=1 AND p.subreddit_lc IN ({subs})", tid, pid),
            "unreviewed": q(f"SELECT COUNT(*) FROM posts p WHERE p.is_removed=0 AND COALESCE(p.selftext,'') NOT IN ('[removed]','[deleted]') "
                            f"AND p.subreddit_lc IN ({subs}) AND NOT EXISTS (SELECT 1 FROM classifications c "
                            "WHERE c.item_kind='post' AND c.item_id=p.id AND c.taxonomy_id=?)", pid, tid) if tid != -1 else 0,
            "findings": q("SELECT COUNT(*) FROM findings WHERE project_id=? AND status!='rejected'", pid),
            "findings_new": q("SELECT COUNT(*) FROM findings WHERE project_id=? AND status='new'", pid),
            "open_actions": q("SELECT COUNT(*) FROM action_items WHERE project_id=? AND status IN ('todo','doing')", pid),
            "tagged_posts": q("SELECT COUNT(DISTINCT item_id) FROM item_tags WHERE item_kind='post' AND project_id IN (0,?)", pid),
        }

    # ---- post page ----------------------------------------------------------------------------
    def post_classifications(self, post_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT c.labels_json, c.is_positive, c.score, c.rationale, c.classified_by, c.classified_at, c.review_status, "
            "t.name AS taxonomy FROM classifications c JOIN taxonomies t ON t.id=c.taxonomy_id "
            "WHERE c.item_kind='post' AND c.item_id=? AND c.classified_by IS NOT 'prefilter'", (post_id,))
        out = []
        for r in rows:
            d = dict(r)
            d["labels"] = json.loads(d.pop("labels_json") or "{}")
            out.append(d)
        return out

    def post_projects(self, post_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT DISTINCT pr.id, pr.name FROM projects pr JOIN project_subreddits ps ON ps.project_id=pr.id "
            "JOIN posts p ON p.subreddit_lc=ps.subreddit WHERE p.id=? AND ps.role!='rejected'", (post_id,))
        return [dict(r) for r in rows]

    def post_findings(self, post_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT DISTINCT f.id, f.title, f.status, f.project_id FROM findings f JOIN finding_evidence e ON e.finding_id=f.id "
            "WHERE (e.kind='post' AND e.ref_id=?) OR (e.kind='comment' AND e.ref_id IN (SELECT id FROM comments WHERE post_id=?))",
            (post_id, post_id))
        return [dict(r) for r in rows]

    def post_comments(self, post_id: str, limit: int = 300) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT id, parent_id, author, body, score, created_utc, depth, is_removed FROM comments "
            "WHERE post_id=? ORDER BY created_utc LIMIT ?", (post_id, limit))
        return [dict(r) for r in rows]

    # ---- attention (home page) ---------------------------------------------------------------
    def attention(self) -> dict[str, Any]:
        now = int(time.time())
        return {
            "failed_watches": [dict(r) for r in self.conn.execute(
                "SELECT name, last_status, last_error, last_run_at FROM watches WHERE enabled=1 AND last_status IS NOT NULL "
                "AND last_status NOT IN ('ok', 'done')")],
            "overdue_actions": [dict(r) for r in self.conn.execute(
                "SELECT a.id, a.title, a.due, p.name AS project, a.project_id FROM action_items a "
                "JOIN projects p ON p.id=a.project_id WHERE a.status IN ('todo','doing') AND a.due IS NOT NULL AND a.due < ? "
                "ORDER BY a.due", (now,))],
            "pending_requests": [dict(r) for r in self.conn.execute(
                "SELECT id, kind, created_at, created_by FROM requests WHERE status='pending' ORDER BY id")],
            "new_findings": [dict(r) for r in self.conn.execute(
                "SELECT f.id, f.title, f.project_id, p.name AS project FROM findings f JOIN projects p ON p.id=f.project_id "
                "WHERE f.status='new' ORDER BY f.id DESC LIMIT 10")],
        }

    def recent_activity(self, limit: int = 15) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT l.ts, l.actor, l.what, l.detail, p.name AS project, l.project_id FROM activity_log l "
            "JOIN projects p ON p.id=l.project_id ORDER BY l.id DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]
