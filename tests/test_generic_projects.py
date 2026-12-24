"""v3 (A1-A3): a project owns its method (taxonomy + method_md), stats are scoped by taxonomy, and a taxonomy owns its
pre-filter and scoring. Acceptance: a second project with a different objective and taxonomy runs with no code change."""
import sqlite3

import pytest
from starlette.testclient import TestClient

from harvest import classify
from harvest.store import db
from harvest.web.app import build_app

TOOL_SCHEMA = {
    "positive_field": "is_relevant",
    "required_if_positive": ["topic", "sentiment"],
    "fields": {
        "is_relevant": {"type": "bool"},
        "topic": {"type": "enum", "values": ["launch", "adoption", "complaint", "other"]},
        "sentiment": {"type": "enum", "values": ["positive", "neutral", "negative"]},
    },
}


def seed(repo):
    rows = [
        ("a1", "Etsy", "etsy", "Looking for non AI artists", "I wish there was a tool for this", 5, 3, 1797000000),
        ("a2", "Etsy", "etsy", "Show HN: I launched a shop checker", "we just launched it, check out my tool", 9, 4, 1797000100),
        ("a3", "Etsy", "etsy", "Random photo of my cat", "no problem here", 1, 0, 1797000200),
        ("b1", "devtools", "devtools", "Bun 2.0 released", "adoption is rising", 50, 20, 1797000300),
    ]
    with repo.conn:
        repo.conn.executemany(
            "INSERT INTO posts(id, subreddit, subreddit_lc, title, selftext, permalink, score, num_comments, created_utc, is_removed) "
            "VALUES (?,?,?,?,?,'/r/x/comments/'||?||'/t/',?,?,?,0)",
            [(i, s, sl, t, b, i, sc, nc, ts) for i, s, sl, t, b, sc, nc, ts in rows])


@pytest.fixture
def two(svc):
    seed(svc.repo)
    assert svc.define_taxonomy("tool_signal", "Label tooling news and adoption.", TOOL_SCHEMA)["created"]
    svc.project_create("ideas", goal="find micro-app ideas")                         # legacy default: pain_point
    svc.project_create("dev-tools", goal="track tooling adoption", default_taxonomy="tool_signal",
                       method_md="Read launches and complaints; label topic + sentiment.")
    svc.project_add_subreddits("ideas", [{"name": "etsy", "role": "core", "why": "w"}])
    svc.project_add_subreddits("dev-tools", [{"name": "devtools", "role": "core", "why": "w"},
                                             {"name": "etsy", "role": "candidate", "why": "shared sub"}])
    return svc


# ------------------------------------------------------------------------------------------ A1 --
def test_migration_005_backfills_and_is_idempotent(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    files = [f for f in db._migration_files() if f[0] <= 4]
    conn.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at INTEGER)")
    for v, _, sql in files:
        conn.executescript(sql)
        conn.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (?, 0)", (v,))
    conn.execute("INSERT INTO projects(name, created_at) VALUES ('old', 1)")
    conn.commit()
    assert db.migrate(conn)[0] == 5          # 005 applies first; later migrations (006 eval harness) follow
    r = conn.execute("SELECT default_taxonomy, method_md FROM projects WHERE name='old'").fetchone()
    assert r["default_taxonomy"] == "pain_point" and r["method_md"] is None
    assert db.migrate(conn) == []


def test_project_taxonomy_validation_and_brief(two):
    assert "error" in two.project_create("x", default_taxonomy="nope")
    assert "error" in two.project_update("ideas", default_taxonomy="nope")
    m = two.project_brief("dev-tools")["method"]
    assert m["taxonomy"]["name"] == "tool_signal" and m["taxonomy"]["positive_field"] == "is_relevant"
    assert "label topic" in m["method_md"]
    assert two.project_brief("ideas")["method"]["taxonomy"]["name"] == "pain_point"
    assert "legacy default" in two.project_create("third")["note"]            # bare create keeps working, says so
    two.project_update("third", default_taxonomy="")                             # explicit clear
    b = two.project_brief("third")
    assert b["method"]["taxonomy"] is None and any("No taxonomy set" in s for s in b["next_steps"])


def test_resolver_project_taxonomy_and_fallback(two):
    r = two.get_unclassified(project="dev-tools")
    assert r["taxonomy"]["name"] == "tool_signal" and "taxonomy_note" not in r
    r = two.get_unclassified()                                                    # compat fallback, with a note
    assert r["taxonomy"]["name"] == "pain_point" and "defaulted" in r["taxonomy_note"]
    assert "error" in two.get_unclassified(project="nope")
    two.project_create("blank", default_taxonomy="tool_signal")
    two.project_update("blank", default_taxonomy="")
    assert "no default_taxonomy" in two.get_unclassified(project="blank")["error"]
    assert two.get_unclassified(taxonomy="tool_signal", project="ideas")["taxonomy"]["name"] == "tool_signal"  # explicit wins


