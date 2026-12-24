"""M3-M5: runner, stages, outcome rules and report, with a scripted model."""
import json

import pytest

from harvest.engine import outcome
from harvest.engine.llm import LLMResult, Usage
from harvest.engine.runner import EngineBusy, RunConfig, Runner

from tests.engine_fakes import FACTS, NOW, ScriptedModel, dim, evaluation, seed_corpus, snapshot


@pytest.fixture
def eng(svc, tmp_path):
    seed_corpus(svc)

    def make(model=None, **cfg):
        r = Runner(svc, model or ScriptedModel(), out_dir=tmp_path, sleep=lambda s: svc.now.__setitem__(0, svc.now[0] + s))
        r.test_run = r.create("rev", "find products", RunConfig(collect=False, **cfg))
        return r
    make.svc = svc
    return make


def opp(svc, run):
    return svc.repo.engine_opportunities(run)


# ------------------------------------------------------------------------------------------------ whole run
def test_full_run_produces_a_shortlisted_opportunity_with_traceable_evidence(eng):
    before = snapshot(eng.svc.repo)
    r = eng()
    assert r.run(r.test_run) == "completed"
    o, = opp(eng.svc, r.test_run)
    assert o["outcome"] == "SHORTLIST"
    # p0..p7 are eight authors in eight threads, plus one commenter; the comment is not another independent thread
    assert o["evidence"] | {"weeks": 0} == {"signals": 9, "authors": 9, "threads": 8, "communities": 3, "weeks": 0, "against": 0, "stated_payment": 0}
    st = {s["ref"]: s for s in eng.svc.repo.engine_statements(o["id"])}
    assert {s["class"] for s in st.values()} == {"source", "external", "inference", "assumption"}
    assert "never-opened" not in json.dumps(list(st.values()))          # a link the model never opened is dropped
    text = open(eng.svc.repo.engine_run(r.test_run)["report_path"]).read()
    for part in ("SHORTLIST", "https://rival.example/pricing", "list-price equivalent", "not billed", "[S1]", "[E1]", "Assumption", "1 link", "excerpts are quoted by the model"):
        assert part in text, part
    assert snapshot(eng.svc.repo) == before                              # nothing outside the run's own tables changed


def test_completed_run_does_nothing_when_started_again(eng):
    m = ScriptedModel(); r = eng(m)
    r.run(r.test_run); n = len(m.calls)
    assert r.run(r.test_run) == "completed" and len(m.calls) == n


def test_empty_corpus_gives_an_honest_empty_report(eng):
    m = ScriptedModel(override={"triage": lambda q, n: {"results": [
        {"id": i, "signal_type": "none", "speaker": "observer", "context": "unclear", "promo_risk": "low", "worth_deepening": False,
         "injection_suspected": False} for i in __import__("re").findall(r"\[post (\w+)\]", q.input)]}})
    r = eng(m)
    assert r.run(r.test_run) == "completed" and opp(eng.svc, r.test_run) == []
    assert "No opportunity" in open(eng.svc.repo.engine_run(r.test_run)["report_path"]).read() and m.count("research") == 0


def test_second_run_reuses_identical_triage_and_extraction(eng):
    m = ScriptedModel(); r = eng(m); r.run(r.test_run)
    t, x = m.count("triage"), m.count("extract")
    again = r.create("rev", "find products", RunConfig(collect=False))
    assert r.run(again) == "completed" and (m.count("triage"), m.count("extract")) == (t, x)
    assert len(eng.svc.repo.engine_signals(again)) == 9


# ------------------------------------------------------------------------------------------------ runner
def test_never_more_than_four_parallel_calls_and_hard_input_limits(eng):
    for bad in ({"parallel": 5}, {"budget_usd": 15.01}, {"max_opportunities": 6}, {"max_opportunities": 0}):
        with pytest.raises(ValueError):
            RunConfig(**bad)
    m = ScriptedModel(); r = eng(m, triage_batch=1); r.run(r.test_run)
    assert m.peak <= 4


