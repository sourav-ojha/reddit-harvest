"""M1/M2: run storage, budget ledger and model layer."""
import json
import subprocess
import threading
from pathlib import Path

import pytest

from harvest.engine.llm import ClaudeCodeProvider, LLMRequest, LLMResult, PAUSE, RETRY, Usage
from harvest.store.repo import Repo

FIX = Path(__file__).parent / "fixtures" / "llm" / "ok.jsonl"
CAPS = {"triage": 1.0, "extract": 2.0}


@pytest.fixture
def run(repo):
    pid = repo.create_project("rev")["id"]
    return repo.engine_create_run(pid, "find products", {"x": 1}, budget_usd=2.0, now=100)


def test_items_are_unique_and_completed_once(repo, run):
    assert repo.engine_add_items(run, "triage", [("a", "h1"), ("b", "h2")], now=1) == 2
    assert repo.engine_add_items(run, "triage", [("a", "h1"), ("c", "h3")], now=1) == 1
    it = repo.engine_next_items(run, "triage", now=1, limit=10)
    assert [i["item_key"] for i in it] == ["a", "b", "c"]
    repo.engine_mark_running(it[0]["id"], now=2)
    with repo.engine_tx():
        assert repo.engine_finish_item(it[0]["id"], "done", {"v": 1}, now=3)
    with repo.engine_tx():
        assert not repo.engine_finish_item(it[0]["id"], "done", {"v": 2}, now=4)  # a late duplicate changes nothing
    assert repo.engine_outputs(run, "triage") == {"a": {"v": 1}}


def test_failed_transaction_leaves_nothing_behind(repo, run):
    repo.engine_add_items(run, "triage", [("a", "h")], now=1)
    it = repo.engine_next_items(run, "triage", 1, 1)[0]
    repo.engine_mark_running(it["id"], 1)
    with pytest.raises(RuntimeError):
        with repo.engine_tx():
            repo.engine_finish_item(it["id"], "done", {}, now=2)
            raise RuntimeError("crash between the two writes")
    assert repo.engine_stage_counts(run)["triage"] == {"running": 1}


def test_retry_waits_and_recover_resets_running(repo, run):
    repo.engine_add_items(run, "triage", [("a", "h"), ("b", "h")], now=1)
    a, b = repo.engine_next_items(run, "triage", 1, 5)
    repo.engine_mark_running(a["id"], 1); repo.engine_mark_running(b["id"], 1)
    repo.engine_retry_item(a["id"], not_before=50, error_class="timeout", error_text="t", count_attempt=True)
    assert repo.engine_next_items(run, "triage", 49, 5) == []
    assert repo.engine_next_items(run, "triage", 50, 5)[0]["attempts"] == 1
    assert repo.engine_recover(run, now=60)["items"] == 1  # b was running when the process died
    assert len(repo.engine_next_items(run, "triage", 60, 5)) == 2


def test_reservation_respects_stage_and_run_limits(repo, run):
    c1 = repo.engine_reserve(run, None, "triage", 0.6, CAPS, "p", "m", "low", "v1", now=1)
    assert c1 and repo.engine_reserve(run, None, "triage", 0.6, CAPS, "p", "m", "low", "v1", now=1) is None  # stage limit 1.0
    assert repo.engine_reserve(run, None, "extract", 1.5, CAPS, "p", "m", "low", "v1", now=1) is None        # run limit 2.0
    repo.engine_settle(c1, LLMResult("ok", {}, Usage(output=5, list_cost_usd=0.1)), now=2)
    assert repo.engine_reserve(run, None, "extract", 1.5, CAPS, "p", "m", "low", "v1", now=3)                # freed by reconciliation
    s = repo.engine_spend(run)
    assert s["settled_usd"] == pytest.approx(0.1) and s["reserved_usd"] == pytest.approx(1.5)


def test_unknown_cost_keeps_the_full_reservation(repo, run):
    c = repo.engine_reserve(run, None, "triage", 0.6, CAPS, "p", "m", "low", "v1", now=1)
    repo.engine_settle(c, LLMResult("timeout", cost_known=False), now=2)
    assert repo.engine_spend(run)["settled_usd"] == pytest.approx(0.6)
    c = repo.engine_reserve(run, None, "extract", 0.5, CAPS, "p", "m", "low", "v1", now=3)
    assert repo.engine_recover(run, now=4)["calls"] == 1  # process died during the call
    assert repo.engine_spend(run) == {"settled_usd": pytest.approx(1.1), "reserved_usd": 0, "unknown_cost_usd": pytest.approx(1.1), "calls": 2}


def test_parallel_reservations_never_exceed_the_limit(tmp_path):
    path = tmp_path / "t.db"
    r = Repo(path); pid = r.create_project("p")["id"]
    run = r.engine_create_run(pid, "o", {}, budget_usd=1.0, now=1)
    got = []

    def go():
        mine = Repo(path)
        for _ in range(10):
            if mine.engine_reserve(run, None, "triage", 0.15, {"triage": 1.0}, "p", "m", "low", "v", now=1):
                got.append(1)

    ts = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert len(got) == 6  # 6 x 0.15 = 0.90; a seventh would pass 1.0


