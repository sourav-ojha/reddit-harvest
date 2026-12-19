"""Dashboard v2: every route renders, writes need a CSRF token, Host header is guarded, Reddit text is escaped."""
import re

import pytest
from starlette.testclient import TestClient

from harvest.web.app import build_app

from tests.test_workspace import seed


@pytest.fixture
def client(svc):
    seed(svc.repo)
    p = svc.project_create("ideas", goal="find ideas")
    svc.project_add_subreddits("ideas", [{"name": "etsy", "role": "core", "why": "signal"},
                                         {"name": "dead", "role": "rejected", "why": "promo"}])
    svc.finding_add("ideas", "Buyers want a list", type="pain", confidence=0.7, tags=["etsy"],
                    evidence=[{"kind": "comment", "ref_id": "c1", "quote": "make a list of human only shops"}])
    svc.action_add("ideas", "verify shops", due="2020-01-01")
    svc.project_set_summary("ideas", "**Hello** <script>alert(1)</script> [x](javascript:alert(1))", ["k"], ["q?"])
    svc.save_insights("ideas", [{"kind": "post", "ref_id": "p0", "takeaway": "so what", "tags": ["ai-slop"]}])
    app = build_app(svc, {"testserver"})
    c = TestClient(app, base_url="http://testserver", follow_redirects=False)
    c.pid = p["id"]
    c.svc = svc
    return c


def csrf(c):
    c.get("/")
    return c.cookies.get("harvest_csrf")


def test_all_pages_render(client):
    pid = client.pid
    for path in ["/", f"/p/{pid}", f"/p/{pid}/sources", f"/p/{pid}/posts", f"/p/{pid}/posts?label=unreviewed&sort=comments",
                 f"/p/{pid}/posts?tag=ai-slop", f"/p/{pid}/findings", f"/p/{pid}/findings?status=new", f"/p/{pid}/actions",
                 f"/p/{pid}/log", "/post/p0", "/subreddits", "/search?q=handmade", "/search?q=list&kind=comments", "/sync"]:
        r = client.get(path)
        assert r.status_code == 200, (path, r.text[:300])
    assert client.get("/p/999").status_code == 404 and client.get("/post/nope").status_code == 404
    assert client.get("/idea/999").status_code == 404


def test_bad_search_syntax_is_not_a_500(client):
    assert client.get(f"/p/{client.pid}/posts?q=%22unbalanced").status_code == 200
    assert client.get("/search?q=%22unbalanced").status_code == 200


def test_markdown_is_sanitised_and_reddit_text_escaped(client):
    from harvest.web.format import md

    h = str(md("**Hello** <script>alert(1)</script> [x](javascript:alert(1)) [ok](https://example.com) ![i](http://x/y.png)"))
    assert "<script" not in h and "<img" not in h and 'href="javascript' not in h.lower() and "<strong>Hello</strong>" in h
    assert 'href="https://example.com" rel="noopener noreferrer nofollow" target="_blank"' in h  # valid links still work
    html = client.get(f"/p/{client.pid}").text
    assert "<script>alert" not in html and 'href="javascript' not in html.lower() and "<strong>Hello</strong>" in html
    with client.svc.repo.conn:
        client.svc.repo.conn.execute("UPDATE posts SET title='<img src=x onerror=alert(1)>', selftext='<script>x()</script>' WHERE id='p0'")
        client.svc.repo.conn.execute("UPDATE comments SET body='<b onmouseover=1>hi</b>' WHERE id='c1'")
    page = client.get("/post/p0").text
    assert "<img src=x" not in page and "<script>x()" not in page and "&lt;img src=x" in page
    assert "<b onmouseover" not in page


def test_security_headers_and_cookie(client):
    r = client.get("/")
    assert "default-src 'none'" in r.headers["content-security-policy"] and "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
    ck = r.headers["set-cookie"].lower()
    assert "httponly" in ck and "samesite=strict" in ck


def test_host_header_guard(client):
    assert client.get("/", headers={"host": "evil.example"}).status_code == 400
    assert client.get("/", headers={"host": "testserver"}).status_code == 200


def test_post_requires_csrf(client):
    pid = client.pid
    assert client.post(f"/p/{pid}/status", data={"status": "paused"}).status_code == 403          # no cookie, no token
    tok = csrf(client)
    assert client.post(f"/p/{pid}/status", data={"status": "paused"}).status_code == 403          # cookie but no form token
    assert client.post(f"/p/{pid}/status", data={"status": "paused", "csrf": "wrong"}).status_code == 403
    assert client.svc.repo.project_row(pid)["status"] == "active"
    r = client.post(f"/p/{pid}/status", data={"status": "paused", "csrf": tok})
    assert r.status_code == 303 and client.svc.repo.project_row(pid)["status"] == "paused"
    # a cross-site origin is refused even with a valid token
    r = client.post(f"/p/{pid}/status", data={"status": "done", "csrf": tok}, headers={"origin": "http://evil.example"})
    assert r.status_code == 403 and client.svc.repo.project_row(pid)["status"] == "paused"