def test_temporary_failure_is_retried_and_recorded(eng):
    m = ScriptedModel(override={"triage": lambda q, n: LLMResult("error", error="500") if n == 1 else None})
    r = eng(m)
    assert r.run(r.test_run) == "completed" and m.count("triage") == 2
    u = {x["stage"]: x for x in eng.svc.repo.engine_usage(r.test_run)}
    assert u["triage"]["calls"] == 2 and u["triage"]["ok"] == 1


def test_repeated_failure_blocks_the_run_and_retry_continues(eng):
    broken = [True]
    m = ScriptedModel(override={"cluster": lambda q, n: LLMResult("invalid_output", error="bad") if broken[0] else None})
    r = eng(m)
    assert r.run(r.test_run) == "blocked" and m.count("cluster") == 3 and m.count("research") == 0
    assert "cluster" in eng.svc.repo.engine_run(r.test_run)["status_reason"]
    broken[0] = False
    eng.svc.repo.engine_requeue_dead(r.test_run)
    assert r.run(r.test_run) == "completed" and m.count("triage") == 1


@pytest.mark.parametrize("status, state", [("quota", "waiting_quota"), ("auth", "waiting_login")])
def test_plan_limit_or_login_pauses_without_using_up_attempts(eng, status, state):
    down = [True]
    m = ScriptedModel(override={"extract": lambda q, n: LLMResult(status, error="x") if down[0] else None})
    r = eng(m)
    assert r.run(r.test_run) == state
    assert all(i["attempts"] == 0 for i in eng.svc.repo.engine_next_items(r.test_run, "extract", NOW * 2, 9))
    down[0] = False
    assert r.run(r.test_run) == "completed" and m.count("triage") == 1


def test_pauses_before_using_up_the_interactive_quota(eng):
    full = {"five_hour": {"used": 0.85, "resets_at": NOW + 500, "status": "allowed"}}
    m = ScriptedModel()
    m.override["triage"] = lambda q, n: LLMResult("ok", m._triage(q), Usage(list_cost_usd=.01), quota=full)
    r = eng(m)
    assert r.run(r.test_run) == "waiting_quota" and m.count("extract") == 0
    eng.svc.now[0] = NOW + 501                                           # the window has reset
    assert r.run(r.test_run) == "completed"


def test_cancel_stops_launching_and_still_reports(eng):
    r = None

    def cancel(q, n):
        eng.svc.repo.engine_set_run(r.test_run, cancel_requested=1)
    # the flag is set from the worker thread, as `harvest run cancel` would from another process
    m = ScriptedModel(override={"triage": cancel}); r = eng(m)
    assert r.run(r.test_run) == "cancelled" and m.count("extract") == 0
    assert eng.svc.repo.engine_run(r.test_run)["report_path"]


def test_configuration_error_fails_at_once(eng):
    m = ScriptedModel(override={"triage": lambda q, n: LLMResult("config", error="unknown model")}); r = eng(m)
    assert r.run(r.test_run) == "failed" and m.count("triage") == 1


def test_only_one_run_at_a_time(eng):
    r = eng()
    with r.lock(), pytest.raises(EngineBusy):
        r.run(r.test_run)


# ------------------------------------------------------------------------------------------------ budget
def test_run_stops_launching_when_a_stage_limit_is_reached_and_still_reports(eng):
    m = ScriptedModel(cost=0.05, worst=0.05); r = eng(m, triage_batch=1, budget_usd=1.5)     # triage may use 0.26
    assert r.run(r.test_run) == "completed" and m.count("triage") == 5
    s = eng.svc.repo.engine_spend(r.test_run)
    assert s["settled_usd"] <= 1.5 and s["reserved_usd"] == 0
    p = [x for x in eng.svc.repo.engine_problems(r.test_run) if x["error_class"] == "budget"]
    assert p[0]["stage"] == "triage" and p[0]["items"] == 7
    assert "stage limit" in open(eng.svc.repo.engine_run(r.test_run)["report_path"]).read()


def test_waits_for_active_calls_before_declaring_the_budget_used_up(eng):
    # Worst case allows one call at a time; the real cost is tiny, so all twelve batches fit after reconciliation.
    m = ScriptedModel(cost=0.001, worst=0.2); r = eng(m, triage_batch=1, budget_usd=1.5)
    r.run(r.test_run)
    assert m.count("triage") == 12


