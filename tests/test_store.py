import json

import pytest

from harvest.normalize import flatten_comment_tree, normalize_comment, normalize_post
from harvest.store.fts import to_match_query
from harvest.store.repo import QueryRejected
from tests.conftest import load


def posts():
    return [normalize_post(r) for r in load("arctic_posts_search.json")["data"]]


def test_normalize_post_and_removed_flag():
    p = normalize_post({"id": "abc", "subreddit": "SideProject", "title": "t", "selftext": "[removed]", "created_utc": 5})
    assert p["subreddit_lc"] == "sideproject" and p["is_removed"] == 1


def test_flatten_nested_tree_fixture():
    nodes = load("arctic_comments_tree_nested.json")["data"]
    flat, more = flatten_comment_tree(nodes, "1xktedk")
    assert len(flat) == 37 and more == 0
    assert {c["depth"] for c in flat} >= {0, 1, 2}
    assert all(c["post_id"] == "1xktedk" for c in flat)


def test_upsert_is_idempotent_and_keeps_text_once_removed(repo):
    p = normalize_post({"id": "x1", "subreddit": "A", "title": "hello world", "selftext": "real body", "created_utc": 10})
    repo.upsert_posts([p], "arctic", 100)
    repo.upsert_posts([p], "arctic", 200)
    assert repo.count_posts() == 1
    gone = normalize_post({"id": "x1", "subreddit": "A", "title": "hello world", "selftext": "[removed]", "created_utc": 10})
    repo.upsert_posts([gone], "arctic", 300)
    row = repo.get_post("x1")
    assert row["selftext"] == "real body" and row["is_removed"] == 1  # we keep what we had, and flag the removal


def test_fts_search_posts_and_comments(repo):
    repo.upsert_posts(posts(), "arctic")
    title = posts()[0]["title"].split()[0]
    assert repo.query_posts(text=title)
    flat, _ = flatten_comment_tree(load("arctic_comments_tree_nested.json")["data"], "1xktedk")
    repo.upsert_comments(flat, "arctic")
    word = flat[0]["body"].split()[0]
    assert repo.search_comments(word)


def test_fts_query_sanitizer_blocks_syntax_errors(repo):
    assert to_match_query('foo AND bar* "exact phrase" NEAR(x)') == '"exact phrase" "foo" "bar" "x"'
    repo.upsert_posts(posts(), "arctic")
    repo.query_posts(text='")(*&^ OR "')  # must not raise


def test_coverage_gaps_trust_rules(repo):
    day = 86400
    now = 100 * day
    repo.add_coverage("s", 10 * day, 20 * day, "arctic", 5, now=now - 1 * day)   # old window fetched long after it ended
    assert repo.gaps("s", 10 * day, 20 * day, now, max_age_s=3600, lag_s=3 * day) == []
    repo.add_coverage("s", 95 * day, 99 * day, "arctic", 5, now=now - 10 * 3600)  # recent window, stale fetch (10h)
    assert repo.gaps("s", 95 * day, 99 * day, now, max_age_s=3600, lag_s=3 * day) == [(95 * day, 99 * day)]
    assert repo.gaps("s", 95 * day, 99 * day, now, max_age_s=24 * 3600, lag_s=3 * day) == []
    g = repo.gaps("s", 5 * day, 25 * day, now, 3600, 3 * day)
    assert g == [(5 * day, 10 * day - 1), (20 * day + 1, 25 * day)]


@pytest.mark.parametrize("sql", [
    "DROP TABLE posts",
    "DELETE FROM posts",
    "SELECT 1; DROP TABLE posts",
    "ATTACH DATABASE '/tmp/x.db' AS x",
    "PRAGMA writable_schema = ON",
    "WITH x AS (SELECT 1) DELETE FROM posts",
    "SELECT load_extension('x')",
    "INSERT INTO posts(id) VALUES ('z')",
])
def test_readonly_query_rejects_writes_and_escapes(repo, sql):
    repo.upsert_posts(posts(), "arctic")
    with pytest.raises(QueryRejected):
        repo.readonly_query(sql)
    assert repo.count_posts() == 3


def test_readonly_query_allows_select_and_caps_rows(repo):
    repo.upsert_posts(posts(), "arctic")
    r = repo.readonly_query("SELECT id, title FROM posts ORDER BY id", max_rows=2)
    assert len(r["rows"]) == 2 and r["truncated"] and r["columns"] == ["id", "title"]
    r = repo.readonly_query("SELECT count(*) FROM posts_fts WHERE posts_fts MATCH 'the'")
    assert r["rows"]


def test_projects_notes_roundtrip(repo):
    repo.upsert_posts(posts(), "arctic")
    pid = posts()[0]["id"]
    repo.create_project("ideas", "what hurts?")
    assert repo.add_project_items("ideas", [{"kind": "post", "ref_id": pid, "relevance": 4, "tags": ["pain"], "note": "x"}]) == 1
    repo.add_note("ideas", "Finding", "body")
    d = repo.project_detail("ideas")
    assert d["items"][0]["title"] and d["notes"][0]["title"] == "Finding"