def test_redirect_target_cannot_leave_the_site(client):
    tok = csrf(client)
    for nxt in ("//evil.example", "https://evil.example", "/\\evil.example"):
        r = client.post(f"/p/{client.pid}/status", data={"status": "active", "csrf": tok, "next": nxt})
        assert r.status_code == 303 and r.headers["location"].startswith(f"/p/{client.pid}"), nxt


def test_write_actions(client):
    pid, tok, svc = client.pid, csrf(client), client.svc

    def post(path, **data):
        return client.post(path, data={"csrf": tok, **data})

    assert post(f"/p/{pid}/source", name="r/Excel", role="candidate", why="qa").status_code == 303
    assert "excel" in {s["subreddit"] for s in svc.project_sources("ideas")["sources"]}
    assert "m=bad" in post(f"/p/{pid}/source", name="x", role="rejected").headers["location"]       # rejected needs a reason
    assert post(f"/p/{pid}/source/watch", name="etsy").status_code == 303 and svc.repo.get_watch("etsy-30d")
    assert post(f"/p/{pid}/source/sync", watch="etsy-30d").status_code == 303
    assert post(f"/p/{pid}/source/remove", name="excel").status_code == 303
    assert svc.repo.pending_requests(["sync"])[0]["created_by"] == "dashboard"

    post(f"/p/{pid}/action", title="new one", owner="claude", priority="1", due="2027-02-01")
    aid = [a for a in svc.repo.project_actions(pid, None) if a["title"] == "new one"][0]["id"]
    post(f"/action/{aid}/status", status="done")
    assert svc.repo.get_action(aid)["status"] == "done"

    fid = svc.repo.project_findings(pid)[0]["id"]
    post(f"/finding/{fid}/status", status="confirmed")
    assert svc.repo.get_finding(fid)["status"] == "confirmed"

    post("/post/p1/tag", tag="Ai Slop, buyer-demand", project=str(pid))
    assert {t["name"] for t in svc.repo.item_tags("post", "p1")} == {"ai", "slop", "buyer-demand"}
    post("/post/p1/untag", tag="ai")
    assert "ai" not in {t["name"] for t in svc.repo.item_tags("post", "p1")}
    post("/post/p1/fetch-comments")
    assert svc.repo.pending_requests(["fetch_comments"])[0]["payload"] == {"post_id": "p1"}

    post(f"/p/{pid}/ask", ask="review unreviewed posts")
    assert svc.repo.pending_requests(["other"])[0]["payload"]["ask"] == "review unreviewed posts"
    assert "m=bad" in post(f"/p/{pid}/ask", ask="  ").headers["location"]

    r = post("/projects/new", name="second", goal="g")
    assert r.status_code == 303 and svc.repo.project_row("second")["goal"] == "g"
    assert "m=bad" in post("/projects/new", name="").headers["location"]

    idea = svc.idea_upsert(title="i", project="ideas")["idea_id"]
    post(f"/idea/{idea}/status", status="validating")
    assert svc.repo.get_idea(idea)["status"] == "validating"
    assert client.get(f"/idea/{idea}").status_code == 200
    assert "overdue" in client.get("/").text  # the overdue action shows in "needs attention"


def test_raw_sql_mount_is_optional(svc):
    app = build_app(svc, {"testserver"}, datasette_app=None)
    r = TestClient(app, base_url="http://testserver").get("/")
    assert r.status_code == 200 and "Raw SQL" not in r.text


def test_raw_mount_is_not_framable(svc):
    """Datasette's write queries live under /raw: it must carry anti-framing headers even though its CSP is relaxed."""
    async def fake_datasette(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/html")]})
        await send({"type": "http.response.body", "body": b"<script>inline()</script>"})

    c = TestClient(build_app(svc, {"testserver"}, datasette_app=fake_datasette), base_url="http://testserver")
    r = c.get("/raw/harvest")
    assert r.headers["x-frame-options"] == "DENY" and r.headers["content-security-policy"] == "frame-ancestors 'none'"
    assert "script-src" not in r.headers["content-security-policy"]  # inline scripts still allowed there
    assert "default-src 'none'" in c.get("/").headers["content-security-policy"]
    assert "frame-ancestors" in c.get("/rawish").headers["content-security-policy"]  # prefix match is exact, not a substring