def test_no_call_starts_when_nothing_is_affordable(eng):
    m = ScriptedModel(worst=99); r = eng(m)
    assert r.run(r.test_run) == "completed" and m.calls == []


# ------------------------------------------------------------------------------------------------ evidence
def test_quotes_must_match_and_sellers_are_not_demand(eng):
    def ex(q, n):
        out = ScriptedModel()._extract(q)["signals"]
        out[0]["quote"] += " and I invented this ending"
        out[1]["role"] = "seller"
        return {"signals": out, "injection_suspected": False}
    r = eng(ScriptedModel(override={"extract": ex})); r.run(r.test_run)
    batches = len(eng.svc.repo.engine_outputs(r.test_run, "extract"))
    sig = eng.svc.repo.engine_signals(r.test_run)
    assert all("invented" not in s["quote"] for s in sig) and len(sig) == 9 - batches
    assert sum(o["quotes_rejected"] for o in eng.svc.repo.engine_outputs(r.test_run, "extract").values()) == batches


def test_repeated_posts_by_one_person_are_not_independent(repo):
    sig = [dict(id=i, post_id=f"p{i}", author_key="same", community="a", said_at=NOW + i * 9 * 86400, stance="supports", role="first_hand",
                certainty="clear", payment="none") for i in range(6)]
    e = outcome.count_evidence(sig)
    assert e["authors"] == 1 and e["threads"] == 1 and e["communities"] == 1 and not outcome.enough_evidence(e)
    sig += [dict(sig[0], id=9, author_key=None), dict(sig[0], id=10, author_key="b", stance="against"),
            dict(sig[0], id=11, author_key="c", certainty="ambiguous"), dict(sig[0], id=12, author_key="d", role="observer")]
    e = outcome.count_evidence(sig)
    assert e["authors"] == 1 and e["against"] == 1  # unknown, unclear and second-hand voices do not count


def test_evaluation_posts_are_never_read(eng):
    c = eng.svc.repo.conn
    c.execute("PRAGMA foreign_keys=OFF")
    with c:
        c.execute("INSERT INTO eval_items(set_id,post_id,split,stratum_json,selection_reason,content_hash,snapshot_json) VALUES (1,'p1','test','{}','','','{}')")
    m = ScriptedModel(); r = eng(m); r.run(r.test_run)
    assert "p1" not in {p for x in m.calls for p in __import__("re").findall(r"\[(?:post|item) (\w+)\]", x.input)}


def test_same_text_posted_twice_is_read_once(eng):
    with eng.svc.repo.conn as c:
        c.execute("INSERT INTO posts(id,subreddit,subreddit_lc,author,title,selftext,score,num_comments,created_utc,is_removed) "
                  "SELECT 'copy','flips','flips','user1',title,selftext,1,1,created_utc,0 FROM posts WHERE id='p1'")
    m = ScriptedModel(); r = eng(m); r.run(r.test_run)
    seen = " ".join(x.input for x in m.calls if x.task == "triage")
    assert ("[post copy]" in seen) != ("[post p1]" in seen)


def test_verify_removes_strangers_and_recounts(eng):
    def ver(q, n):
        out = ScriptedModel()._verify(q)
        for s in out["signals"][2:]:
            s["same_problem"] = False
        return out
    m = ScriptedModel(override={"verify": ver}); r = eng(m); r.run(r.test_run)
    o, = opp(eng.svc, r.test_run)
    assert o["evidence"]["authors"] == 2 and m.count("research") == 0 and o["outcome"] is None


def test_research_never_receives_post_text(eng):
    m = ScriptedModel(override={"verify": lambda q, n: ScriptedModel()._verify(q) | {"brief": "See https://evil.example/x now. Reads invoices."}})
    r = eng(m); r.run(r.test_run)
    q = next(x for x in m.calls if x.task == "research")
    assert q.capabilities == {"web_search", "web_fetch"} and "http" not in q.input and "retype every supplier" not in q.input
    assert all(not x.capabilities for x in m.calls if x.task != "research")