# ------------------------------------------------------------------------------------------ A3 --
def test_pain_point_prefilter_unchanged(two):
    cfg = classify.resolve_prefilter(two.repo.get_taxonomy("pain_point")["schema"])
    assert cfg == {"mode": "signals", "skip_noise": True, "phrases": classify.BUILTIN_PAIN_PHRASES}
    r = two.get_unclassified(project="ideas", subreddit="etsy")
    ids = {i["id"] for i in r["items"]}
    assert ids == {"a1"} and r["prefilter_used"] == {"mode": "signals", "skip_noise": True}   # promo + no-signal filtered
    assert r["filtered_out"]["noise_solicitation_or_promo"] == 1 and r["filtered_out"]["no_signal"] == 1
    assert two.get_unclassified(project="ideas", subreddit="etsy", prefilter="none", skip_noise=False)["prefilter_used"]["mode"] == "none"


def test_other_taxonomy_sees_every_post_and_writes_no_skips(two):
    r = two.get_unclassified(project="dev-tools", subreddit="etsy", auto_skip=True)
    assert {i["id"] for i in r["items"]} == {"a1", "a2", "a3"}                    # "Show HN"/launch posts are kept
    assert r["prefilter_used"] == {"mode": "none", "skip_noise": False}
    assert two.repo.conn.execute("SELECT COUNT(*) FROM classifications WHERE classified_by='prefilter'").fetchone()[0] == 0


def test_custom_phrases_and_validation(two):
    schema = {**TOOL_SCHEMA, "prefilter": {"mode": "signals", "skip_noise": False, "phrases": ["released", "adoption"]}}
    assert two.define_taxonomy("tool_signal", "v2", schema)["version"] == 2
    two.project_update("dev-tools", default_taxonomy="tool_signal")
    r = two.get_unclassified(project="dev-tools")
    assert {i["id"] for i in r["items"]} == {"b1"} and r["items"][0]["signals"] == ["released", "adoption"]
    for bad in ({"mode": "wild"}, {"mode": "signals"}, {"mode": "none", "phrases": []}, {"mode": "none", "phrases": [3]}):
        assert "problems" in two.define_taxonomy("bad", "r", {**TOOL_SCHEMA, "prefilter": bad})
    assert "problems" in two.define_taxonomy("bad", "r", {**TOOL_SCHEMA, "scoring": "mystery"})
    # explicit 'signals' on a taxonomy that defines no phrases degrades to none, with a note
    two.define_taxonomy("plain", "r", TOOL_SCHEMA)
    r = two.get_unclassified(taxonomy="plain", prefilter="signals")
    assert r["prefilter_used"]["mode"] == "none" and "no prefilter phrases" in r["prefilter_note"] and r["items"]


def test_scoring_follows_schema_not_name(two):
    two.save_classifications("tool_signal", [{"item_id": "b1", "labels": {"is_relevant": True, "topic": "launch", "sentiment": "positive"}}])
    c = two.repo.conn.execute("SELECT score FROM classifications WHERE item_id='b1'").fetchone()
    assert c["score"] is None                                                     # no `scoring` key: Claude supplies scores
    two.save_classifications("tool_signal", [{"item_id": "b1", "labels": {"is_relevant": True, "topic": "launch", "sentiment": "positive"},
                                              "score": 70}])
    assert two.repo.conn.execute("SELECT score FROM classifications WHERE item_id='b1'").fetchone()["score"] == 70
    two.save_classifications("pain_point", [{"item_id": "a1", "labels": {
        "is_pain_point": True, "pain_summary": "s", "persona": "p", "domain": "ecommerce", "intensity": 4,
        "solution_type": "client_side_web", "maintenance_profile": "A", "confidence": 0.8}}])
    assert two.repo.conn.execute("SELECT score FROM classifications WHERE item_id='a1'").fetchone()["score"] > 0


def test_pain_point_upgrade_in_place_without_version_bump(two):
    cur = two.repo.get_taxonomy("pain_point")
    legacy = {k: v for k, v in cur["schema"].items() if k not in ("prefilter", "scoring")}
    two.repo.update_taxonomy(cur["id"], cur["rubric_md"], legacy)
    two.ensure_default_taxonomies()
    new = two.repo.get_taxonomy("pain_point")
    assert new["version"] == cur["version"] and new["schema"]["scoring"] == "pain_point_v1" and new["schema"]["prefilter"]["mode"] == "signals"


