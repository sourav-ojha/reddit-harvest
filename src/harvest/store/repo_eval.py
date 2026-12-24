"""Storage for the evaluation harness (Research Quality v1, C1). Mixed into Repo.

Rule: every statement here that writes touches an eval_* table only. Reads of posts, comments and classifications are
read-only copies used to build a frozen snapshot."""
from __future__ import annotations

import json
from typing import Any


def _j(s: str | None) -> Any:
    return json.loads(s) if s else None


class EvalRepo:
    # ------------------------------------------------------------------------------ read-only pool access --
    def eval_pool_posts(self, subs: list[str]) -> list[dict[str, Any]]:
        """Candidate posts for a set: non-removed posts of the given sources, with their stored-comment counts."""
        if not subs:
            return []
        q = ",".join("?" for _ in subs)
        rows = self.conn.execute(
            "SELECT p.id, p.subreddit, p.subreddit_lc, p.author, p.title, p.selftext, p.url, p.permalink, p.domain, "
            "p.score, p.num_comments, p.upvote_ratio, p.created_utc, p.link_flair_text, p.is_self, "
            "(SELECT COUNT(*) FROM comments c WHERE c.post_id=p.id) AS comments_stored_n "
            f"FROM posts p WHERE p.subreddit_lc IN ({q}) AND p.is_removed=0 "
            "AND COALESCE(p.selftext,'') NOT IN ('[removed]','[deleted]') ORDER BY p.id", subs)
        return [dict(r) for r in rows]

    def eval_post_row(self, post_id: str) -> dict[str, Any] | None:
        r = self.conn.execute(
            "SELECT p.id, p.subreddit, p.subreddit_lc, p.author, p.title, p.selftext, p.url, p.permalink, p.domain, "
            "p.score, p.num_comments, p.upvote_ratio, p.created_utc, p.link_flair_text, p.is_self, "
            "(SELECT COUNT(*) FROM comments c WHERE c.post_id=p.id) AS comments_stored_n FROM posts p WHERE p.id=?",
            (post_id,)).fetchone()
        return dict(r) if r else None

    def eval_post_comments(self, post_id: str, limit: int = 15) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT id, parent_id, author, body, score, created_utc, depth FROM comments "
            "WHERE post_id=? AND is_removed=0 AND COALESCE(body,'') NOT IN ('[removed]','[deleted]') "
            "ORDER BY score DESC, id LIMIT ?", (post_id, limit))
        return [dict(r) for r in rows]

    def eval_production_labels(self, taxonomy_id: int) -> list[dict[str, Any]]:
        """Existing model-made post labels (not prefilter skips) of one taxonomy version: the baseline predictions."""
        rows = self.conn.execute(
            "SELECT item_id, labels_json, is_positive, score, rationale, classified_by, classified_at, review_status "
            "FROM classifications WHERE item_kind='post' AND taxonomy_id=? AND COALESCE(classified_by,'')!='prefilter' "
            "ORDER BY item_id", (taxonomy_id,))
        return [dict(r) for r in rows]

    def eval_taxonomy_by_id(self, tid: int) -> dict[str, Any] | None:
        r = self.conn.execute("SELECT * FROM taxonomies WHERE id=?", (tid,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["schema"] = json.loads(d.pop("schema_json"))
        return d

    # ------------------------------------------------------------------------------------------- sets --
    def eval_create_set(self, name: str, project_id: int | None, taxonomy_id: int, seed: int, spec: dict[str, Any],
                        items: list[dict[str, Any]], now: int) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO eval_sets(name, project_id, taxonomy_id, seed, spec_json, created_at) VALUES (?,?,?,?,?,?)",
                (name, project_id, taxonomy_id, seed, json.dumps(spec, ensure_ascii=False), now))
            sid = int(cur.lastrowid)
            self.conn.executemany(
                "INSERT INTO eval_items(set_id, post_id, split, stratum_json, selection_reason, content_hash, snapshot_json) "
                "VALUES (?,?,?,?,?,?,?)",
                [(sid, i["post_id"], i["split"], json.dumps(i["stratum"]), i["reason"], i["content_hash"],
                  json.dumps(i["snapshot"], ensure_ascii=False)) for i in items])
        return sid

    def eval_get_set(self, ref: str | int) -> dict[str, Any] | None:
        if isinstance(ref, int) or (isinstance(ref, str) and ref.isdigit()):
            r = self.conn.execute("SELECT * FROM eval_sets WHERE id=?", (int(ref),)).fetchone()
        else:
            r = self.conn.execute("SELECT * FROM eval_sets WHERE name=?", (str(ref),)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["spec"] = _j(d.pop("spec_json"))
        return d

    def eval_list_sets(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT s.id, s.name, s.taxonomy_id, s.seed, s.created_at, s.locked_at, "
            "(SELECT COUNT(*) FROM eval_items i WHERE i.set_id=s.id) AS items, "
            "(SELECT COUNT(*) FROM eval_runs r WHERE r.set_id=s.id) AS runs FROM eval_sets s ORDER BY s.id")
        return [dict(r) for r in rows]

    def eval_lock_set(self, set_id: int, now: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE eval_sets SET locked_at=? WHERE id=? AND locked_at IS NULL", (now, set_id))

    def eval_items(self, set_id: int, split: str | None = None, with_snapshot: bool = True) -> list[dict[str, Any]]:
        sql = "SELECT post_id, split, stratum_json, selection_reason, content_hash"
        sql += ", snapshot_json" if with_snapshot else ""
        sql += " FROM eval_items WHERE set_id=?"
        args: list[Any] = [set_id]
        if split and split != "all":
            sql += " AND split=?"
            args.append(split)
        out = []
        for r in self.conn.execute(sql + " ORDER BY post_id", args):
            d = dict(r)
            d["stratum"] = _j(d.pop("stratum_json"))
            if with_snapshot:
                d["snapshot"] = _j(d.pop("snapshot_json"))
            out.append(d)
        return out

    def eval_comment_stats(self, post_id: str) -> dict[str, Any]:
        """Read-only facts about a post's stored comments (for provenance): totals, removed/deleted, sources, fetch times."""
        r = self.conn.execute(
            "SELECT COUNT(*) AS total, "
            "SUM(CASE WHEN is_removed=1 OR COALESCE(body,'') IN ('[removed]','[deleted]','') THEN 1 ELSE 0 END) AS unusable, "
            "MIN(fetched_at) AS first_fetched, MAX(fetched_at) AS last_fetched, GROUP_CONCAT(DISTINCT source) AS sources "
            "FROM comments WHERE post_id=?", (post_id,)).fetchone()
        post = self.conn.execute("SELECT comments_fetched_at, num_comments FROM posts WHERE id=?", (post_id,)).fetchone()
        total, unusable = r["total"] or 0, r["unusable"] or 0
        return {"total": total, "unusable": unusable, "usable": total - unusable, "first_fetched": r["first_fetched"],
                "last_fetched": r["last_fetched"], "sources": sorted((r["sources"] or "").split(",")) if r["sources"] else [],
                "post_comments_fetched_at": post["comments_fetched_at"] if post else None,
                "reported_now": post["num_comments"] if post else None}

    def eval_labelled_by_reviewers(self, set_id: int) -> set[str]:
        """Posts with a label from any NON-baseline run. Their frozen context must never change."""
        rows = self.conn.execute(
            "SELECT DISTINCT l.post_id FROM eval_labels l JOIN eval_runs r ON r.id=l.run_id "
            "WHERE r.set_id=? AND r.kind!='baseline'", (set_id,))
        return {r[0] for r in rows}

    def eval_patch_snapshot_comments(self, set_id: int, post_id: str, patch: dict[str, Any]) -> None:
        """Merge ONLY comment-related keys into a frozen snapshot. Post content and content_hash are never touched."""
        allowed = {"comments", "comments_stored", "comments_hash", "comments_context"}
        if set(patch) - allowed:
            raise ValueError(f"only {sorted(allowed)} may be patched, got {sorted(set(patch) - allowed)}")
        with self.conn:
            row = self.conn.execute("SELECT snapshot_json FROM eval_items WHERE set_id=? AND post_id=?", (set_id, post_id)).fetchone()
            snap = json.loads(row["snapshot_json"])
            snap.update(patch)
            self.conn.execute("UPDATE eval_items SET snapshot_json=? WHERE set_id=? AND post_id=?",
                              (json.dumps(snap, ensure_ascii=False), set_id, post_id))

    # ------------------------------------------------------------------------------------------- runs --
    def eval_create_run(self, set_id: int, kind: str, label: str, taxonomy_id: int, profile: str,
                        config: dict[str, Any], by: str, now: int) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO eval_runs(set_id, kind, label, taxonomy_id, profile, config_json, created_at, created_by) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (set_id, kind, label, taxonomy_id, profile, json.dumps(config, ensure_ascii=False), now, by))
        return int(cur.lastrowid)

    def eval_get_run(self, set_id: int, label: str) -> dict[str, Any] | None:
        r = self.conn.execute("SELECT * FROM eval_runs WHERE set_id=? AND label=?", (set_id, label)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["config"] = _j(d.pop("config_json")) or {}
        return d

    def eval_list_runs(self, set_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT r.id, r.kind, r.label, r.taxonomy_id, r.profile, r.created_at, r.created_by, "
            "(SELECT COUNT(*) FROM eval_labels l WHERE l.run_id=r.id) AS labelled FROM eval_runs r "
            "WHERE r.set_id=? ORDER BY r.id", (set_id,))
        return [dict(r) for r in rows]

    def eval_insert_labels(self, run_id: int, rows: list[dict[str, Any]], now: int) -> tuple[int, list[str]]:
        """Insert only; an existing (run, post) label is never overwritten. Returns (saved, already_labelled)."""
        saved, existing = 0, []
        with self.conn:
            for r in rows:
                cur = self.conn.execute(
                    "INSERT OR IGNORE INTO eval_labels(run_id, post_id, labels_json, is_positive, rationale, context_json, "
                    "created_at) VALUES (?,?,?,?,?,?,?)",
                    (run_id, r["post_id"], json.dumps(r["labels"], ensure_ascii=False, sort_keys=True), r["is_positive"],
                     r.get("rationale"), json.dumps(r["context"], ensure_ascii=False, sort_keys=True), now))
                if cur.rowcount:
                    saved += 1
                else:
                    existing.append(r["post_id"])
        return saved, existing

    def eval_run_labels(self, run_id: int) -> dict[str, dict[str, Any]]:
        out = {}
        for r in self.conn.execute(
                "SELECT post_id, labels_json, is_positive, rationale, context_json, created_at FROM eval_labels WHERE run_id=?",
                (run_id,)):
            d = dict(r)
            d["labels"] = _j(d.pop("labels_json"))
            d["context"] = _j(d.pop("context_json"))
            out[d["post_id"]] = d
        return out

    # ------------------------------------------------------------------------------------- reference --
    def eval_reference(self, set_id: int) -> dict[str, dict[str, Any]]:
        out = {}
        for r in self.conn.execute("SELECT * FROM eval_reference WHERE set_id=?", (set_id,)):
            d = dict(r)
            d["labels"] = _j(d.pop("labels_json"))
            d["disagreements"] = _j(d.pop("disagreements_json"))
            out[d["post_id"]] = d
        return out

    def eval_upsert_reference(self, set_id: int, post_id: str, now: int, **f: Any) -> None:
        """Insert or update one reference row. Only the keys given are changed."""
        cols = {"status", "audit_selected", "labels", "is_positive", "basis", "disagreements", "off_topic",
                "reviewer_note", "adjudicated_by", "adjudicated_at"}
        bad = set(f) - cols
        if bad:
            raise ValueError(f"unknown reference columns {sorted(bad)}")
        vals = dict(f)
        for k_py, k_db in (("labels", "labels_json"), ("disagreements", "disagreements_json")):
            if k_py in vals:
                v = vals.pop(k_py)
                vals[k_db] = None if v is None else json.dumps(v, ensure_ascii=False, sort_keys=True)
        vals["updated_at"] = now
        with self.conn:
            exists = self.conn.execute("SELECT 1 FROM eval_reference WHERE set_id=? AND post_id=?", (set_id, post_id)).fetchone()
            if exists:
                sets = ", ".join(f"{k}=?" for k in vals)
                self.conn.execute(f"UPDATE eval_reference SET {sets} WHERE set_id=? AND post_id=?",
                                  (*vals.values(), set_id, post_id))
            else:
                vals.setdefault("status", "pending")
                keys = ", ".join(["set_id", "post_id", *vals])
                qs = ", ".join("?" for _ in range(2 + len(vals)))
                self.conn.execute(f"INSERT INTO eval_reference({keys}) VALUES ({qs})", (set_id, post_id, *vals.values()))

    # ----------------------------------------------------------------------------------- holdout log --
    def eval_log_holdout(self, set_id: int, run_label: str | None, action: str, note: str | None, now: int) -> None:
        with self.conn:
            self.conn.execute("INSERT INTO eval_holdout_log(set_id, run_label, action, note, created_at) VALUES (?,?,?,?,?)",
                              (set_id, run_label, action, note, now))

    def eval_holdout_log(self, set_id: int) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT run_label, action, note, created_at FROM eval_holdout_log WHERE set_id=? ORDER BY id", (set_id,))]
