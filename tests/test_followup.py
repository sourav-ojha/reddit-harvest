"""Run-1 follow-ups: pacer refusals, find_subreddits budget, get_unclassified filters, scoring, evidence links."""
import json

import httpx
import pytest

from harvest import classify
from harvest.config import Settings
from harvest.service import HarvestService
from tests.conftest import json_resp, load
from tests.test_phase35 import GOOD, is_, live_posts, seed_posts


# ------------------------------------------------------------------------------ pacer ------------
def test_pacer_refusal_is_not_a_request_and_reports_retry_after(repo, web):
    settings = Settings(arctic_min_interval_s=100.0, pullpush_min_interval_s=0.0)
    client = httpx.Client(transport=httpx.MockTransport(web), headers={"User-Agent": "t"})
    svc = HarvestService(settings, repo=repo, client=client, clock=lambda: 1797600000.0)
    for src in svc.sources.values():
        src.max_wait_s = 1.0
    web.on(is_("/posts/search"), json_resp(live_posts()))
    first = svc.search_posts(subreddit="SideProject", after="2026-12-10", before="2026-12-18")
    assert first["provenance"]["requests_made"] == 1
    second = svc.search_posts(subreddit="other", after="2026-12-10", before="2026-12-18")
    prov = second["provenance"]
    assert prov["requests_made"] == 0 and web.count("/posts/search") == 1
    assert prov["retry_after_s"] >= 90
    assert any("no request was sent" in e for e in prov["errors"])


# ------------------------------------------------------------------------ find_subreddits ------
def test_find_subreddits_budget_and_local_activity(svc, web):
    web.on(is_("/subreddits/search"), json_resp(load("arctic_subreddits_search.json")))
    web.on(is_("/posts/search"), json_resp(load("arctic_posts_search.json")))
    r = svc.find_subreddits(names=["microsaas"], max_requests=0)
    assert r["results"][0].get("skipped") and r["requests_made"] == 0 and web.count() == 0
    r = svc.find_subreddits(names=["microsaas"])
    assert r["requests_made"] == 2
    again = svc.find_subreddits(names=["microsaas"])        # known sub, activity from what we stored
    assert again["requests_made"] == 0 or again["results"][0]["activity_from"] in ("local", "fetched")
    n = web.count()
    svc.find_subreddits(names=["microsaas"])
    assert web.count() == n or again["results"][0]["activity_from"] != "local"


def test_find_subreddits_uses_fresh_local_posts_for_free(svc, web):
    ids = seed_posts(svc, web)
    web.on(is_("/subreddits/search"), json_resp(load("arctic_subreddits_search.json")))
    svc.find_subreddits(names=["microsaas"], check_activity=False)   # stores the sub
    fresh = max(p["created_utc"] for p in svc.repo.query_posts(subreddit="SideProject", limit=5))
    svc.now[0] = fresh + 3600
    svc.repo.conn.execute("UPDATE posts SET subreddit_lc='microsaas', subreddit='microsaas'")
    before = web.count("/posts/search")
    r = svc.find_subreddits(names=["microsaas"])
    assert r["results"][0]["activity_from"] == "local" and web.count("/posts/search") == before
    assert ids


# ----------------------------------------------------------------------- get_unclassified ------
def seed_specs(svc, web, specs):
    """Store one post per (title, selftext) spec. Ids are p0, p1, ..."""
    base = load("arctic_posts_search.json")["data"][0]
    data = [{**base, "id": f"p{i}", "title": t, "selftext": b, "removed_by_category": None,
             "created_utc": 1797500000 - i * 60} for i, (t, b) in enumerate(specs)]
    web.handlers.clear()
    web.on(is_("/posts/search"), json_resp({"data": data}))
    svc.search_posts(subreddit="SideProject", after="2026-12-10", before="2026-12-18")
    return [d["id"] for d in data]


SPECS = [
    ("Is there a tool to merge invoices?", "I spend hours on this every week."),        # p0 keep
    ("I built a tool for invoices", "is there a tool like it? launching today"),         # p1 promo
    ("What should I build next?", "any ideas, is there a tool people want"),             # p2 solicitation
    ("Gone", "[removed]"),                                                               # p3 removed
    ("Funny cat", "just a meme, nothing else"),                                          # p4 no signal
    ("Spreadsheet pain", "I built a spreadsheet but it breaks. Looking for a tool."),    # p5 keep (not promo)
]


