"""M6: a real process is killed with SIGKILL during each model stage, then the run is resumed."""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from harvest.config import Settings
from harvest.engine.runner import RunConfig, Runner
from harvest.service import HarvestService
from harvest.store.repo import Repo

from tests.engine_fakes import NOW, ScriptedModel, seed_corpus, snapshot

ROOT = Path(__file__).resolve().parents[1]
CHILD = """
import sys, time
from pathlib import Path
from harvest.config import Settings
from harvest.engine.runner import Runner
from harvest.service import HarvestService
from tests.engine_fakes import NOW, ScriptedModel
db, run, stage = Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
def hang(req, n):
    print("IN", flush=True)
    time.sleep(60)
svc = HarvestService(Settings(db_path=db), clock=lambda: NOW)
Runner(svc, ScriptedModel(override={stage: hang})).run(run)
"""


@pytest.fixture
def disk(tmp_path):
    db = tmp_path / "h.db"
    svc = HarvestService(Settings(db_path=db), clock=lambda: NOW)
    seed_corpus(svc)
    return db, svc


@pytest.mark.parametrize("stage", ["triage", "extract", "cluster", "verify", "research", "evaluate", "skeptic"])
def test_sigkill_then_resume(disk, stage):
    db, svc = disk
    before = snapshot(svc.repo)
    run = Runner(svc, ScriptedModel()).create("rev", "find products", RunConfig(collect=False, triage_batch=4))
    p = subprocess.Popen([sys.executable, "-c", CHILD, str(db), str(run), stage], stdout=subprocess.PIPE, cwd=ROOT, text=True,
                         env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert p.stdout.readline().strip() == "IN"
    time.sleep(0.2)
    p.send_signal(signal.SIGKILL); p.wait()
    active = svc.repo.engine_stage_counts(run)[stage].get("running", 0)
    assert 1 <= active <= 4 and svc.repo.engine_run(run)["status"] == "running"
    done_before = {s: n.get("done", 0) for s, n in svc.repo.engine_stage_counts(run).items()}

    m = ScriptedModel()
    assert Runner(svc, m).run(run) == "completed"
    c = svc.repo.conn
    # only the interrupted stage and later ones were asked again
    order = ["triage", "extract", "cluster", "verify", "research", "evaluate", "skeptic"]
    assert all(m.count(s) == 0 for s in order[:order.index(stage)])
    assert m.count(stage) == svc.repo.engine_stage_counts(run)[stage]["done"] - done_before.get(stage, 0)
    lost = c.execute("SELECT COUNT(*), SUM(cost_usd = reserved_usd) FROM llm_calls WHERE run_id=? AND outcome='lost'", (run,)).fetchone()
    assert tuple(lost) == (active, active)                              # charged in full, because the real cost is unknown
    assert len(svc.repo.engine_signals(run)) == 9 and len(svc.repo.engine_opportunities(run)) == 1
    refs = [s["ref"] for s in svc.repo.engine_statements(svc.repo.engine_opportunities(run)[0]["id"])]
    assert len(refs) == len(set(refs)) == 9 + 2 + 1 + 1
    assert snapshot(svc.repo) == before


def test_sigterm_finishes_active_calls(disk):
    db, svc = disk
    run = Runner(svc, ScriptedModel()).create("rev", "o", RunConfig(collect=False, triage_batch=4))
    code = CHILD.replace("time.sleep(60)", "time.sleep(1.5)")
    p = subprocess.Popen([sys.executable, "-c", code, str(db), str(run), "triage"], stdout=subprocess.PIPE, cwd=ROOT, text=True,
                         env={**os.environ, "PYTHONPATH": str(ROOT)})
    p.stdout.readline(); time.sleep(0.2)
    p.terminate(); p.wait(timeout=20)
    r = svc.repo.engine_run(run)
    assert r["status"] == "interrupted" and svc.repo.engine_spend(run)["unknown_cost_usd"] == 0
    assert svc.repo.engine_stage_counts(run)["triage"] == {"done": 3}
    assert Runner(svc, ScriptedModel()).run(run) == "completed"


def test_plan_is_stored_completely_or_not_at_all(disk):
    _, svc = disk
    run = Runner(svc, ScriptedModel()).create("rev", "o", RunConfig(collect=False))
    svc.repo.engine_add_plan(run, "triage", {"a": [1], "b": [2]}, NOW)
    assert svc.repo.engine_outputs(run, "plan:triage")["plan"]["units"] == {"a": [1], "b": [2]}
    with pytest.raises(Exception):
        svc.repo.engine_add_plan(run, "extract", {"a": {1, 2}}, NOW)     # cannot be stored
    assert "extract" not in svc.repo.engine_stage_counts(run)


def test_all_processes_share_the_archive_pace(tmp_path):
    a, b = (HarvestService(Settings(db_path=tmp_path / "h.db", arctic_min_interval_s=5.0)) for _ in range(2))
    assert a.sources["arctic"].pacer.acquire(max_wait_s=0) and not b.sources["arctic"].pacer.acquire(max_wait_s=1)
    b.sources["arctic"].pacer.penalize(100)
    assert 90 < a.sources["arctic"].pacer.wait_time() <= 100


# ------------------------------------------------------------------------------------------------ command line
@pytest.fixture
def cli(disk, monkeypatch):
    from harvest import cli as mod
    db, svc = disk
    model = ScriptedModel()
    monkeypatch.setenv("HARVEST_DB", str(db))
    monkeypatch.setattr(mod, "_svc", lambda: svc)
    monkeypatch.setattr(mod, "_provider", lambda: model)
    return lambda *a: CliRunner().invoke(mod.app, ["run", *a]), model, svc


def test_one_command_from_objective_to_report(cli):
    call, model, svc = cli
    r = call("start", "--project", "rev", "--objective", "find products", "--no-collect")
    assert r.exit_code == 0, r.output
    assert "completed" in r.output and "run-0001.md" in r.output and "list-price equivalent" in r.output
    s = json.loads(call("status", "1", "--json").output)
    assert s["status"] == "completed" and s["stages"]["triage"]["done"] == 1 and s["process_active"] is False


def test_preview_spends_nothing_and_stores_nothing(cli):
    call, model, svc = cli
    r = call("start", "--project", "rev", "--objective", "x", "--no-collect", "--dry-run")
    assert r.exit_code == 0 and "12 stored posts" in r.output and model.calls == [] and svc.repo.engine_runs() == []


def test_commands_report_mistakes_clearly(cli):
    call, *_ = cli
    assert call("start", "--project", "nope", "--objective", "x").exit_code == 2
    assert call("start", "--project", "rev", "--objective", "x", "--budget", "20").exit_code == 2
    assert call("resume", "99").exit_code == 2 and call("cancel", "99").exit_code == 2


def test_cancel_marks_an_idle_run_at_once(cli):
    call, model, svc = cli
    run = Runner(svc, model).create("rev", "o", RunConfig(collect=False))
    assert call("cancel", str(run)).exit_code == 0 and svc.repo.engine_run(run)["status"] == "cancelled"


def test_too_small_budget_is_refused_before_anything_is_spent(cli):
    call, model, svc = cli
    r = call("start", "--project", "rev", "--objective", "x", "--no-collect", "--budget", "0.5")   # skeptic needs 0.05 of 0.03
    assert r.exit_code == 2 and "too small" in r.output and model.calls == [] and svc.repo.engine_runs() == []