def test_source_pacing_is_shared_between_processes(tmp_path):
    a, b = Repo(tmp_path / "t.db"), Repo(tmp_path / "t.db")
    assert a.reserve_source_slot("arctic", 2.0, now=100.0, max_wait=30) == 0
    assert b.reserve_source_slot("arctic", 2.0, now=100.0, max_wait=30) == pytest.approx(2.0)
    b.push_source_slot("arctic", until=160.0)
    assert a.reserve_source_slot("arctic", 2.0, now=101.0, max_wait=30) is None  # would wait too long: refused
    assert a.source_slot_wait("arctic", now=101.0) == pytest.approx(59.0)


# ---------------------------------------------------------------- model layer
REQ = LLMRequest("t", "sys", "in", {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]},
                 "claude-opus-5-6", "low", max_output_tokens=1000)


def parse(events, code=0, req=REQ):
    text = events if isinstance(events, str) else "\n".join(json.dumps(e) for e in events)
    return ClaudeCodeProvider(binary="/x", home="/tmp")._parse(subprocess.CompletedProcess([], code, text, "boom"), 1.0, req)


def recorded(**changes):
    ev = [json.loads(x) for x in FIX.read_text().splitlines()]
    for e in ev:
        if e["type"] == "result":
            e.update(changes)
    return ev


def test_parses_a_recorded_success():
    r = parse(recorded())
    assert r.status == "ok" and r.output == {"answer": "Paris"} and r.usage.output == 54 and r.usage.list_cost_usd > 0
    assert set(r.quota) == {"five_hour", "seven_day"} and r.cost_known


@pytest.mark.parametrize("changes, status", [
    ({"structured_output": None}, "invalid_output"),
    ({"structured_output": {"wrong": 1}}, "invalid_output"),
    ({"structured_output": None, "is_error": True, "result": "Not logged in · Please run /login"}, "auth"),
    ({"structured_output": None, "is_error": True, "result": "Login expired · Please run /login"}, "auth"),
    ({"structured_output": None, "is_error": True, "result": "You've hit your session limit · resets 3pm"}, "quota"),
    ({"structured_output": None, "is_error": True, "result": "response exceeded the 400 output token maximum"}, "output_limit"),
    ({"structured_output": None, "is_error": True, "subtype": "error_max_budget_usd"}, "call_budget"),
    ({"structured_output": None, "stop_reason": "refusal"}, "refused"),
    ({"structured_output": None, "is_error": True, "result": "API Error: 500"}, "error"),
])
def test_failures_are_classified(changes, status):
    assert parse(recorded(**changes)).status == status


def test_unreadable_output_is_an_error_with_unknown_cost():
    r = parse("garbage", code=1)
    assert r.status == "error" and "boom" in r.error and not r.cost_known


def test_config_errors_before_any_request_cost_nothing():
    r = ClaudeCodeProvider(binary="/x", home="/tmp")._parse(
        subprocess.CompletedProcess([], 1, "", "Error: --json-schema is not a valid JSON Schema"), 0.5, REQ)
    assert r.status == "config" and r.cost_known and r.usage.list_cost_usd == 0


def test_seen_urls_are_collected_from_tool_traffic():
    ev = recorded()
    ev.insert(1, {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "WebFetch", "input": {"url": "https://a.example/pricing/"}}]}})
    ev.insert(2, {"type": "user", "message": {"content": [
        {"type": "tool_result", "content": 'Links: [{"title":"B","url":"https://b.example/x?y=1"}]'}]}})
    assert {"https://a.example/pricing", "https://b.example/x?y=1"} <= set(parse(ev).trace["urls"])


def test_worst_case_covers_what_was_measured():
    """Phase 1 probe: an over-long answer was silently retried and cost $0.0715 with a 400 token limit."""
    p = ClaudeCodeProvider(binary="/x", home="/tmp")
    r = LLMRequest("t", "s" * 60, "i" * 60, {}, "claude-opus-5-6", "low", max_output_tokens=400)
    budget, worst = p.limits(r)
    one_turn = 0.0715 / 4
    assert budget + one_turn <= worst and worst >= 2 * one_turn


def test_command_isolates_the_worker_and_bounds_it(monkeypatch):
    seen = {}

    def fake(cmd, **kw):
        seen.update(cmd=cmd, **kw)
        return subprocess.CompletedProcess(cmd, 0, FIX.read_text(), "")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://leak")
    p = ClaudeCodeProvider(binary="/x", home="/tmp", runner=fake)
    assert p.call(REQ).status == "ok"
    c = seen["cmd"]
    assert "--restricted" in c and c[c.index("--tools") + 1] == "" and "--strict-mcp-config" in c and "--allowedTools" not in c
    assert "ANTHROPIC_BASE_URL" not in seen["env"] and seen["env"]["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "1000"
    assert "in" == seen["input"] and "in" not in c  # untrusted text goes through stdin, never the command line


def test_retry_and_pause_groups_do_not_overlap():
    assert not set(RETRY) & set(PAUSE)
