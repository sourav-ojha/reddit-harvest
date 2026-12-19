"""Phase A (v2): project memory - sources with roles, tags, insights, findings, actions, summaries, brief, merge."""
import json

import pytest

from harvest.store import db


def seed(repo, n=3, sub="Etsy"):
    rows = []
    for i in range(n):
        rows.append((f"p{i}", sub, sub.lower(), f"Looking for non AI artists {i}", f"Body text number {i} about handmade ai slop",
                     f"/r/{sub}/comments/p{i}/x/", 5 + i, 10 * i, 1797000000 + i * 100, 0))
    with repo.conn:
        repo.conn.executemany(
            "INSERT INTO posts(id, subreddit, subreddit_lc, title, selftext, permalink, score, num_comments, created_utc, is_removed) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
        repo.conn.execute(
            "INSERT INTO comments(id, post_id, author, body, score, created_utc) VALUES ('c1','p0','someone',"
            "'Maybe someone should make a list of human only shops',3,1797000500)")


@pytest.fixture
def ws(svc):
    seed(svc.repo)
    svc.project_create("ideas", question="q?", goal="find ideas")
    return svc


def test_project_create_has_goal_and_log(svc):
    p = svc.project_create("alpha", goal="g")
    assert p["goal"] == "g" and p["status"] == "active" and p["created"] is True
    assert svc.project_create("alpha")["created"] is False
    assert svc.repo.activity(p["id"])[0]["what"] == "project created"
    assert "error" in svc.project_update("alpha", status="bogus")
    assert svc.project_update("alpha", status="paused")["project"]["status"] == "paused"


def test_unknown_project_lists_existing(ws):
    r = ws.project_brief("nope")
    assert "error" in r and "ideas" in r["existing_projects"]


def test_sources_roles_and_rejected_needs_reason(ws):
    r = ws.project_add_subreddits("ideas", [{"name": "r/Etsy", "role": "core", "why": "signal"},
                                            {"name": "Bad", "role": "rejected"}])
    assert "error" in r and r["saved"] == ["etsy"]  # rejected without a reason is refused, the valid one is kept
    assert ws.project_add_subreddits("ideas", [{"name": "bad", "role": "rejected", "why": "promo only"}])["saved"] == ["bad"]
    src = {s["subreddit"]: s for s in ws.project_sources("ideas")["sources"]}
    assert src["etsy"]["role"] == "core" and src["etsy"]["posts_stored"] == 3
    assert src["bad"]["why"] == "promo only"
    # promoting keeps the old reason when none is given
    ws.project_add_subreddits("ideas", [{"name": "etsy", "role": "candidate"}])
    assert {s["subreddit"]: s for s in ws.project_sources("ideas")["sources"]}["etsy"]["why"] == "signal"


def test_project_items_subreddit_becomes_source(ws):
    ws.project_add_items("ideas", [{"kind": "subreddit", "ref_id": "r/Excel", "note": "Q&A"}])
    assert "excel" in {s["subreddit"] for s in ws.project_sources("ideas")["sources"]}


def test_source_yield_is_live(ws):
    ws.project_add_subreddits("ideas", [{"name": "etsy", "role": "core", "why": "w"}])
    tax = ws.repo.get_taxonomy("pain_point")
    with ws.repo.conn:
        ws.repo.conn.execute("INSERT INTO classifications(item_kind,item_id,taxonomy_id,labels_json,is_positive,score,classified_by,classified_at) "
                             "VALUES ('post','p0',?,'{}',1,80,'claude',1)", (tax["id"],))
        ws.repo.conn.execute("INSERT INTO classifications(item_kind,item_id,taxonomy_id,labels_json,is_positive,score,classified_by,classified_at) "
                             "VALUES ('post','p1',?,'{}',0,NULL,'prefilter',1)", (tax["id"],))
    s = ws.project_sources("ideas")["sources"][0]
    assert s["reviewed"] == 1 and s["positives"] == 1 and s["signal_rate"] == 1.0  # prefilter rows never count as reviewed


def test_tags_normalised_and_validated(ws):
    r = ws.tag_items([{"kind": "post", "ref_id": "p0"}], ["AI Slop", "buyer-demand"], project="ideas")
    assert r["tags"] == ["ai-slop", "buyer-demand"] and r["tagged"] == 2
    assert ws.tag_items([{"kind": "post", "ref_id": "p0"}], ["ai-slop"], project="ideas")["tagged"] == 0  # idempotent
    assert "error" in ws.tag_items([{"kind": "post", "ref_id": "p0"}], ["!!!"])
    assert "error" in ws.tag_items([{"kind": "post", "ref_id": "ghost"}], ["x"])  # never tag what is not stored
    assert {t["name"] for t in ws.list_tags("ideas")["tags"]} == {"ai-slop", "buyer-demand"}
    assert ws.untag("post", "p0", "ai-slop")["removed"] == 1


def test_insights_verify_quotes(ws):
    r = ws.save_insights("ideas", [
        {"kind": "post", "ref_id": "p0", "takeaway": "buyer wants a list", "quote": "looking for NON ai artists 0", "worth_acting_on": True, "tags": ["etsy"]},
        {"kind": "comment", "ref_id": "c1", "takeaway": "proposes a directory", "quote": "this words never appear"},
    ])
    assert r["saved"] == 2 and r["quotes_not_found_verbatim"] == ["c1"]
    rows = {i["item_id"]: i for i in ws.repo.item_insights("post", "p0")}
    assert rows["p0"]["quote_verified"] == 1 and rows["p0"]["worth_acting_on"] == 1
    assert ws.repo.item_insights("comment", "c1")[0]["quote_verified"] == 0
    assert "error" in ws.save_insights("ideas", [{"kind": "post", "ref_id": "ghost", "takeaway": "x"}])


def test_finding_requires_stored_evidence_and_checks_quotes(ws):
    bad = ws.finding_add("ideas", "t", evidence=[{"kind": "post", "ref_id": "ghost", "quote": "x"}])
    assert "error" in bad and ws.repo.project_findings(ws.repo.project_row("ideas")["id"]) == []  # nothing half-saved
    r = ws.finding_add("ideas", "Buyers want a list", type="pain", confidence=0.7, tags=["etsy"], evidence=[
        {"kind": "comment", "ref_id": "c1", "quote": "make a list of human only shops"},
        {"kind": "post", "ref_id": "p1", "stance": "counter", "quote": "not in the text"}])
    assert r["evidence"] == 2 and r["quotes_not_found_verbatim"] == ["p1"]
    f = ws.finding_get(r["finding_id"])
    assert f["tags"] == ["etsy"] and {e["stance"] for e in f["evidence"]} == {"support", "counter"}
    assert all(e["url"].startswith("https://www.reddit.com/r/") for e in f["evidence"])
    assert "warning" in ws.finding_add("ideas", "no evidence")
    assert "error" in ws.finding_add("ideas", "x", type="bogus")
    assert "error" in ws.finding_add("ideas", "x", confidence=1.5)


def test_finding_update_and_status(ws):
    fid = ws.finding_add("ideas", "t", evidence=[{"kind": "post", "ref_id": "p0"}])["finding_id"]
    assert ws.finding_update(fid, status="confirmed", confidence=0.8)["updated"] == ["status", "confidence"]
    assert ws.finding_get(fid)["status"] == "confirmed"
    assert "error" in ws.finding_update(fid, status="maybe")
    assert "error" in ws.finding_update(999, status="new")


def test_actions_lifecycle_and_due(ws):
    a = ws.action_add("ideas", "verify shops", owner="you", priority=1, due="2026-12-01")["action_id"]
    b = ws.action_add("ideas", "resync", owner="claude")["action_id"]
    assert "error" in ws.action_add("ideas", "x", owner="bob") and "error" in ws.action_add("ideas", "x", due="soon")
    acts = {x["id"]: x for x in ws.action_list("ideas")["actions"]}
    assert acts[a]["overdue"] is True and acts[a]["due"] == "2026-12-01" and acts[b]["overdue"] is False
    ws.action_update(a, status="done")
    assert [x["id"] for x in ws.action_list("ideas")["actions"]] == [b]
    assert ws.repo.get_action(a)["done_at"] is not None
    ws.action_update(a, status="todo")
    assert ws.repo.get_action(a)["done_at"] is None
    ws.action_update(a, due="")  # empty string clears the date
    assert ws.repo.get_action(a)["due"] is None


def test_summary_versions(ws):
    assert ws.project_set_summary("ideas", "v1", ["k"], ["q?"])["version"] == 1
    assert ws.project_set_summary("ideas", "v2")["version"] == 2
    p = ws.repo.project_row("ideas")
    assert p["summary_md"] == "v2" and ws.repo.latest_summary(p["id"])["version"] == 2
    assert "error" in ws.project_set_summary("ideas", "  ")


def test_brief_and_next_steps(ws):
    ws.project_add_subreddits("ideas", [{"name": "etsy", "role": "core", "why": "w"},
                                        {"name": "promo", "role": "rejected", "why": "promo"}])
    ws.finding_add("ideas", "f", evidence=[{"kind": "post", "ref_id": "p0"}])
    b = ws.project_brief("ideas")
    assert b["counts"]["posts"] == 3 and b["counts"]["rejected_sources"] == 1 and b["counts"]["findings_new"] == 1
    rej = next(s for s in b["sources"] if s["subreddit"] == "promo")
    assert set(rej) == {"subreddit", "role", "why"}  # rejected sources stay compact
    steps = " ".join(b["next_steps"])
    assert "No watch on core sources: etsy" in steps and "Unreviewed posts" in steps and "wait for review" in steps
    assert "No summary yet" not in steps or b["counts"]["reviewed"] == 0
    ws.project_set_summary("ideas", "s", open_questions=["why?"])
    assert "why?" in " ".join(ws.project_next_steps("ideas")["next_steps"])


def test_posts_view_filters(ws):
    ws.project_add_subreddits("ideas", [{"name": "etsy", "role": "core", "why": "w"}])
    ws.tag_items([{"kind": "post", "ref_id": "p1"}], ["ai-slop"], project="ideas")
    pid = ws.repo.project_row("ideas")["id"]
    assert ws.repo.project_posts(pid)["total"] == 3
    assert [r["id"] for r in ws.repo.project_posts(pid, tag="ai-slop")["rows"]] == ["p1"]
    assert ws.repo.project_posts(pid, label="unreviewed")["total"] == 3
    assert ws.repo.project_posts(pid, q="handmade")["total"] == 3
    ws.project_add_subreddits("ideas", [{"name": "etsy", "role": "rejected", "why": "gone"}])
    assert ws.repo.project_posts(pid)["total"] == 0  # rejected sources leave the working set


def test_merge_projects_moves_everything(ws):
    ws.project_create("run-a")
    ws.project_create("run-b")
    ws.project_add_subreddits("run-a", [{"name": "etsy", "role": "core", "why": "w"}])
    ws.finding_add("run-a", "fa", evidence=[{"kind": "post", "ref_id": "p0"}])
    ws.action_add("run-b", "ab")
    ws.project_set_summary("run-a", "sa")
    ws.project_set_summary("ideas", "base")
    ws.project_note("run-b", "n", "body")
    idea = ws.idea_upsert(title="i", project="run-a")["idea_id"]
    r = ws.project_merge(["run-a", "run-b"], into="ideas")
    assert r["moved"]["findings"] == 1 and r["moved"]["action_items"] == 1 and r["moved"]["notes"] == 1
    assert ws.repo.project_row("run-a") is None
    pid = ws.repo.project_row("ideas")["id"]
    assert [s["version"] for s in ws.repo.summaries(pid)] == [2, 1]  # renumbered after the target's own versions
    assert ws.repo.get_idea(idea)["project_id"] == pid and ws.repo.get_idea(idea)["project"] == "ideas"
    assert "etsy" in {s["subreddit"] for s in ws.project_sources("ideas")["sources"]}


def test_migration_003_upgrades_a_populated_v2_database():
    """Existing data must survive: subreddit project_items become candidate sources, ideas get project_id."""
    conn = db.connect(":memory:")
    conn.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at INTEGER)")
    for version, name, sql in db._migration_files():
        if version <= 2:
            conn.executescript(sql)
            conn.execute("INSERT INTO schema_migrations VALUES (?, 0)", (version,))
    conn.execute("INSERT INTO projects(name, question, created_at) VALUES ('old', 'q', 5)")
    conn.execute("INSERT INTO project_items(project_id, kind, ref_id, note, created_at) VALUES (1, 'subreddit', 'r/Etsy', 'n', 1)")
    conn.execute("INSERT INTO ideas(title, project, created_at, updated_at) VALUES ('i', 'old', 1, 1)")
    conn.commit()
    assert db.migrate(conn)[0] == 3  # 003 applies first; later migrations follow
    p = conn.execute("SELECT * FROM projects").fetchone()
    assert p["status"] == "active" and p["updated_at"] == 5 and p["question"] == "q"
    s = conn.execute("SELECT subreddit, role, why FROM project_subreddits").fetchone()
    assert tuple(s) == ("etsy", "candidate", "n")
    assert conn.execute("SELECT project_id FROM ideas").fetchone()[0] == 1
    assert db.migrate(conn) == []  # idempotent