def test_get_unclassified_rubric_once_and_filters(svc, web):
    seed_specs(svc, web, SPECS)
    first = svc.get_unclassified(limit=50)
    assert "label_schema" in first and "already sent" not in first["rubric"]
    assert {i["id"] for i in first["items"]} == {"p0", "p5"}
    assert first["filtered_out"]["noise_solicitation_or_promo"] == 2 and first["filtered_out"]["no_signal"] == 1
    assert first["unclassified_total"] == 5                       # the removed post is not counted
    second = svc.get_unclassified(limit=5)
    assert "label_schema" not in second and "already sent" in second["rubric"]
    assert "label_schema" in svc.get_unclassified(limit=1, include_rubric=True)
    assert "error" in svc.get_unclassified(prefilter="bogus")
    loose = svc.get_unclassified(limit=50, prefilter="none", skip_noise=False)
    assert {i["id"] for i in loose["items"]} == {"p0", "p1", "p2", "p4", "p5"}


def test_signals_or_engaged_keeps_engaged_posts(svc, web):
    seed_specs(svc, web, SPECS)
    svc.repo.conn.execute("UPDATE posts SET score=50, num_comments=40 WHERE id='p4'")
    svc.repo.conn.commit()
    assert "p4" not in {i["id"] for i in svc.get_unclassified(limit=50)["items"]}
    assert "p4" in {i["id"] for i in svc.get_unclassified(limit=50, prefilter="signals_or_engaged")["items"]}


def test_auto_skip_prevents_rescan_and_mark_skipped(svc, web):
    seed_specs(svc, web, SPECS)
    a = svc.get_unclassified(limit=50, auto_skip=True)
    assert a["filtered_out"]["auto_skipped"] == 3 and a["scanned"] == 5
    b = svc.get_unclassified(limit=50, auto_skip=True)
    assert b["scanned"] == 2 and b["filtered_out"]["no_signal"] == 0     # skipped ones are not rescanned
    assert svc.repo.conn.execute("SELECT COUNT(*) FROM classifications WHERE is_positive=1").fetchone()[0] == 0
    r = svc.mark_skipped("pain_point", ["p0", "nope"], reason="meme")
    assert r["skipped"] == 1 and r["unknown_ids"] == ["nope"]
    assert svc.get_unclassified(limit=50)["unclassified_total"] == 1
    svc.repo.conn.execute("UPDATE classifications SET review_status='confirmed' WHERE item_id='p0'")
    svc.repo.conn.commit()
    assert svc.mark_skipped("pain_point", ["p0"])["skipped"] == 0          # human-reviewed rows are never overwritten


def test_noise_flags_only_on_title_or_head():
    assert classify.noise_flags("What should I build this weekend?", "") == ["solicitation"]
    assert classify.noise_flags("Invoices drive me crazy", "I built a spreadsheet but it breaks") == []
    assert classify.noise_flags("My workflow", "I built a tool for this, check out my site") == ["self_promo"]


# ------------------------------------------------------------------------------- taxonomy ------
def test_old_taxonomy_upgraded_in_place_without_version_bump(svc):
    t = svc.repo.get_taxonomy("pain_point")
    old_fields = {k: v for k, v in t["schema"]["fields"].items() if k not in classify.NEW_OPTIONAL_FIELDS}
    svc.repo.update_taxonomy(t["id"], classify.PAIN_POINT_RUBRIC, {**t["schema"], "fields": old_fields})
    svc.ensure_default_taxonomies()
    t2 = svc.repo.get_taxonomy("pain_point")
    assert t2["version"] == 1 and t2["id"] == t["id"]
    assert set(classify.NEW_OPTIONAL_FIELDS) <= set(t2["schema"]["fields"]) and "existing_free_solution" in t2["rubric_md"]
    svc.ensure_default_taxonomies()
    assert svc.repo.get_taxonomy("pain_point")["rubric_md"] == t2["rubric_md"]     # idempotent