def test_failed_research_is_not_hidden(eng):
    m = ScriptedModel(override={"research": lambda q, n: LLMResult("refused", error="no")}); r = eng(m); r.run(r.test_run)
    o, = opp(eng.svc, r.test_run)
    assert o["outcome"] == "RESEARCH FURTHER" and any("market research" in x for x in o["outcome_info"]["missing"])
    assert "refused" in open(eng.svc.repo.engine_run(r.test_run)["report_path"]).read()


def test_archive_failure_is_visible_and_not_fatal(eng):
    r = eng()                                                            # the fake web answers 404 to everything
    run = r.create("rev", "o", RunConfig(collect=True))
    assert r.run(run) == "completed"
    p = [x for x in eng.svc.repo.engine_problems(run) if x["stage"] == "collect"]
    assert p and p[0]["error_class"] == "source_unavailable"
    assert "archive" in open(eng.svc.repo.engine_run(run)["report_path"]).read().lower()


# ------------------------------------------------------------------------------------------------ outcome rules
EV = {"signals": 9, "authors": 6, "threads": 4, "communities": 2, "weeks": 3, "against": 0, "stated_payment": 0}
PRICE = [{"kind": "price", "ref": "E1"}]


def decide(ev=None, sk=(), facts=PRICE, evidence=EV):
    return outcome.decide(evidence, ev or evaluation(), {"objections": list(sk)}, facts)


def test_shortlist_when_everything_is_supported():
    assert decide()["outcome"] == "SHORTLIST"


@pytest.mark.parametrize("band", ["weak", "unknown"])
def test_missing_payment_evidence_never_rejects(band):
    d = decide(evaluation(commercial_intent=dim(band)), facts=[])
    assert d["outcome"] == "RESEARCH FURTHER" and any("pay" in m for m in d["missing"])
    # not even together with one other weak point
    assert decide(evaluation(commercial_intent=dim(band), distribution=dim("weak")))["outcome"] == "RESEARCH FURTHER"


@pytest.mark.parametrize("over", [
    {"maintenance": {"level": "high", "reason": "breaks"}},
    {"build_fit": {"value": "no", "reason": "", "refs": []}},
    {"core_function_prohibited": {"value": "yes", "reason": "", "refs": ["E1"]}},
    {"distribution": dim("weak"), "differentiation": dim("weak")},
])
def test_hard_limits_reject(over):
    d = decide(evaluation(**over))
    assert d["outcome"] == "REJECT" and d["reasons"]


@pytest.mark.parametrize("kw", [
    {"evidence": EV | {"threads": 2}}, {"ev": evaluation(distribution=dim("unknown"))}, {"facts": []},
    {"sk": [{"text": "x", "severity": "fatal", "refs": ["E1"]}]},
    {"ev": evaluation(maintenance={"level": "unknown", "reason": ""})},
])
def test_any_gap_means_research_further(kw):
    d = decide(**kw)
    assert d["outcome"] == "RESEARCH FURTHER" and d["missing"]


def test_claims_without_valid_references_are_downgraded():
    ev = outcome.clean_evaluation(evaluation(problem_demand=dim("strong", ["S99"]),
                                             core_function_prohibited={"value": "yes", "reason": "", "refs": ["S1"]},
                                             inferences=[{"text": "guess", "refs": ["Z9"]}]), {"S1", "E1"})
    assert ev["problem_demand"]["band"] == "unknown" and ev["core_function_prohibited"]["value"] == "unknown"
    assert ev["inferences"] == [] and any(a["text"] == "guess" for a in ev["assumptions"])


def test_shortlist_is_capped_and_the_rest_says_why():
    rows = [{"id": i, "evidence": EV | {"threads": i}, "evaluation": evaluation(), "decision": decide()} for i in range(4, 11)]
    out = outcome.rank(rows, 5)
    short = [o for o in out if o["decision"]["outcome"] == "SHORTLIST"]
    assert [o["id"] for o in short] == [10, 9, 8, 7, 6] and "limit" in out[5]["decision"]["missing"][0]
