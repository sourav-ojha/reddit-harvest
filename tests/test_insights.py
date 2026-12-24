"""Phases C and D (v2): entities, tags management, trends, rising terms, digest, report/export, search facets,
subreddit explorer, seeded-thread stat, and the dashboard routes and writes that use them."""
import csv
import io

import pytest
from starlette.testclient import TestClient

from harvest.service_insights import _terms
from harvest.web.app import build_app

from tests.test_workspace import seed

DAY = 86400


def add_posts(repo, sub, n, start_ts, texts, step=3600, tag=""):
    rows = [(f"{sub}{tag}{i}", sub, sub.lower(), texts[i % len(texts)][0], texts[i % len(texts)][1], f"/r/{sub}/comments/{sub}{i}/x/",
             1, 5, start_ts + i * step, 0) for i in range(n)]
    with repo.conn:
        repo.conn.executemany(
            "INSERT INTO posts(id, subreddit, subreddit_lc, title, selftext, permalink, score, num_comments, created_utc, is_removed) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)", rows)


@pytest.fixture
def ws(svc):
    seed(svc.repo)
    svc.project_create("ideas", goal="find ideas")
    svc.project_add_subreddits("ideas", [{"name": "etsy", "role": "core", "why": "signal"}])
    return svc


def test_migration_004_creates_entity_tables(svc):
    names = {r[0] for r in svc.repo.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"entities", "entity_mentions"} <= names


def test_entities_need_stored_items_and_verify_quotes(ws):
    r = ws.entity_add_mentions("ideas", [
        {"kind": "competitor", "name": "Opus Clip", "note": "$19/mo",
         "mentions": [{"kind": "comment", "ref_id": "c1", "sentiment": "negative", "quote": "make a LIST of human only shops"},
                      {"kind": "post", "ref_id": "ghost", "quote": "x"}]},
        {"kind": "bogus", "name": "x"}, {"kind": "tool", "name": ""}])
    assert r["saved"] == [{"id": r["saved"][0]["id"], "name": "Opus Clip", "mentions": 1}]
    assert len(r["problems"]) == 3  # unknown post, bad kind, empty name
    ent = ws.entity_list("ideas")["entities"][0]
    assert ent["name"] == "Opus Clip" and ent["mentions"] == 1 and ent["negative"] == 1
    m = ws.repo.entity_mentions(ent["id"])[0]
    assert m["quote_verified"] == 1 and m["post_id"] == "p0"  # verified against stored text, joined to its post
    assert ws.entity_add_mentions("ideas", [{"kind": "competitor", "name": "Opus Clip"}])["saved"][0]["id"] == ent["id"]  # upsert
    assert ws.entity_remove(ent["id"]) == {"removed": True} and ws.entity_list("ideas")["entities"] == []
    assert "error" in ws.entity_add_mentions("nope", [])


def test_tag_rename_merge_delete(ws):
    ws.tag_items([{"kind": "post", "ref_id": "p0"}, {"kind": "post", "ref_id": "p1"}], ["ai-slop"], project="ideas")
    ws.tag_items([{"kind": "post", "ref_id": "p1"}], ["slop"], project="ideas")
    assert ws.tag_rename("ai-slop", "AI Slop")["result"] == "unchanged"  # same tag once normalised
    assert ws.tag_rename("ai-slop", "Slop AI")["result"] == "renamed"  # names are normalised to lower-case slugs
    ov = {t["name"]: t for t in ws.repo.tag_overview()}
    names = set(ov)
    assert len(names) == 2
    new = next(n for n in names if n != "slop")
    # merging into an existing tag moves its items; a post that has both ends up with one row, not an error
    assert ws.tag_rename(new, "slop")["result"] == "merged"
    ov = {t["name"]: t for t in ws.repo.tag_overview()}
    assert set(ov) == {"slop"} and ov["slop"]["posts"] == 2
    assert ws.tag_rename("missing", "x")["result"] == "missing" and "error" in ws.tag_rename("", "x")
    assert ws.tag_delete("slop") == {"deleted": True} and ws.repo.tag_overview() == []