def test_new_fields_validate_and_lower_score():
    s = classify.PAIN_POINT_SCHEMA
    ok = {**GOOD, "existing_free_solution": "strong", "is_solicitation": False, "is_self_promo": False}
    assert classify.validate_labels(s, ok) == []
    assert classify.validate_labels(s, {**GOOD, "existing_free_solution": "maybe"})
    base = classify.default_pain_score(GOOD)
    assert classify.default_pain_score({**GOOD, "existing_free_solution": "strong"}) < base
    assert classify.default_pain_score({**GOOD, "existing_free_solution": "partial"}) < base
    assert classify.default_pain_score({**GOOD, "is_self_promo": True}) < base * 0.5


# --------------------------------------------------------------------------------- ideas -------
def test_demand_gates_idea_score(svc):
    t = svc.idea_total
    extension = t(62, 50, "B")
    calculator = t(35, 92, "A")
    banner = t(15, 92, "A")
    assert extension > calculator > banner
    assert t(0, 100, "A") == 0 and t(None, 50, "A") is None


def test_idea_rescore_updates_stored_totals(svc):
    r = svc.idea_upsert(title="x", demand_score=40, feasibility_score=60, maintenance_profile="A")
    svc.repo.set_idea_total(r["idea_id"], 99.0)
    assert svc.idea_rescore() == {"rescored": 1}
    assert svc.idea_rescore() == {"rescored": 0}
    assert svc.repo.get_idea(r["idea_id"])["total_score"] == r["total_score"]


def test_comment_evidence_has_subreddit_and_permalink(svc, web):
    post = {**load("arctic_posts_search.json")["data"][0], "id": "1xktedk", "num_comments": 46, "created_utc": 1793000000}
    web.on(is_("/posts/ids"), json_resp({"data": [post]}))
    web.on(is_("/comments/tree"), json_resp(load("arctic_comments_tree_nested.json")))
    svc.fetch_comments("1xktedk")
    cid = svc.repo.conn.execute("SELECT id FROM comments WHERE post_id='1xktedk' LIMIT 1").fetchone()[0]
    idea = svc.idea_upsert(title="c", demand_score=50, feasibility_score=50, maintenance_profile="A")["idea_id"]
    svc.idea_link_evidence(idea, [{"kind": "comment", "ref_id": cid, "quote": "q"},
                                  {"kind": "post", "ref_id": "1xktedk", "quote": "p"}])
    ev = {e["kind"]: e for e in svc.idea_get(idea)["evidence"]}
    assert ev["comment"]["subreddit"] == ev["post"]["subreddit"] and ev["comment"]["subreddit"]
    assert ev["comment"]["url"].endswith(f"/{cid}/") and ev["comment"]["url"].startswith("https://www.reddit.com/r/")
    assert ev["comment"]["post_id"] == "1xktedk"


# ------------------------------------------------------------ run-2 follow-ups: auto_skip -------
def test_weak_signals_need_two_strong_needs_one():
    assert not classify.passes_signals("This job is so frustrating")
    assert classify.passes_signals("so tedious and frustrating")
    assert classify.passes_signals("Is there a tool for payroll?")
    assert classify.signal_hits("so frustrating")            # still reported as a (weak) hit


def test_new_solicitation_phrases():
    assert classify.noise_flags("What annoying task would you pay to never do again?", "") == ["solicitation"]
    assert classify.noise_flags("What's your biggest time sink at work?", "") == ["solicitation"]


def test_auto_skip_marks_not_looked_at_and_never_counts_as_negative(svc, web):
    seed_specs(svc, web, SPECS)
    svc.get_unclassified(limit=50, auto_skip=True)
    rows = svc.repo.conn.execute("SELECT is_positive, score FROM classifications WHERE classified_by='prefilter'").fetchall()
    assert len(rows) == 3 and all(r[0] is None and r[1] is None for r in rows)
    svc.mark_skipped("pain_point", ["p0"], reason="meme")          # Claude's decision IS a real negative
    stats = svc.repo.classification_stats(svc._tax("pain_point")["id"])
    assert stats["prefilter_skipped"] == 3 and stats["labelled_negatives"] == 1


