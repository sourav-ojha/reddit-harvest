import json

import httpx
import pytest

from harvest import classify
from tests.conftest import json_resp, load


def is_(path):
    return lambda r: r.url.path.endswith(path)


def live_posts():
    """Fixture posts with real (non-removed) bodies; the recorded ones were all '[removed]'."""
    d = load("arctic_posts_search.json")
    for i, p in enumerate(d["data"]):
        p["selftext"] = f"Is there a tool for thing {i}? I spend hours on it every week. body {i}"
        p["removed_by_category"] = None
    return d


def seed_posts(svc, web):
    web.on(is_("/posts/search"), json_resp(live_posts()))
    svc.search_posts(subreddit="SideProject", after="2026-12-10", before="2026-12-18")
    return [p["id"] for p in live_posts()["data"]]


GOOD = {
    "is_pain_point": True, "pain_summary": "Invoices copied by hand", "persona": "freelancer", "domain": "finance",
    "intensity": 4, "frequency": "recurring", "wtp_signal": "explicit", "wtp_quote": "I'd pay $10/mo",
    "solution_type": "client_side_web", "maintenance_profile": "A", "build_effort": "days", "confidence": 0.8,
}


# ---------------------------------------------------------------- validation (pure) -----------
def test_validate_accepts_good_and_negative_minimal():
    s = classify.PAIN_POINT_SCHEMA
    assert classify.validate_labels(s, GOOD) == []
    assert classify.validate_labels(s, {"is_pain_point": False}) == []


@pytest.mark.parametrize("bad,needle", [
    ({**GOOD, "intensity": 9}, "outside"),
    ({**GOOD, "maintenance_profile": "Z"}, "not one of"),
    ({**GOOD, "intensity": True}, "expected integer"),
    ({**GOOD, "confidence": "high"}, "expected number"),
    ({**GOOD, "surprise": 1}, "unknown fields"),
    ({k: v for k, v in GOOD.items() if k != "persona"}, "missing required"),
    ({**GOOD, "existing_tools": "excel"}, "list of strings"),
    ({**GOOD, "pain_summary": "x" * 400}, "longer than"),
])
def test_validate_rejects(bad, needle):
    assert any(needle in e for e in classify.validate_labels(classify.PAIN_POINT_SCHEMA, bad))


def test_default_score_prefers_zero_maintenance_and_wtp():
    a = classify.default_pain_score(GOOD)
    d = classify.default_pain_score({**GOOD, "maintenance_profile": "D", "wtp_signal": "none"})
    assert a > d > 0 and classify.default_pain_score({"is_pain_point": False}) == 0


# ---------------------------------------------------------------- classification flow ----------
def test_default_taxonomy_seeded_and_batch_has_rubric(svc, web):
    seed_posts(svc, web)
    r = svc.get_unclassified(prefilter="none", limit=2)
    assert r["taxonomy"] == {"name": "pain_point", "version": 1} and len(r["items"]) == 2
    assert "rubric" in r and "maintenance_profile" in r["label_schema"]["fields"]
    assert r["unclassified_total"] == 3


def test_save_validates_stores_and_hides_from_unclassified(svc, web):
    ids = seed_posts(svc, web)
    out = svc.save_classifications("pain_point", [
        {"item_id": ids[0], "labels": GOOD, "rationale": "quote: 'copy by hand'"},
        {"item_id": ids[1], "labels": {**GOOD, "intensity": 99}},
        {"item_id": "doesnotexist", "labels": {"is_pain_point": False}},
        {"item_id": ids[2], "labels": {"is_pain_point": False}},
    ])
    assert out["saved"] == 2 and len(out["rejected"]) == 2
    assert out["stats"]["classified"] == 2 and out["stats"]["positives"] == 1
    left = svc.get_unclassified(prefilter="none")
    assert [i["id"] for i in left["items"]] == [ids[1]]  # the rejected one is still unclassified
    got = svc.get_classified()
    assert got["count"] == 1 and got["items"][0]["labels"]["maintenance_profile"] == "A" and got["items"][0]["score"] > 0