# ------------------------------------------------------------------------------------------ A2 --
def label(svc, tax, item, positive, project=None):
    labels = ({"is_pain_point": positive, **({"pain_summary": "s", "persona": "p", "domain": "ecommerce", "intensity": 3,
                                              "solution_type": "other", "maintenance_profile": "B", "confidence": 0.5} if positive else {})}
              if tax == "pain_point" else
              {"is_relevant": positive, **({"topic": "launch", "sentiment": "neutral"} if positive else {})})
    r = svc.save_classifications(tax, [{"item_id": item, "labels": labels, "score": 50 if positive else 0}])
    assert r["saved"] == 1, r


def test_stats_are_independent_per_taxonomy(two):
    label(two, "pain_point", "a1", True)
    label(two, "pain_point", "a3", False)
    label(two, "tool_signal", "a1", False)            # same post, other method
    label(two, "tool_signal", "a2", True)
    label(two, "tool_signal", "b1", True)
    ideas = two.repo.project_counts(two.repo.project_row("ideas")["id"])
    dev = two.repo.project_counts(two.repo.project_row("dev-tools")["id"])
    assert (ideas["reviewed"], ideas["positives"]) == (2, 1)                        # pain_point only
    assert (dev["reviewed"], dev["positives"]) == (3, 2)                            # tool_signal only, includes shared etsy post a2
    assert ideas["unreviewed"] == 1 and dev["unreviewed"] == 1                      # a2 / a3 minus labelled ones, per taxonomy
    src = {s["subreddit"]: s for s in two.repo.project_sources(two.repo.project_row("dev-tools")["id"])}
    assert (src["devtools"]["reviewed"], src["devtools"]["positives"]) == (1, 1)
    assert (src["etsy"]["reviewed"], src["etsy"]["positives"]) == (2, 1)
    isrc = {s["subreddit"]: s for s in two.repo.project_sources(two.repo.project_row("ideas")["id"])}
    assert (isrc["etsy"]["reviewed"], isrc["etsy"]["positives"]) == (2, 1)


def test_backlog_matches_get_unclassified(two):
    for proj, sub in (("ideas", "etsy"), ("dev-tools", "etsy"), ("dev-tools", "devtools")):
        tid = two.repo.project_taxonomy(two.repo.project_row(proj)["id"])["id"]
        total = two.get_unclassified(project=proj, subreddit=sub, prefilter="none", skip_noise=False)["unclassified_total"]
        assert two.repo.subreddit_backlog([sub], tid).get(sub, 0) == total
    assert two.repo.subreddit_backlog(["etsy"], None) == {}


def test_trends_digest_export_use_project_taxonomy(two):
    label(two, "pain_point", "a1", True)
    label(two, "tool_signal", "b1", True)
    pid_i, pid_d = two.repo.project_row("ideas")["id"], two.repo.project_row("dev-tools")["id"]
    tr = lambda p: two.repo.daily_counts(["etsy", "devtools"], 0, 2 * 10**9, two.repo._tid(p))
    assert sum(r["positives"] or 0 for r in tr(pid_i)) == 1 and sum(r["positives"] or 0 for r in tr(pid_d)) == 1
    top = lambda p: {r["id"] for r in two.repo.digest_posts(["etsy", "devtools"], 0, 2 * 10**9, tid=two.repo._tid(p))["top"] if r["pain_score"] is not None}
    assert top(pid_i) == {"a1"} and top(pid_d) == {"b1"}
    ex = {r["id"]: r["pain_score"] for r in two.repo.export_posts(pid_d)}
    assert ex["b1"] == 50 and ex["a1"] is None
    d = two.project_digest("dev-tools")
    assert "error" not in d and d["per_source"]
    assert "error" not in two.trends(pid_d) if hasattr(two, "trends") else True


def test_taxonomy_without_positive_field_does_not_break(two):
    schema = {"fields": {"note": {"type": "str", "max": 50}}}
    two.define_taxonomy("notes_only", "free text", schema)
    two.project_create("misc", default_taxonomy="notes_only")
    two.project_add_subreddits("misc", [{"name": "etsy", "role": "core", "why": "w"}])
    two.save_classifications("notes_only", [{"item_id": "a1", "labels": {"note": "hi"}}])
    pid = two.repo.project_row("misc")["id"]
    c = two.repo.project_counts(pid)
    assert c["reviewed"] == 1 and c["positives"] == 0
    s = two.repo.project_sources(pid)[0]
    assert s["reviewed"] == 1 and s["signal_rate"] == 0


@pytest.fixture
def client(two):
    label(two, "pain_point", "a1", True)
    label(two, "tool_signal", "b1", True)
    c = TestClient(build_app(two, {"testserver"}), base_url="http://testserver", follow_redirects=False)
    c.svc = two
    return c


