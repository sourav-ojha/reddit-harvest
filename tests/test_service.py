import httpx
import pytest

from harvest.core.models import Status
from tests.conftest import BLOCK_PAGE, json_resp, load


def is_(path):
    return lambda r: r.url.path.endswith(path)


def test_search_is_local_first_second_call_makes_no_requests(svc, web):
    web.on(is_("/posts/search"), json_resp(load("arctic_posts_search.json")))
    a = svc.search_posts(subreddit="SideProject", after="2026-12-10", before="2026-12-18")
    assert a["count"] == 3 and a["provenance"]["requests_made"] == 1 and a["provenance"]["sources_used"] == ["arctic"]
    n = web.count("/posts/search")
    b = svc.search_posts(subreddit="sideproject", after="2026-12-10", before="2026-12-18")
    assert b["count"] == 3 and b["provenance"]["requests_made"] == 0 and web.count("/posts/search") == n


def test_text_query_uses_local_fts_when_window_is_stored(svc, web):
    web.on(is_("/posts/search"), json_resp(load("arctic_posts_search.json")))
    svc.search_posts(subreddit="SideProject", after="2026-12-10", before="2026-12-18")
    n = web.count("/posts/search")
    word = load("arctic_posts_search.json")["data"][0]["title"].split()[0]
    r = svc.search_posts(subreddit="SideProject", query=word, after="2026-12-10", before="2026-12-18")
    assert r["count"] >= 1 and web.count("/posts/search") == n


def test_archive_rejecting_text_query_falls_back_to_fetch_then_local_fts(svc, web):
    def handler(req):
        if "query" in req.url.params:
            return httpx.Response(422, json={"data": None, "error": "Timeout. Maybe slow down a bit"})
        return json_resp(load("arctic_posts_search.json"))

    web.on(is_("/posts/search"), handler)
    word = load("arctic_posts_search.json")["data"][0]["title"].split()[0]
    r = svc.search_posts(subreddit="SideProject", query=word, after="2026-12-10", before="2026-12-18")
    assert r["count"] >= 1
    assert any("rejected the full-text query" in n for n in r["provenance"]["notes"])


def test_wall_is_reported_loudly_not_as_empty_success(svc, web):
    web.on(is_("/posts/search"), httpx.Response(403, text=BLOCK_PAGE, headers={"content-type": "text/html"}))
    r = svc.search_posts(subreddit="SideProject", after="2026-12-10", before="2026-12-18")
    assert r["count"] == 0
    assert r["provenance"]["status"] == "partial" and r["provenance"]["errors"]
    assert "blocked" in r["provenance"]["errors"][0]


def test_breaker_opens_after_repeated_walls_and_skips_source(svc, web):
    web.on(is_("/posts/search"), httpx.Response(403, text=BLOCK_PAGE, headers={"content-type": "text/html"}))
    for i in range(3):
        svc.search_posts(subreddit=f"sub{i}", after="2026-12-10", before="2026-12-18")
    assert web.count("/posts/search") == 2  # third call never hits the network
    health = svc.repo.get_health("arctic:posts_search")
    assert health["state"] == "open"


def test_pullpush_never_answers_for_recent_windows_but_does_for_old_ones(svc, web):
    web.on(is_("/posts/search"), httpx.Response(500, text="boom"))
    pp = {"data": [{**load("arctic_posts_search.json")["data"][0], "created_utc": 1700000000}]}
    web.on(is_("/submission/"), json_resp(pp))
    recent = svc.search_posts(subreddit="SideProject", after="2026-12-10", before="2026-12-18")
    assert recent["count"] == 0 and web.count("/submission/") == 0
    old = svc.search_posts(subreddit="SideProject", after="2023-11-01", before="2023-12-01")
    assert old["provenance"]["sources_used"] == ["pullpush"] and old["count"] == 1


def test_fetch_comments_stores_tree_and_caches(svc, web):
    posts = load("arctic_posts_search.json")
    post = {**posts["data"][0], "id": "1xktedk", "num_comments": 46, "created_utc": 1793000000}
    web.on(is_("/posts/ids"), json_resp({"data": [post]}))
    web.on(is_("/comments/tree"), json_resp(load("arctic_comments_tree_nested.json")))
    r = svc.fetch_comments("1xktedk")
    assert r["comments_stored"] == 37 and r["completeness"] == pytest.approx(0.8, abs=0.01) and not r["from_cache"]
    again = svc.fetch_comments("t3_1xktedk")
    assert again["from_cache"] and web.count("/comments/tree") == 1
    forced = svc.fetch_comments("1xktedk", force=True)
    assert not forced["from_cache"] and web.count("/comments/tree") == 2
    got = svc.get_post("1xktedk", comments=3)
    assert len(got["top_comments"]) == 3 and got["comments_fetched"]


def test_fetch_comments_for_fresh_post_warns_incomplete(svc, web):
    post = {**load("arctic_posts_search.json")["data"][0], "created_utc": int(svc.now[0]) - 3600}
    web.on(is_("/posts/ids"), json_resp({"data": [post]}))
    web.on(is_("/comments/tree"), json_resp({"data": []}))
    r = svc.fetch_comments(post["id"])
    assert any("newer than the archive lag" in n for n in r["notes"])


def test_budget_limits_requests_and_reports_partial(svc, web):
    full_page = {"data": [{**load("arctic_posts_search.json")["data"][0], "id": f"p{i}", "created_utc": 1797500000 - i} for i in range(100)]}
    web.on(is_("/posts/search"), lambda r: json_resp({"data": [{**d, "id": d["id"] + str(len(web.calls))} for d in full_page["data"]]}))
    r = svc.search_posts(subreddit="SideProject", after="2026-12-01", before="2026-12-18", max_requests=2)
    assert r["provenance"]["requests_made"] == 2 and r["provenance"]["status"] == "partial"
    assert web.count("/posts/search") == 2


def test_query_local_rejects_writes_through_service(svc):
    assert "error" in svc.query_local("DROP TABLE posts")
    assert svc.query_local("select count(*) from posts")["rows"] == [[0]]


def test_find_subreddits_validates_and_reports_activity(svc, web):
    web.on(is_("/subreddits/search"), json_resp(load("arctic_subreddits_search.json")))
    web.on(is_("/posts/search"), json_resp(load("arctic_posts_search.json")))
    r = svc.find_subreddits(names=["microsaas", "doesnotexist_zzz"])
    found = {x["query"]: x for x in r["results"]}
    assert found["microsaas"]["found"] and found["microsaas"]["subscribers"] > 1000 and found["microsaas"]["last_post"]
    assert not found["doesnotexist_zzz"]["found"]