def test_search_facets_and_highlight(ws):
    ws.tag_items([{"kind": "post", "ref_id": "p1"}], ["pick"], project="ideas")
    pid = ws.repo.project_row("ideas")["id"]
    r = ws.repo.search_posts_facets("handmade", limit=10)
    assert r["total"] == 3 and "\x02" in r["rows"][0]["snip"]
    assert ws.repo.search_posts_facets("handmade", tag="pick")["total"] == 1
    assert ws.repo.search_posts_facets("handmade", subreddit="r/Etsy", pid=pid)["total"] == 3
    assert ws.repo.search_posts_facets("handmade", subreddit="other")["total"] == 0
    assert ws.repo.search_posts_facets("handmade", limit=1, offset=2)["rows"].__len__() == 1
    assert ws.repo.search_posts_facets("%%% ((", limit=5)["total"] == 0  # punctuation only is an empty query, not an error
    assert ws.repo.search_comments_facets("list")["rows"][0]["post_id"] == "p0"
    ws.finding_add("ideas", "A list of shops", type="pain", evidence=[{"kind": "post", "ref_id": "p0", "quote": "non AI artists"}])
    assert ws.repo.search_findings_ideas("list shops")["findings"][0]["title"] == "A list of shops"
    assert ws.repo.search_findings_ideas("100%_ sure")["findings"] == []  # LIKE wildcards are escaped


def test_subreddit_explorer(ws):
    rows = {r["name"]: r for r in ws.repo.subreddit_list()}
    assert rows["etsy"]["posts"] == 3 and rows["etsy"]["used_by"] == "ideas:core"
    d = ws.repo.subreddit_detail("r/Etsy")
    assert d["stats"]["posts"] == 3 and d["projects"][0]["role"] == "core"
    assert ws.repo.subreddit_detail("nothing") is None
    assert [p["id"] for p in ws.repo.subreddit_top_posts("etsy")][0] == "p2"  # most comments first


