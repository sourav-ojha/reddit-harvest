"""Deterministic run loop. Code decides what happens next; the model only answers bounded questions.

All database work happens on the calling thread. Worker threads do nothing but wait for the model.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
import signal
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import prompts, report
from .llm import PAUSE, RETRY, LLMProvider, LLMRequest, LLMResult
from .stages import STAGES, BadAnswer, Ctx, SourceUnavailable, Stage

log = logging.getLogger("harvest.engine")

# Shares of the run limit in fifteenths. They add up to 15, so an early stage cannot use up a later one's money.
SHARES = {"triage": 2.6, "extract": 4.8, "cluster": 1.0, "verify": 1.1, "research": 3.3, "evaluate": 1.3, "skeptic": 0.9}
FINAL = ("completed", "cancelled")


class EngineBusy(RuntimeError):
    pass


@dataclass
class RunConfig:
    subreddits: list[str] = field(default_factory=list)     # empty: the project's core and candidate communities
    collect: bool = True
    window_days: int = 180
    requests_per_source: int = 2
    max_posts: int = 1000
    max_threads: int = 400
    max_comment_fetches: int = 40
    comments_per_thread: int = 40
    max_signals: int = 600
    max_verified: int = 12
    max_researched: int = 8
    max_opportunities: int = 5
    triage_batch: int = 20
    extract_batch: int = 5
    parallel: int = 4
    budget_usd: float = 15.0                                # list-price equivalent
    max_attempts: int = 3
    retry_wait_s: tuple[int, ...] = (15, 60)
    quota_stop: dict[str, float] = field(default_factory=lambda: {"five_hour": 0.80, "seven_day": 0.90})
    model: str = "claude-opus-5-6"
    efforts: dict[str, str] = field(default_factory=lambda: {
        "triage": "low", "extract": "medium", "cluster": "medium", "verify": "low", "research": "medium", "evaluate": "medium", "skeptic": "medium"})
    prompt_version: str = prompts.VERSION

    def __post_init__(self) -> None:
        for name, lo, hi in (("parallel", 1, 4), ("max_opportunities", 1, 5), ("budget_usd", 0.01, 15.0), ("max_posts", 1, 2000),
                             ("window_days", 1, 3650), ("requests_per_source", 1, 10), ("max_comment_fetches", 0, 100)):
            if not lo <= getattr(self, name) <= hi:
                raise ValueError(f"{name} must be between {lo} and {hi}")

    def stage_limits(self) -> dict[str, float]:
        return {k: self.budget_usd * v / 15 for k, v in SHARES.items()}


class Runner:
    def __init__(self, svc: Any, provider: LLMProvider, out_dir: Path | None = None, sleep: Callable[[float], None] = time.sleep):
        self.svc, self.repo, self.provider, self.sleep = svc, svc.repo, provider, sleep
        self.out_dir = Path(out_dir or svc.s.db_path.parent / "reports")
        self.lock_path = Path(out_dir or svc.s.db_path.parent) / "engine.lock"
        self.interrupted = threading.Event()

    # ---------------------------------------------------------------- entry points
    def create(self, project: str, objective: str, cfg: RunConfig) -> int:
        p = self.repo.project_row(project)
        if not p:
            raise ValueError(f"project {project!r} does not exist")
        if not objective.strip():
            raise ValueError("an objective is required")
        if not cfg.subreddits:
            cfg.subreddits = [s["subreddit"] for s in self.repo.project_sources(p["id"]) if s["role"] in ("core", "candidate")]
        cfg.subreddits = sorted({s.lower().removeprefix("r/") for s in cfg.subreddits})
        if not cfg.subreddits:
            raise ValueError("the project has no core or candidate communities; add some or pass them explicitly")
        return self.repo.engine_create_run(p["id"], objective.strip(), asdict(cfg), cfg.budget_usd, self.svc._now())

    def minimum_budget(self, cfg: RunConfig) -> float:
        """Smallest run limit with which every stage can start at least one call, even with an empty input."""
        need = 0.0
        for st in STAGES:
            if st.model:
                req = LLMRequest(st.name, st.system, "", st.schema, cfg.model, cfg.efforts[st.name], st.capabilities, st.max_out, max_cost_usd=st.max_cost)
                need = max(need, self.provider.worst_case_usd(req) * 15 / SHARES[st.name])
        return round(need + 0.005, 2)

    @contextmanager
    def lock(self) -> Iterator[None]:
        """The operating system releases this when the process dies, so there is no stale state to clean up."""
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise EngineBusy("another research run is active") from None
            yield
        finally:
            os.close(fd)

    def run(self, run_id: int) -> str:
        """Start or continue a run. Returns its status."""
        run = self.repo.engine_run(run_id)
        if not run:
            raise ValueError(f"run {run_id} does not exist")
        if run["status"] in FINAL:
            return run["status"]
        with self.lock(), self._signals():
            rec = self.repo.engine_recover(run_id, self.svc._now())
            if any(rec.values()):
                log.warning("run %s: resumed after an interruption, %s", run_id, rec)
            self.repo.engine_set_run(run_id, status="running", status_reason=None, started_at=run["started_at"] or self.svc._now(), finished_at=None)
            cfg = {k: v for k, v in run["config"].items() if k in RunConfig.__dataclass_fields__}
            c = Ctx(run, RunConfig(**cfg), self.repo, self.svc)
            try:
                status, reason = self._stages(c)
                if status in FINAL or status in ("blocked", "failed"):
                    self.repo.engine_set_run(run_id, report_path=str(report.finish(c, self.out_dir, status, reason)))
            except BaseException as e:
                self.repo.engine_set_run(run_id, status="failed", status_reason=f"{type(e).__name__}: {e}"[:500], finished_at=self.svc._now())
                raise
            self.repo.engine_set_run(run_id, status=status, status_reason=reason, finished_at=self.svc._now())
        log.info("run %s: %s %s", run_id, status, reason or "")
        return status

    @contextmanager
    def _signals(self) -> Iterator[None]:
        """Ctrl-C and kill let active calls finish, so their answers and costs are not lost."""
        if threading.current_thread() is not threading.main_thread():
            yield
            return
        old = {s: signal.signal(s, lambda *_: self.interrupted.set()) for s in (signal.SIGINT, signal.SIGTERM)}
        try:
            yield
        finally:
            for s, h in old.items():
                signal.signal(s, h)

    # ---------------------------------------------------------------- stages
    def _stages(self, c: Ctx) -> tuple[str, str | None]:
        for st in STAGES:
            plan = self._plan(c, st)
            stop = self._model_stage(c, st, plan) if st.model else self._code_stage(c, st, plan)
            stop = stop or self._stop(c) or self._too_many_dead(c, st)
            counts = self.repo.engine_stage_counts(c.id).get(st.name, {})
            log.info("run %s: %-8s %s, list-price equivalent so far $%.2f", c.id, st.name, counts or "nothing to do",
                     self.repo.engine_spend(c.id)["settled_usd"])
            if stop:
                return stop
        return "completed", None

    def _plan(self, c: Ctx, st: Stage) -> dict[str, Any]:
        """Planned once and stored, together with the items: a resumed run sees the same units even if new posts arrived."""
        saved = self.repo.engine_outputs(c.id, f"plan:{st.name}")
        if saved:
            return saved["plan"]["units"]
        units = st.plan(c)
        self.repo.engine_add_plan(c.id, st.name, units, self.svc._now())
        return units

    def _stop(self, c: Ctx) -> tuple[str, str | None] | None:
        if self.interrupted.is_set():
            return "interrupted", "stopped by the user or the system; resume to continue"
        if self.repo.engine_run(c.id)["cancel_requested"]:
            return "cancelled", "cancelled by the user"
        return None

    def _quota_stop(self, c: Ctx) -> tuple[str, str] | None:
        for w, v in self.repo.engine_quota(c.id)[1].items():
            lim = c.cfg.quota_stop.get(w)
            if lim and (v.get("used") or 0) >= lim and (v.get("resets_at") or 0) > self.svc._now():
                return "waiting_quota", (f"subscription window {w} is {v['used']:.0%} used (own limit {lim:.0%}); "
                                         f"it resets at {time.strftime('%Y-%m-%d %H:%M', time.localtime(v['resets_at']))}")
        return None

    def _too_many_dead(self, c: Ctx, st: Stage) -> tuple[str, str] | None:
        n = self.repo.engine_stage_counts(c.id).get(st.name, {})
        dead, total = n.get("dead", 0), sum(n.values())
        if dead and (dead == total or (dead >= 3 and dead / total > 0.2)):
            err = next(p for p in self.repo.engine_problems(c.id) if p["stage"] == st.name and p["status"] == "dead")
            return "blocked", f"{dead} of {total} items failed in stage {st.name} ({err['error_class']}: {err['example']})"
        return None

    def _code_stage(self, c: Ctx, st: Stage, plan: dict[str, Any]) -> tuple[str, str | None] | None:
        """Archives are asked strictly one request at a time."""
        while items := self.repo.engine_next_items(c.id, st.name, self.svc._now(), 1):
            if stop := self._stop(c):
                return stop
            it = items[0]
            self.repo.engine_mark_running(it["id"], self.svc._now())
            try:
                status, out, err = "done", st.work(c, it["item_key"], plan[it["item_key"]]), (None, None)
            except SourceUnavailable as e:
                status, out, err = "skipped", None, ("source_unavailable", str(e))
                log.warning("run %s: %s %s: archive unavailable", c.id, st.name, it["item_key"])
            with self.repo.engine_tx():
                self.repo.engine_finish_item(it["id"], status, out, self.svc._now(), *err)
        return None

    def _model_stage(self, c: Ctx, st: Stage, plan: dict[str, Any]) -> tuple[str, str | None] | None:
        limits, active, stop = c.cfg.stage_limits(), {}, None
        with ThreadPoolExecutor(c.cfg.parallel) as pool:
            while True:
                stop = stop or self._stop(c) or self._quota_stop(c) or self._too_many_dead(c, st)
                broke = False
                while not stop and len(active) < c.cfg.parallel:
                    nxt = self.repo.engine_next_items(c.id, st.name, self.svc._now(), 1)
                    if not nxt:
                        break
                    it = nxt[0]
                    req = st.request(c, it["item_key"], plan[it["item_key"]])
                    h = self._hash(req)
                    if st.reusable and (old := self.repo.engine_reusable(c.pid, st.name, h)):
                        self.repo.engine_mark_running(it["id"], self.svc._now(), h)
                        self._store(c, st, it, plan, LLMResult("ok", old["raw"]))
                        continue
                    call = self.repo.engine_reserve(c.id, it["id"], st.name, self.provider.worst_case_usd(req), limits, self.provider.name,
                                                    req.model, req.effort, c.cfg.prompt_version, self.svc._now())
                    if call is None:
                        broke = True
                        break
                    self.repo.engine_mark_running(it["id"], self.svc._now(), h)
                    active[pool.submit(self._call, req)] = (it, call)
                if broke and not active:            # nothing left to reconcile, so the money is really gone
                    n = self.repo.engine_skip_pending(c.id, st.name, "budget", "stage limit or run limit reached before this item started", self.svc._now())
                    log.warning("run %s: %s: limit reached, %s items not started", c.id, st.name, n)
                if not active:
                    if stop:
                        return stop
                    at = self.repo.engine_next_wait(c.id, st.name)
                    if at is None:
                        return None
                    self.sleep(min(max(at - self.svc._now(), 0.05), 5.0))
                    continue
                done, _ = wait(active, timeout=1.0, return_when=FIRST_COMPLETED)
                for f in done:
                    it, call = active.pop(f)
                    res = f.result()
                    self.repo.engine_settle(call, res, self.svc._now())
                    stop = self._handle(c, st, it, plan, res) or stop

    def _call(self, req: Any) -> LLMResult:
        try:
            return self.provider.call(req)
        except Exception as e:                      # a bug in a provider must not lose the reservation
            log.exception("provider failed")
            return LLMResult("error", error=f"{type(e).__name__}: {e}", cost_known=False)

    @staticmethod
    def _hash(req: Any) -> str:
        return hashlib.sha256(json.dumps([req.system, req.input, req.schema, req.model, req.effort], sort_keys=True).encode()).hexdigest()

    def _store(self, c: Ctx, st: Stage, it: dict, plan: dict[str, Any], res: LLMResult) -> None:
        out, commit = st.accept(c, it["item_key"], plan[it["item_key"]], res)
        now = self.svc._now()
        with self.repo.engine_tx():
            if self.repo.engine_finish_item(it["id"], "done", {**out, "raw": res.output} if st.reusable else out, now) and commit:
                commit(now)

    def _handle(self, c: Ctx, st: Stage, it: dict, plan: dict[str, Any], res: LLMResult) -> tuple[str, str | None] | None:
        status, err = res.status, res.error or res.status
        if status == "ok":
            try:
                self._store(c, st, it, plan, res)
                return None
            except BadAnswer as e:
                status, err = "invalid_output", str(e)
        log.warning("run %s: %s %s: %s: %s", c.id, st.name, it["item_key"], status, err[:200])
        if status in PAUSE:
            self.repo.engine_retry_item(it["id"], 0, status, err, count_attempt=False)
            return ("waiting_quota", err) if status == "quota" else ("waiting_login", "Claude Code is not signed in: run `claude auth login`, then resume")
        if status == "config":
            self.repo.engine_retry_item(it["id"], 0, status, err, count_attempt=False)
            return "failed", f"configuration error in stage {st.name}: {err}"
        if status in RETRY and it["attempts"] + 1 < c.cfg.max_attempts:
            pause = c.cfg.retry_wait_s[min(it["attempts"], len(c.cfg.retry_wait_s) - 1)]
            self.repo.engine_retry_item(it["id"], self.svc._now() + pause, status, err, count_attempt=True)
            return None
        with self.repo.engine_tx():
            self.repo.engine_finish_item(it["id"], "dead" if status in RETRY else "skipped", None, self.svc._now(), status, err)
        return None