def test_label_filters_and_unknown_field_rejected(svc, web):
    ids = seed_posts(svc, web)
    svc.save_classifications("pain_point", [
        {"item_id": ids[0], "labels": GOOD},
        {"item_id": ids[1], "labels": {**GOOD, "maintenance_profile": "D"}},
    ])
    ab = svc.get_classified(labels={"maintenance_profile": ["A", "B"]})
    assert [i["item_id"] for i in ab["items"]] == [ids[0]]
    assert "error" in svc.get_classified(labels={"x') OR 1=1 --": ["a"]})


def test_human_reviewed_labels_are_never_overwritten(svc, web):
    ids = seed_posts(svc, web)
    svc.save_classifications("pain_point", [{"item_id": ids[0], "labels": GOOD}])
    assert svc.review_classification("pain_point", ids[0], "confirmed", note="yes")["updated"]
    again = svc.save_classifications("pain_point", [{"item_id": ids[0], "labels": {"is_pain_point": False}}])
    assert again["saved"] == 0 and again["skipped"][0]["reason"] == "skipped_human_reviewed"
    assert svc.get_classified()["items"][0]["review_status"] == "confirmed"
    over = svc.review_classification("pain_point", ids[0], "confirmed", labels={**GOOD, "intensity": 2})
    assert over["updated"] and svc.get_classified()["items"][0]["labels"]["intensity"] == 2


def test_prefilter_signals_skips_noise_and_none_includes_all(svc, web):
    seed_posts(svc, web)
    s = svc.get_unclassified(prefilter="signals")
    n = svc.get_unclassified(prefilter="none")
    assert len(s["items"]) <= len(n["items"]) == 3
    assert classify.signal_hits("Is there a tool to track invoices? I spend hours on it")


def test_new_taxonomy_version_requeues_items(svc, web):
    ids = seed_posts(svc, web)
    svc.save_classifications("pain_point", [{"item_id": i, "labels": {"is_pain_point": False}} for i in ids])
    assert svc.get_unclassified(prefilter="none")["items"] == []
    tax = svc.repo.get_taxonomy("pain_point")
    r = svc.define_taxonomy("pain_point", tax["rubric_md"] + "\nextra rule", tax["schema"])
    assert r["version"] == 2 and r["created"]
    assert len(svc.get_unclassified(prefilter="none")["items"]) == 3
    assert svc.define_taxonomy("pain_point", tax["rubric_md"] + "\nextra rule", tax["schema"])["created"] is False


def test_bad_taxonomy_definition_rejected(svc):
    r = svc.define_taxonomy("x", "r", {"fields": {"Bad Name": {"type": "weird"}}})
    assert r["error"] == "invalid schema" and r["problems"]


# ---------------------------------------------------------------- requests queue ---------------
def test_request_queue_roundtrip(svc):
    rid = svc.request_create("classify", {"subreddit": "SideProject"}, by="dashboard")["request_id"]
    pend = svc.get_pending_requests()
    assert pend["count"] == 1 and pend["requests"][0]["payload"] == {"subreddit": "SideProject"}
    assert svc.complete_request(rid, "done", {"classified": 5})["updated"]
    assert svc.get_pending_requests()["count"] == 0
    assert svc.complete_request(rid, "done")["updated"] is False  # already finished
    assert "error" in svc.complete_request(rid, "bogus")


# ---------------------------------------------------------------- watches + sync ---------------
def test_watch_needs_scope_and_lists(svc):
    assert "error" in svc.watch_add("w")
    w = svc.watch_add("sp", subreddit="r/SideProject", backfill_days=10, every_hours=12)
    assert w["subreddit"] == "SideProject" and w["every_hours"] == 12 and w["enabled"]
    assert svc.watch_update("sp", enabled=False)["enabled"] is False
    assert svc.watch_list()["watches"][0]["name"] == "sp"
    assert svc.watch_remove("sp")["removed"]


