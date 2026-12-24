"""SQL for research runs: work items, budget ledger, signals, opportunities, shared request pacing.

Methods marked (tx) never commit. Call them inside `engine_tx()`, so that a result and everything derived from it are
stored together or not at all.
"""
from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..engine.llm import LLMResult

EPS = 1e-9


def _j(x: Any) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


class EngineRepo:
    @contextmanager
    def engine_tx(self) -> Iterator[None]:
        """One short write transaction. Never hold it during a model or network call."""
        c = self.conn
        c.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            c.rollback()
            raise
        c.commit()

    # ---- runs ---------------------------------------------------------------------------------
    def engine_create_run(self, pid: int, objective: str, config: dict, budget_usd: float, now: int) -> int:
        with self.engine_tx():
            return self.conn.execute(
                "INSERT INTO runs(project_id, objective, config_json, budget_usd, created_at) VALUES (?,?,?,?,?)",
                (pid, objective, _j(config), budget_usd, now)).lastrowid

    def engine_run(self, run_id: int) -> dict[str, Any] | None:
        r = self.conn.execute("SELECT r.*, p.name AS project FROM runs r JOIN projects p ON p.id=r.project_id WHERE r.id=?",
                              (run_id,)).fetchone()
        return {**dict(r), "config": json.loads(r["config_json"])} if r else None

    def engine_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT r.id, p.name AS project, r.status, r.status_reason, r.objective, r.created_at, r.finished_at, r.report_path "
            "FROM runs r JOIN projects p ON p.id=r.project_id ORDER BY r.id DESC LIMIT ?", (limit,))]

    def engine_set_run(self, run_id: int, **fields: Any) -> None:
        allowed = {"status", "status_reason", "cancel_requested", "report_path", "started_at", "finished_at"}
        assert set(fields) <= allowed
        with self.engine_tx():
            self.conn.execute(f"UPDATE runs SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?", (*fields.values(), run_id))

    # ---- work items ---------------------------------------------------------------------------
    def engine_add_items(self, run_id: int, stage: str, items: Iterable[tuple[str, str]], now: int) -> int:
        with self.engine_tx():
            before = self.conn.total_changes
            self.conn.executemany(
                "INSERT OR IGNORE INTO work_items(run_id, stage, item_key, input_hash, created_at) VALUES (?,?,?,?,?)",
                [(run_id, stage, k, h, now) for k, h in items])
            return self.conn.total_changes - before

    def engine_add_plan(self, run_id: int, stage: str, units: dict[str, Any], now: int) -> None:
        """The units of a stage and the record that planning is finished, in one transaction."""
        with self.engine_tx():
            self.conn.executemany("INSERT INTO work_items(run_id, stage, item_key, input_hash, created_at) VALUES (?,?,?,'',?)",
                                  [(run_id, stage, k, now) for k in units])
            self.conn.execute("INSERT INTO work_items(run_id, stage, item_key, input_hash, status, output_json, created_at, finished_at) "
                              "VALUES (?,?,'plan','','done',?,?,?)", (run_id, f"plan:{stage}", json.dumps({"units": units}, ensure_ascii=False), now, now))

    def engine_next_items(self, run_id: int, stage: str, now: int, limit: int) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM work_items WHERE run_id=? AND stage=? AND status='pending' AND not_before<=? ORDER BY id LIMIT ?",
            (run_id, stage, now, limit))]

    def engine_next_wait(self, run_id: int, stage: str) -> int | None:
        return self.conn.execute("SELECT MIN(not_before) FROM work_items WHERE run_id=? AND stage=? AND status='pending'",
                                 (run_id, stage)).fetchone()[0]

    def engine_mark_running(self, item_id: int, now: int, input_hash: str = "") -> None:
        with self.engine_tx():
            self.conn.execute("UPDATE work_items SET status='running', input_hash=? WHERE id=? AND status='pending'", (input_hash, item_id))

    def engine_finish_item(self, item_id: int, status: str, output: dict | None, now: int, error_class: str | None = None,
                           error_text: str | None = None) -> bool:
        """(tx) False if the item was already finished; the caller must then store nothing."""
        return self.conn.execute(
            "UPDATE work_items SET status=?, output_json=?, error_class=?, error_text=?, finished_at=? "
            "WHERE id=? AND status IN ('pending', 'running')",
            (status, None if output is None else _j(output), error_class, (error_text or "")[:500] or None, now, item_id)).rowcount == 1

    def engine_retry_item(self, item_id: int, not_before: int, error_class: str, error_text: str, count_attempt: bool) -> None:
        with self.engine_tx():
            self.conn.execute(
                "UPDATE work_items SET status='pending', not_before=?, attempts=attempts+?, error_class=?, error_text=? "
                "WHERE id=? AND status='running'", (not_before, int(count_attempt), error_class, error_text[:500], item_id))

    def engine_skip_pending(self, run_id: int, stage: str, error_class: str, text: str, now: int) -> int:
        with self.engine_tx():
            return self.conn.execute(
                "UPDATE work_items SET status='skipped', error_class=?, error_text=?, finished_at=? "
                "WHERE run_id=? AND stage=? AND status='pending'", (error_class, text, now, run_id, stage)).rowcount

    def engine_requeue_dead(self, run_id: int) -> int:
        with self.engine_tx():
            return self.conn.execute("UPDATE work_items SET status='pending', attempts=0, not_before=0, finished_at=NULL "
                                     "WHERE run_id=? AND status='dead'", (run_id,)).rowcount

    def engine_stage_counts(self, run_id: int) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        for r in self.conn.execute("SELECT stage, status, COUNT(*) n FROM work_items WHERE run_id=? GROUP BY 1, 2", (run_id,)):
            out.setdefault(r["stage"], {})[r["status"]] = r["n"]
        return out

    def engine_problems(self, run_id: int) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT stage, status, error_class, COUNT(*) AS items, MIN(error_text) AS example FROM work_items "
            "WHERE run_id=? AND status IN ('dead', 'skipped') GROUP BY 1, 2, 3 ORDER BY MIN(id)", (run_id,))]

    def engine_outputs(self, run_id: int, stage: str) -> dict[str, dict]:
        return {r["item_key"]: json.loads(r["output_json"]) for r in self.conn.execute(
            "SELECT item_key, output_json FROM work_items WHERE run_id=? AND stage=? AND status='done' ORDER BY id", (run_id, stage))}

    def engine_reusable(self, pid: int, stage: str, input_hash: str) -> dict | None:
        """An earlier answer to exactly the same question, in the same project only."""
        r = self.conn.execute(
            "SELECT w.output_json FROM work_items w JOIN runs r ON r.id=w.run_id WHERE w.stage=? AND w.input_hash=? "
            "AND w.status='done' AND r.project_id=? ORDER BY w.id DESC LIMIT 1", (stage, input_hash, pid)).fetchone()
        return json.loads(r[0]) if r else None

    def engine_recover(self, run_id: int, now: int) -> dict[str, int]:
        """After a crash: running items become pending again; calls without a result keep their full reservation as cost."""
        with self.engine_tx():
            items = self.conn.execute("UPDATE work_items SET status='pending' WHERE run_id=? AND status='running'", (run_id,)).rowcount
            calls = self.conn.execute(
                "UPDATE llm_calls SET state='settled', outcome='lost', cost_usd=reserved_usd, cost_known=0, finished_at=? "
                "WHERE run_id=? AND state='reserved'", (now, run_id)).rowcount
        return {"items": items, "calls": calls}

    # ---- budget ledger ------------------------------------------------------------------------
    _COMMITTED = "SELECT COALESCE(SUM(CASE state WHEN 'reserved' THEN reserved_usd ELSE cost_usd END), 0) FROM llm_calls WHERE run_id=?"

    def engine_reserve(self, run_id: int, item_id: int | None, stage: str, worst_usd: float, stage_limits: dict[str, float],
                       provider: str, model: str, effort: str | None, prompt_version: str, now: int) -> int | None:
        """Check and reserve in one write transaction, so parallel callers cannot both take the last money."""
        with self.engine_tx():
            budget = self.conn.execute("SELECT budget_usd FROM runs WHERE id=?", (run_id,)).fetchone()[0]
            total = self.conn.execute(self._COMMITTED, (run_id,)).fetchone()[0]
            in_stage = self.conn.execute(self._COMMITTED + " AND stage=?", (run_id, stage)).fetchone()[0]
            if total + worst_usd > budget + EPS or in_stage + worst_usd > stage_limits[stage] + EPS:
                return None
            return self.conn.execute(
                "INSERT INTO llm_calls(run_id, work_item_id, stage, provider, model, effort, prompt_version, reserved_usd, started_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)", (run_id, item_id, stage, provider, model, effort, prompt_version, worst_usd, now)).lastrowid

    def engine_settle(self, call_id: int, res: "LLMResult", now: int) -> None:
        u = res.usage
        with self.engine_tx():
            self.conn.execute(
                "UPDATE llm_calls SET state='settled', outcome=?, cost_usd=CASE WHEN ? THEN ? ELSE reserved_usd END, cost_known=?, "
                "tokens_in=?, tokens_cache_write=?, tokens_cache_read=?, tokens_out=?, web_searches=?, duration_s=?, quota_json=?, "
                "error_text=?, finished_at=? WHERE id=? AND state='reserved'",
                (res.status, res.cost_known, u.list_cost_usd, int(res.cost_known), u.input, u.cache_write, u.cache_read, u.output,
                 u.web_searches, res.duration_s, _j(res.quota) if res.quota else None, (res.error or "")[:500] or None, now, call_id))

    def engine_spend(self, run_id: int) -> dict[str, float]:
        r = self.conn.execute(
            "SELECT COALESCE(SUM(CASE WHEN state='settled' THEN cost_usd END), 0) AS settled_usd, "
            "COALESCE(SUM(CASE WHEN state='reserved' THEN reserved_usd END), 0) AS reserved_usd, "
            "COALESCE(SUM(CASE WHEN cost_known=0 THEN cost_usd END), 0) AS unknown_cost_usd, COUNT(*) AS calls "
            "FROM llm_calls WHERE run_id=?", (run_id,)).fetchone()
        return dict(r)

    def engine_usage(self, run_id: int) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT stage, model, COUNT(*) AS calls, SUM(outcome='ok') AS ok, "
            "SUM(COALESCE(tokens_in,0)+COALESCE(tokens_cache_write,0)+COALESCE(tokens_cache_read,0)) AS tokens_in, "
            "SUM(COALESCE(tokens_out,0)) AS tokens_out, SUM(COALESCE(web_searches,0)) AS web_searches, SUM(cost_usd) AS cost_usd, "
            "SUM(COALESCE(duration_s,0)) AS seconds, MAX(cost_usd - reserved_usd) AS worst_overrun_usd "
            "FROM llm_calls WHERE run_id=? AND state='settled' GROUP BY stage, model ORDER BY MIN(id)", (run_id,))]

    def engine_quota(self, run_id: int) -> tuple[dict, dict]:
        rows = [json.loads(r[0]) for r in self.conn.execute(
            "SELECT quota_json FROM llm_calls WHERE run_id=? AND quota_json IS NOT NULL ORDER BY finished_at, id", (run_id,))]
        return (rows[0], rows[-1]) if rows else ({}, {})

    # ---- reading the corpus -------------------------------------------------------------------
    def engine_candidate_posts(self, subs: list[str], after: int, before: int) -> list[dict[str, Any]]:
        """Stored, readable posts of these communities. Posts used by any evaluation set are left out, so a run can neither
        learn from them nor disturb them."""
        marks = ",".join("?" * len(subs))
        return [dict(r) for r in self.conn.execute(
            f"SELECT id, subreddit, subreddit_lc, author, title, selftext, num_comments, score, created_utc, permalink, comments_stored "
            f"FROM posts WHERE subreddit_lc IN ({marks}) AND created_utc BETWEEN ? AND ? AND is_removed=0 "
            "AND length(COALESCE(selftext,'')) >= 80 AND id NOT IN (SELECT post_id FROM eval_items) "
            "ORDER BY subreddit_lc, COALESCE(num_comments,0) DESC, COALESCE(score,0) DESC, id", (*subs, after, before))]

    def engine_thread(self, post_id: str, limit: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        post = dict(self.conn.execute("SELECT id, subreddit, subreddit_lc, author, title, selftext, created_utc, permalink "
                                      "FROM posts WHERE id=?", (post_id,)).fetchone())
        cs = self.conn.execute(
            "SELECT id, author, body, created_utc, score FROM comments WHERE post_id=? AND is_removed=0 "
            "AND COALESCE(body,'') NOT IN ('', '[removed]', '[deleted]') ORDER BY COALESCE(score,0) DESC, id LIMIT ?", (post_id, limit))
        return post, sorted((dict(r) for r in cs), key=lambda r: (r["created_utc"] or 0, r["id"]))

    # ---- signals and opportunities ------------------------------------------------------------
    _SIGNAL = ("run_id project_id post_id item_kind item_id author_key community said_at stance role certainty actor job obstacle "
               "workaround tools_json payment quote created_at").split()

    def engine_add_signals(self, rows: list[dict[str, Any]]) -> int:
        """(tx)"""
        n = 0
        for r in rows:
            n += self.conn.execute(f"INSERT OR IGNORE INTO signals({', '.join(self._SIGNAL)}) VALUES ({','.join('?' * len(self._SIGNAL))})",
                                   [r[c] for c in self._SIGNAL]).rowcount
        return n

    def engine_signals(self, run_id: int) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM signals WHERE run_id=? ORDER BY id", (run_id,))]

    def engine_add_opportunity(self, run_id: int, pid: int, key: str, title: str, problem: str, customer: str, evidence: dict,
                               signal_ids: list[int], now: int) -> int:
        """(tx)"""
        oid = self.conn.execute(
            "INSERT INTO opportunities(run_id, project_id, cluster_key, title, problem, customer, evidence_json, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)", (run_id, pid, key, title, problem, customer, _j(evidence), now)).lastrowid
        self.conn.executemany("INSERT INTO opportunity_signals(opportunity_id, signal_id) VALUES (?,?)", [(oid, s) for s in signal_ids])
        return oid

    def engine_update_opportunity(self, oid: int, **fields: Any) -> None:
        """(tx)"""
        assert set(fields) <= {"title", "problem", "customer", "evidence_json", "outcome", "outcome_json"}
        vals = [_j(v) if k.endswith("_json") else v for k, v in fields.items()]
        self.conn.execute(f"UPDATE opportunities SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?", (*vals, oid))

    def engine_drop_signals(self, oid: int, signal_ids: list[int]) -> None:
        """(tx)"""
        self.conn.executemany("UPDATE opportunity_signals SET kept=0 WHERE opportunity_id=? AND signal_id=?", [(oid, s) for s in signal_ids])

    def engine_opportunities(self, run_id: int) -> list[dict[str, Any]]:
        out = []
        for r in self.conn.execute("SELECT * FROM opportunities WHERE run_id=? ORDER BY id", (run_id,)):
            d = dict(r)
            d["evidence"] = json.loads(d.pop("evidence_json"))
            d["outcome_info"] = json.loads(d.pop("outcome_json") or "{}")
            out.append(d)
        return out

    def engine_opportunity_signals(self, oid: int) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT s.*, p.permalink FROM opportunity_signals o JOIN signals s ON s.id=o.signal_id LEFT JOIN posts p ON p.id=s.post_id "
            "WHERE o.opportunity_id=? AND o.kept=1 ORDER BY s.id", (oid,))]

    def engine_put_statements(self, oid: int, classes: tuple[str, ...], rows: list[dict[str, Any]], now: int) -> None:
        """(tx) Replaces the statements of the given classes, so repeating a step cannot duplicate them."""
        self.conn.execute(f"DELETE FROM opportunity_statements WHERE opportunity_id=? AND class IN ({','.join('?' * len(classes))})",
                          (oid, *classes))
        self.conn.executemany(
            "INSERT INTO opportunity_statements(opportunity_id, ref, class, topic, text, url, excerpt, signal_id, refs_json, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(oid, r["ref"], r["class"], r.get("topic"), r["text"], r.get("url"), r.get("excerpt"), r.get("signal_id"),
              _j(r.get("refs", [])), now) for r in rows])

    def engine_statements(self, oid: int) -> list[dict[str, Any]]:
        return [{**dict(r), "refs": json.loads(r["refs_json"])} for r in self.conn.execute(
            "SELECT * FROM opportunity_statements WHERE opportunity_id=? ORDER BY id", (oid,))]

    # ---- request pacing shared by all processes -----------------------------------------------
    def reserve_source_slot(self, source: str, min_interval: float, now: float, max_wait: float | None) -> float | None:
        """Seconds to wait before sending, or None if that is longer than max_wait (nothing is reserved then)."""
        with self.engine_tx():
            r = self.conn.execute("SELECT next_slot_at FROM source_pacer WHERE source=?", (source,)).fetchone()
            slot = max(r[0] if r else 0.0, now)
            if max_wait is not None and slot - now > max_wait:
                return None
            self.conn.execute("INSERT INTO source_pacer(source, next_slot_at) VALUES (?,?) "
                              "ON CONFLICT(source) DO UPDATE SET next_slot_at=excluded.next_slot_at", (source, slot + min_interval))
        return slot - now

    def push_source_slot(self, source: str, until: float) -> None:
        with self.engine_tx():
            self.conn.execute("INSERT INTO source_pacer(source, next_slot_at) VALUES (?,?) "
                              "ON CONFLICT(source) DO UPDATE SET next_slot_at=MAX(next_slot_at, excluded.next_slot_at)", (source, until))

    def source_slot_wait(self, source: str, now: float) -> float:
        r = self.conn.execute("SELECT next_slot_at FROM source_pacer WHERE source=?", (source,)).fetchone()
        return max(0.0, r[0] - now) if r else 0.0