def test_busy_threads_are_held_back_not_auto_skipped(svc, web):
    ids = seed_specs(svc, web, SPECS)
    svc.repo.conn.execute("UPDATE posts SET num_comments=62 WHERE id='p4'")      # busy, no signal phrases
    svc.repo.conn.commit()
    r = svc.get_unclassified(limit=50, auto_skip=True)
    assert r["filtered_out"]["held_back_busy_threads"] == 1 and "held_back_tip" in r
    assert svc.repo.conn.execute("SELECT COUNT(*) FROM classifications WHERE item_id='p4'").fetchone()[0] == 0
    assert "p4" in {i["id"] for i in svc.get_unclassified(limit=50, prefilter="none")["items"]}
    assert ids


def test_reset_prefilter_skips_leaves_claude_labels(svc, web):
    seed_specs(svc, web, SPECS)
    svc.get_unclassified(limit=50, auto_skip=True)                # p1,p2,p4 prefilter-skipped
    svc.mark_skipped("pain_point", ["p0"])
    svc.save_classifications("pain_point", [{"item_id": "p5", "labels": {"is_pain_point": False}}])
    assert svc.reset_prefilter_skips("pain_point", min_comments=10_000) == {"reset": 0}
    assert svc.reset_prefilter_skips("pain_point") == {"reset": 3}
    left = {r[0] for r in svc.repo.conn.execute("SELECT item_id FROM classifications")}
    assert left == {"p0", "p5"}
    assert "error" in svc.reset_prefilter_skips("nope")


def test_old_prefilter_negatives_are_normalised(svc, web):
    seed_specs(svc, web, SPECS)
    tid = svc._tax("pain_point")["id"]
    svc.repo.upsert_classification(tid, "post", "p4", {"is_pain_point": False}, 0, 0.0, "skipped: x", "prefilter")
    svc.ensure_default_taxonomies()
    assert tuple(svc.repo.conn.execute("SELECT is_positive, score FROM classifications WHERE item_id='p4'").fetchone()) == (None, None)


def test_post_evidence_has_post_id_and_query_local_is_capped(svc, web):
    seed_specs(svc, web, SPECS)
    idea = svc.idea_upsert(title="t", demand_score=50, feasibility_score=50, maintenance_profile="A")["idea_id"]
    svc.idea_link_evidence(idea, [{"kind": "post", "ref_id": "p0", "quote": "q"}])
    assert svc.idea_get(idea)["evidence"][0]["post_id"] == "p0"
    big = svc.query_local("select title, selftext from posts", max_rows=200, max_chars=300)
    assert big["truncated"] and big["note"] and 0 < len(big["rows"]) < 6
    small = svc.query_local("select count(*) from posts")
    assert small["rows"] == [[6]] and not small["truncated"]


# ------------------------------------------------------------------ security review follow-ups -----
@pytest.mark.parametrize("bad", [
    "@evil.example/x", "//evil.example/r/a/comments/abc/", "https://evil.example/r/a/comments/abc/",
    "/r/a/comments/abc/x?y=1", "/u/someone", "javascript:alert(1)", "", None, 5, "/r/a/comments/abc/\\evil",
])
def test_unsafe_permalinks_are_dropped(bad):
    from harvest.normalize import reddit_url, safe_permalink
    assert safe_permalink(bad) is None and reddit_url(bad) is None


def test_good_permalink_kept_and_posts_never_store_a_bad_one(svc, web):
    from harvest.normalize import normalize_post, reddit_url
    good = "/r/Etsy/comments/1ydk10t/im_so_sick_of_filtering/"
    assert reddit_url(good) == "https://www.reddit.com" + good
    raw = {**load("arctic_posts_search.json")["data"][0], "permalink": "@evil.example/x"}
    assert normalize_post(raw)["permalink"] is None
    web.on(is_("/posts/search"), json_resp({"data": [raw]}))
    r = svc.search_posts(subreddit="SideProject", after="2026-12-10", before="2026-12-18")
    assert r["items"] and all(i["url"] is None or i["url"].startswith("https://www.reddit.com/r/") for i in r["items"])


def test_dashboard_refuses_non_loopback_host_without_flag():
    from typer.testing import CliRunner
    from harvest.cli import app
    res = CliRunner().invoke(app, ["dashboard", "--host", "0.0.0.0"])
    assert res.exit_code == 2 and "Refusing to bind" in res.output