def test_sync_fetches_then_is_idempotent_and_schedules_next(svc, web):
    web.on(is_("/posts/search"), json_resp(live_posts()))
    svc.watch_add("sp", subreddit="SideProject", backfill_days=10, every_hours=24)
    r = svc.sync_run(watch="sp")
    assert r["status"] == "ok" and r["results"][0]["status"] == "ok" and r["results"][0]["posts_fetched"] == 3
    st = svc.sync_status()
    assert st["watches"][0]["last_status"] == "ok" and st["watches"][0]["due"] is False
    assert svc.sync_run(only_due=True)["ran"] == 0               # not due yet
    svc.now[0] += 25 * 3600                                       # a day later: due again
    assert svc.sync_run(only_due=True)["ran"] == 1


def test_sync_failure_is_recorded_and_retried_soon(svc, web):
    web.on(is_("/posts/search"), httpx.Response(500, text="boom"))
    svc.watch_add("sp", subreddit="SideProject")
    r = svc.sync_run(watch="sp")["results"][0]
    assert r["status"] == "partial" and r["error"]
    w = svc.repo.get_watch("sp")
    assert w["last_status"] == "partial" and w["next_run_at"] - int(svc.now[0]) <= 600


def test_disabled_watch_not_synced(svc, web):
    web.on(is_("/posts/search"), json_resp(load("arctic_posts_search.json")))
    svc.watch_add("sp", subreddit="SideProject", enabled=False)
    assert svc.sync_run(only_due=True)["ran"] == 0


def test_sync_lock_blocks_concurrent_runs(tmp_path, web):
    from harvest.config import Settings
    from harvest.service import HarvestService
    from harvest.store.repo import Repo
    repo = Repo(tmp_path / "t.db")
    s = HarvestService(Settings(arctic_min_interval_s=0, pullpush_min_interval_s=0), repo=repo,
                       client=httpx.Client(transport=httpx.MockTransport(web)))
    with s._sync_lock() as got:
        assert got
        assert s.sync_run()["status"] == "busy"
    assert s.sync_run()["status"] == "ok"


def test_worker_processes_queued_requests(svc, web):
    web.on(is_("/posts/search"), json_resp(load("arctic_posts_search.json")))
    svc.watch_add("sp", subreddit="SideProject")
    rid = svc.request_create("sync", {"watch": "sp"}, by="dashboard")["request_id"]
    other = svc.request_create("classify", {}, by="dashboard")["request_id"]
    done = svc.process_requests()
    assert done == [{"id": rid, "kind": "sync", "ok": True}]
    pend = {r["id"] for r in svc.repo.pending_requests()}
    assert pend == {other}  # classify needs Claude, stays pending


# ---------------------------------------------------------------- ideas -----------------------
def test_idea_scoring_validation_and_evidence(svc, web):
    ids = seed_posts(svc, web)
    r = svc.idea_upsert(title="Invoice copier", demand_score=80, feasibility_score=70, maintenance_profile="A",
                        problem_statement="p", revenue_model="one-time")
    assert r["total_score"] == round(80 ** 0.6 * (0.55 * 70 + 0.45 * 100) ** 0.4, 1)
    d = svc.idea_upsert(title="Heavy SaaS", demand_score=80, feasibility_score=70, maintenance_profile="D")
    assert d["total_score"] < r["total_score"]
    assert "error" in svc.idea_upsert(title="x", maintenance_profile="Q")
    assert "error" in svc.idea_upsert(title="x", demand_score=150)
    assert "error" in svc.idea_upsert(idea_id=999, status="new")
    up = svc.idea_upsert(idea_id=r["idea_id"], demand_score=90)       # partial update keeps other fields
    assert up["total_score"] > r["total_score"]
    assert svc.idea_link_evidence(r["idea_id"], [{"kind": "post", "ref_id": ids[0], "quote": "copy by hand"}])["linked"] == 1
    assert "error" in svc.idea_link_evidence(r["idea_id"], [{"kind": "tweet", "ref_id": "1"}])
    g = svc.idea_get(r["idea_id"])
    assert g["evidence"][0]["quote"] == "copy by hand" and g["evidence"][0]["url"].startswith("https://www.reddit.com/r/")
    assert g["demand_hint"]["evidence_posts"] == 1
    ranked = svc.idea_list()["ideas"]
    assert ranked[0]["id"] == r["idea_id"]
    assert [i["title"] for i in svc.idea_list(profiles=["A", "B"])["ideas"]] == ["Invoice copier"]