def test_terms_and_rising(ws):
    assert _terms("Invoice templates", "the best invoice tool") >= {"invoice", "invoice templates", "tool", "templates"}
    assert "the" not in _terms("the and of", "")
    now = ws._now()  # the service's fixed clock; mixing in the real date made this fail as time passed
    base = [("quiet title", "nothing special here")]
    add_posts(ws.repo, "growth", 30, now - 40 * DAY, base, step=DAY // 2)          # baseline window
    add_posts(ws.repo, "growthnew", 0, now, base)
    add_posts(ws.repo, "recent", 30, now - 6 * DAY, [("spreadsheet invoice chaos", "invoice spreadsheet again")], step=3600 * 4)
    ws.project_add_subreddits("ideas", [{"name": "growth", "role": "core"}, {"name": "recent", "role": "core"}])
    # 'recent' has no baseline, so it must be excluded rather than making every word look like it is surging
    r = ws.rising_terms("ideas", days=7, base_days=28)
    assert any(e["subreddit"] == "recent" for e in r["excluded"]) and "recent" not in r["used"]
    # give it a baseline in which the phrase never occurs, then it is a real riser
    add_posts(ws.repo, "recent", 30, now - 30 * DAY, base, step=3600 * 6, tag="old")
    r = ws.rising_terms("ideas", days=7, base_days=28)
    assert "recent" in r["used"] and any(t["term"] == "spreadsheet invoice" for t in r["terms"])


def test_trends_digest_and_report(ws):
    now = ws._now()  # the service's fixed clock; mixing in the real date made this fail as time passed
    add_posts(ws.repo, "etsyx", 5, now - 2 * DAY, [("t", "b")])
    ws.project_add_subreddits("ideas", [{"name": "etsyx", "role": "core"}])
    ws.finding_add("ideas", "Buyers want a list", type="pain", confidence=0.7,
                   evidence=[{"kind": "comment", "ref_id": "c1", "quote": "make a list of human only shops"}])
    a = ws.action_add("ideas", "ship it", due="2020-01-01")
    ws.project_set_summary("ideas", "Some summary", ["k1"], ["q1?"])
    t = ws.trends(ws.repo.project_row("ideas")["id"], 30)
    assert len(t["series"]) == 31 and sum(d["posts"] for d in t["series"]) >= 5
    d = ws.project_digest("ideas", 7)
    assert d["new_findings"][0]["title"] == "Buyers want a list" and "ship it" in d["overdue_actions"] and d["actions_created"] == ["ship it"]
    assert "## New posts per source" in ws.digest_markdown("ideas", 7)
    assert "error" in ws.project_digest("nope")
    md = ws.project_report_md("ideas")
    assert "# ideas" in md and "Some summary" in md and "Buyers want a list" in md and "make a list of human only shops" in md
    assert "someone" not in md  # no usernames in exports
    assert "does not exist" in ws.project_report_md("nope") or "no project" in ws.project_report_md("nope").lower()
    assert a["action_id"]


def test_promote_finding_to_idea(ws):
    f = ws.finding_add("ideas", "Buyers want a list", type="pain", evidence=[{"kind": "comment", "ref_id": "c1", "quote": "make a list"}])
    r = ws.finding_promote_to_idea(f["finding_id"])
    assert r["evidence_linked"] == 1 and ws.repo.get_finding(f["finding_id"])["idea_id"] == r["idea_id"]
    assert ws.finding_promote_to_idea(f["finding_id"])["note"] == "already linked"  # idempotent
    assert ws.repo.get_idea(r["idea_id"])["project_id"] == ws.repo.project_row("ideas")["id"]
    assert "error" in ws.finding_promote_to_idea(999)


def test_worth_acting_toggle_keeps_takeaway(ws):
    ws.save_insights("ideas", [{"kind": "post", "ref_id": "p0", "takeaway": "so what"}])
    assert ws.mark_worth_acting("ideas", [{"kind": "post", "ref_id": "p0"}, {"kind": "post", "ref_id": "ghost"}])["updated"] == 1
    ins = ws.repo.item_insights("post", "p0")[0]
    assert ins["worth_acting_on"] == 1 and ins["takeaway"] == "so what"
    ws.mark_worth_acting("ideas", [{"kind": "post", "ref_id": "p0"}], flag=False)
    assert ws.repo.item_insights("post", "p0")[0]["worth_acting_on"] == 0


def test_thread_stats_flags_op_dominated_threads(ws):
    with ws.repo.conn:
        ws.repo.conn.execute("UPDATE posts SET author='op1' WHERE id='p0'")
        ws.repo.conn.execute("INSERT INTO comments(id, post_id, author, body, created_utc) VALUES ('c2','p0','op1','me again',1797000600)")
    s = ws.repo.thread_stats("p0")
    assert s["n"] == 2 and s["by_op"] == 1 and s["op_share"] == 0.5
    assert ws.repo.thread_stats("p1") is None


# ------------------------------------------------------------------------------------ dashboard --
@pytest.fixture
def client(ws):
    ws.finding_add("ideas", "Buyers want a list", type="pain", confidence=0.7, tags=["etsy"],
                   evidence=[{"kind": "comment", "ref_id": "c1", "quote": "make a list of human only shops"}])
    ws.save_insights("ideas", [{"kind": "post", "ref_id": "p0", "takeaway": "so what", "tags": ["ai-slop"]}])
    ws.entity_add_mentions("ideas", [{"kind": "competitor", "name": "Cloudinary", "mentions": [{"kind": "post", "ref_id": "p0", "sentiment": "positive"}]}])
    ws.idea_upsert(title="Directory", project="ideas", demand_score=60, feasibility_score=70, maintenance_profile="A")
    c = TestClient(build_app(ws, {"testserver"}), base_url="http://testserver", follow_redirects=False)
    c.pid = ws.repo.project_row("ideas")["id"]
    c.svc = ws
    return c


def token(c):
    c.get("/")
    return c.cookies.get("harvest_csrf")


def test_phase_cd_pages_render(client):
    pid = client.pid
    for path in [f"/p/{pid}/ideas", f"/p/{pid}/trends", f"/p/{pid}/trends?days=30&digest=14", f"/p/{pid}/trends?days=abc", f"/p/{pid}/market",
                 f"/p/{pid}/report.md", f"/p/{pid}/digest.md?days=14", f"/p/{pid}/posts.csv", "/subreddits", "/subreddits?used=used&sort=signal&q=ets",
                 "/r/etsy", "/tags", "/tag/ai-slop", "/search?q=handmade", "/search?q=handmade&kind=comments", "/search?q=list&kind=findings",
                 f"/search?q=handmade&project={pid}&tag=ai-slop&sub=etsy&page=2", "/search?q=%22bad", "/post/p0"]:
        r = client.get(path)
        assert r.status_code == 200, (path, r.text[:300])
    for path in ["/tag/none", "/r/none"]:
        assert client.get(path).status_code == 404
    assert 'attachment; filename="ideas-report.md"' == client.get(f"/p/{pid}/report.md").headers["content-disposition"]
    assert "Cloudinary" in client.get(f"/p/{pid}/market").text and "Directory" in client.get(f"/p/{pid}/ideas").text


def test_csv_export_neutralises_spreadsheet_formulas(client):
    with client.svc.repo.conn:
        client.svc.repo.conn.execute("UPDATE posts SET title='=HYPERLINK(\"http://evil\",\"x\")' WHERE id='p1'")
    rows = list(csv.reader(io.StringIO(client.get(f"/p/{client.pid}/posts.csv").text)))
    assert rows[0][:3] == ["id", "subreddit", "title"]
    assert all(not r[2].startswith("=") for r in rows[1:]) and any(r[2].startswith("'=") for r in rows[1:])


def test_new_writes_need_csrf_and_work(client):
    pid, svc = client.pid, client.svc
    tok = token(client)
    for path, data in [(f"/p/{pid}/posts/bulk", {"ids": "p0", "do": "tag", "tag": "x"}), ("/tags/delete", {"name": "etsy"}),
                       (f"/p/{pid}/entity", {"kind": "tool", "name": "x"}), ("/finding/1/promote", {})]:
        assert client.post(path, data=data).status_code == 403  # no token
    r = client.post(f"/p/{pid}/posts/bulk", data={"csrf": tok, "ids": ["p0", "p1"], "do": "tag", "tag": "bulk-tag", "next": f"/p/{pid}/posts"})
    assert r.status_code == 303 and {t["name"] for t in svc.repo.item_tags("post", "p1")} == {"bulk-tag"}
    assert "m=nothing" in client.post(f"/p/{pid}/posts/bulk", data={"csrf": tok, "do": "tag", "tag": "x"}).headers["location"]
    client.post(f"/p/{pid}/posts/bulk", data={"csrf": tok, "ids": ["p0"], "do": "actionable"})
    assert svc.repo.item_insights("post", "p0")[0]["worth_acting_on"] == 1
    client.post("/post/p0/actionable", data={"csrf": tok, "project": str(pid), "flag": "0"})
    assert svc.repo.item_insights("post", "p0")[0]["worth_acting_on"] == 0
    assert "m=bad" in client.post(f"/p/{pid}/posts/bulk", data={"csrf": tok, "ids": ["p0"], "do": "weird"}).headers["location"]

    client.post(f"/p/{pid}/entity", data={"csrf": tok, "kind": "price", "name": "$9 per month", "next": f"/p/{pid}/market"})
    ent = next(e for e in svc.entity_list("ideas")["entities"] if e["name"] == "$9 per month")
    client.post(f"/entity/{ent['id']}/remove", data={"csrf": tok})
    assert all(e["name"] != "$9 per month" for e in svc.entity_list("ideas")["entities"])

    client.post("/tags/rename", data={"csrf": tok, "old": "bulk-tag", "new": "renamed"})
    assert any(t["name"] == "renamed" for t in svc.repo.tag_overview())
    client.post("/tags/delete", data={"csrf": tok, "name": "renamed"})
    assert all(t["name"] != "renamed" for t in svc.repo.tag_overview())

    client.post(f"/p/{pid}/edit", data={"csrf": tok, "goal": "new goal"})
    assert svc.repo.project_row(pid)["goal"] == "new goal"
    assert "m=bad" in client.post(f"/p/{pid}/edit", data={"csrf": tok, "goal": "x" * 700}).headers["location"]
    client.post(f"/p/{pid}/summary", data={"csrf": tok, "summary_md": "Hand written", "key_findings": "a\nb\n\n", "open_questions": "q"})
    s = svc.repo.latest_summary(pid)
    assert s["summary_md"] == "Hand written" and s["key_findings"] == ["a", "b"] and s["created_by"] == "dashboard"
    assert "m=bad" in client.post(f"/p/{pid}/summary", data={"csrf": tok, "summary_md": "  "}).headers["location"]


def test_finding_promote_idea_edit_and_subreddit_writes(client):
    svc, pid = client.svc, client.pid
    tok = token(client)
    fid = svc.repo.project_findings(pid)[0]["id"]
    r = client.post(f"/finding/{fid}/promote", data={"csrf": tok})
    assert r.status_code == 303 and r.headers["location"].startswith("/idea/")
    iid = int(r.headers["location"].split("/idea/")[1].split("?")[0])
    assert client.get(f"/idea/{iid}").status_code == 200
    client.post(f"/idea/{iid}/edit", data={"csrf": tok, "demand_score": "80", "feasibility_score": "60", "maintenance_profile": "B", "notes_md": "n"})
    idea = svc.repo.get_idea(iid)
    assert idea["demand_score"] == 80 and idea["maintenance_profile"] == "B" and idea["total_score"] > 0 and idea["notes_md"] == "n"
    assert "m=bad" in client.post(f"/idea/{iid}/edit", data={"csrf": tok, "demand_score": "lots"}).headers["location"]
    assert "m=bad" in client.post(f"/idea/{iid}/edit", data={"csrf": tok, "demand_score": "500"}).headers["location"]  # out of range refused

    svc.project_create("second")
    p2 = svc.repo.project_row("second")["id"]
    client.post("/r/etsy/add", data={"csrf": tok, "project": str(p2), "role": "candidate", "why": "also here"})
    assert {s["subreddit"] for s in svc.repo.project_sources(p2)} == {"etsy"}
    assert "m=bad" in client.post("/r/etsy/add", data={"csrf": tok, "project": "999"}).headers["location"]
    assert "m=bad" in client.post("/r/etsy/add", data={"csrf": tok, "project": str(p2), "role": "rejected"}).headers["location"]  # reason needed
    client.post("/r/etsy/watch", data={"csrf": tok})
    assert svc.repo.get_watch("etsy-30d")


def test_raw_mount_is_not_framable(client):
    async def fake_datasette(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/html")]})
        await send({"type": "http.response.body", "body": b"<script>inline()</script>"})

    c = TestClient(build_app(client.svc, {"testserver"}, datasette_app=fake_datasette), base_url="http://testserver")
    r = c.get("/raw/harvest")
    assert r.headers["x-frame-options"] == "DENY" and r.headers["content-security-policy"] == "frame-ancestors 'none'"
    assert "default-src 'none'" in c.get("/").headers["content-security-policy"]