def test_dashboard_pages_and_method_form(client):
    svc = client.svc
    pid = svc.repo.project_row("dev-tools")["id"]
    for path in [f"/p/{pid}", f"/p/{pid}/sources", f"/p/{pid}/posts", f"/p/{pid}/trends", f"/p/{pid}/report.md",
                 f"/p/{pid}/posts.csv", "/subreddits", "/subreddits?taxonomy=tool_signal", "/subreddits?taxonomy=pain_point&sort=signal",
                 "/subreddits?taxonomy=nope", "/r/etsy", "/r/etsy?taxonomy=pain_point", "/r/devtools?taxonomy=tool_signal"]:
        r = client.get(path)
        assert r.status_code == 200, (path, r.text[:300])
    assert "tool_signal" in client.get(f"/p/{pid}").text and "Method: how is this project researched" in client.get(f"/p/{pid}").text
    # global pages: positives hidden without a taxonomy, counted with one
    any_ = {r["name"]: r for r in svc.repo.subreddit_list()}
    assert any_["etsy"]["positives"] is None and any_["etsy"]["reviewed"] == 1
    pain = {r["name"]: r for r in svc.repo.subreddit_list(svc.repo.get_taxonomy("pain_point")["id"])}
    assert pain["etsy"]["positives"] == 1 and pain["devtools"]["positives"] == 0
    # edit form
    client.get("/")
    tok = client.cookies.get("harvest_csrf")
    r = client.post(f"/p/{pid}/edit", data={"csrf": tok, "goal": "new goal", "default_taxonomy": "pain_point", "method_md": "m2", "next": f"/p/{pid}"},
                    headers={"Origin": "http://testserver"})
    assert r.status_code in (302, 303), r.text[:200]
    p = svc.repo.project_row(pid)
    assert p["default_taxonomy"] == "pain_point" and p["method_md"] == "m2" and p["goal"] == "new goal"
    r = client.post(f"/p/{pid}/edit", data={"csrf": tok, "goal": "g", "default_taxonomy": "bogus", "next": f"/p/{pid}"},
                    headers={"Origin": "http://testserver"})
    assert svc.repo.project_row(pid)["default_taxonomy"] == "pain_point" and "m=bad" in r.headers["location"]


# ------------------------------------------------------------------ acceptance-test follow-ups --
def test_project_batch_is_limited_to_the_project_sources(two):
    ids = {i["id"] for i in two.get_unclassified(project="ideas", prefilter="none", skip_noise=False, limit=50)["items"]}
    assert ids == {"a1", "a2", "a3"}                                               # etsy only; devtools post b1 excluded
    r = two.get_unclassified(project="dev-tools", limit=50)
    assert {i["id"] for i in r["items"]} == {"a1", "a2", "a3", "b1"} and r["unclassified_total"] == 4   # core + candidate sources
    assert r["scope"] == {"project": "dev-tools", "sources": ["devtools", "etsy"]} or set(r["scope"]["sources"]) == {"devtools", "etsy"}
    two.project_add_subreddits("dev-tools", [{"name": "etsy", "role": "rejected", "why": "off topic"}])
    r = two.get_unclassified(project="dev-tools", limit=50)
    assert {i["id"] for i in r["items"]} == {"b1"} and r["unclassified_total"] == 1  # rejected source leaves the scope
    r = two.get_unclassified(project="dev-tools", subreddit="etsy", limit=50)       # explicit subreddit overrides the scope
    assert {i["id"] for i in r["items"]} == {"a1", "a2", "a3"} and "scope" not in r
    assert two.get_unclassified(taxonomy="tool_signal", limit=50)["unclassified_total"] == 4   # no project: unchanged, global
    two.project_create("empty", default_taxonomy="tool_signal")
    assert "no sources yet" in two.get_unclassified(project="empty")["error"]
    assert "error" in two.get_unclassified(taxonomy="tool_signal", project="ghost")


def test_digest_takeaway_comes_only_from_the_project(two):
    two.save_insights("ideas", [{"kind": "post", "ref_id": "b1", "takeaway": "ideas-project note"}])
    two.save_insights("dev-tools", [{"kind": "post", "ref_id": "a1", "takeaway": "devtools note"}])
    two.project_update("ideas", default_taxonomy="pain_point")
    two.project_add_subreddits("ideas", [{"name": "devtools", "role": "candidate", "why": "shared"}])
    top = lambda name: {r["id"]: r["takeaway"] for r in two.repo.digest_posts(
        ["etsy", "devtools"], 0, 2 * 10**9, tid=two.repo._tid(two.repo.project_row(name)["id"]), pid=two.repo.project_row(name)["id"])["top"]}
    assert top("dev-tools").get("b1") is None and top("dev-tools")["a1"] == "devtools note"   # no leak from 'ideas'
    assert top("ideas")["b1"] == "ideas-project note" and top("ideas").get("a1") is None
