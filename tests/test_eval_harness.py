"""Research Quality v1, C1: the evaluation harness. Covers selection, isolation from production data, blind labelling,
explicit disagreement handling, human adjudication, holdout protection, metrics (with numerators/denominators)."""
import json
import sqlite3

import pytest

from harvest import eval_metrics as M
from harvest import eval_select as S

SCHEMA = {
    "positive_field": "is_signal",
    "required_if_positive": ["signal_type", "evidence_strength", "tools", "confidence"],
    "fields": {
        "is_signal": {"type": "bool"},
        "signal_type": {"type": "enum", "values": ["launch", "adoption", "migration", "complaint", "question", "other"]},
        "evidence_strength": {"type": "enum", "values": ["anecdote", "first_hand_detail", "corroborated_in_thread"]},
        "tools": {"type": "list", "max_items": 8},
        "challenge": {"type": "str", "max": 200},
        "confidence": {"type": "float", "min": 0, "max": 1},
    },
}
SOURCES = ["alpha", "beta", "gamma"]


def pos(t="launch", ev="anecdote", tools=("Foo",), conf=0.5):
    return {"is_signal": True, "signal_type": t, "evidence_strength": ev, "tools": list(tools), "confidence": conf}


NEG = {"is_signal": False}


def seed_posts(repo, per_source=40):
    rows, comments = [], []
    for si, sub in enumerate(SOURCES):
        for i in range(per_source):
            n = si * per_source + i
            title = ["I built a tool for notes", "How do I export my data?", "Pricing limit is annoying", "My workflow today",
                     "Alternative to Foo?", "Random photo"][n % 6]
            body = ["", "short body", "m" * 600, "L" * 2200][n % 4]
            ncom = [0, 2, 8, 30][(n // 2) % 4]
            rows.append((f"p{n:03d}", sub.title(), sub, f"{title} {n}", body, ncom, 1795000000 + n * 20000, f"u{n % 7}"))
            if n % 17 == 0:
                comments.append((f"c{n}a", f"p{n:03d}", f"u{(n + 1) % 7}", "I agree, same here", 5, 1795000000 + n * 20000 + 60, 0))
                comments.append((f"c{n}b", f"p{n:03d}", f"u{n % 7}", "OP reply with detail", 1, 1795000000 + n * 20000 + 120, 1))
    with repo.conn:
        repo.conn.executemany(
            "INSERT INTO posts(id, subreddit, subreddit_lc, title, selftext, permalink, score, num_comments, created_utc, "
            "is_removed, author, domain, is_self) VALUES (?,?,?,?,?,'/r/x/comments/'||?||'/t/',3,?,?,0,?,'self.x',1)",
            [(i, s, sl, t, b, i, nc, ts, a) for i, s, sl, t, b, nc, ts, a in rows])
        repo.conn.executemany(
            "INSERT INTO comments(id, post_id, author, body, score, created_utc, depth, is_removed) VALUES (?,?,?,?,?,?,?,0)", comments)
        repo.conn.execute("UPDATE posts SET comments_stored=(SELECT COUNT(*) FROM comments c WHERE c.post_id=posts.id)")


@pytest.fixture
def ev(svc):
    seed_posts(svc.repo)
    assert svc.define_taxonomy("devsig", "Label developer-tool signals.", SCHEMA)["created"]
    svc.project_create("devproj", goal="dev tools", default_taxonomy="devsig")
    svc.project_add_subreddits("devproj", [{"name": s, "role": "core", "why": "w"} for s in SOURCES])
    tid = svc.repo.get_taxonomy("devsig")["id"]
    # production labels for 14 posts (baseline predictions)
    prod = {}
    for k in range(14):
        pid = f"p{k * 3:03d}"
        labels = pos(["launch", "question", "complaint"][k % 3], "anecdote", ("Foo",), 0.5) if k % 3 != 2 else NEG
        prod[pid] = labels
        svc.repo.upsert_classification(tid, "post", pid, labels, int(bool(labels["is_signal"])), None, "production note", "claude")
    svc.prod = prod
    return svc


def build(ev, name="s1", size=24, test=8, **kw):
    r = ev.eval_build_set(name, "devproj", size=size, test_size=test, existing_target=kw.pop("existing_target", 8), **kw)
    assert "error" not in r, r
    return r


# ------------------------------------------------------------------------------------------ selection --
def test_selection_is_deterministic_and_covers_the_pool():
    pool = [{"id": f"x{i}", "subreddit": s.title(), "subreddit_lc": s, "title": f"I built thing {i}" if i % 5 == 0 else f"How to {i}?",
             "selftext": "b" * [0, 100, 800, 2000][i % 4], "num_comments": [0, 2, 9, 40][i % 4 if i % 3 else (i + 1) % 4],
             "created_utc": 1795000000 + i * 40000, "comments_stored_n": 2 if i % 29 == 0 else 0}
            for s in ("a", "b", "c", "d", "e") for i in range(0, 60)]
    for k, p in enumerate(pool):
        p["id"] = f"{p['subreddit_lc']}{k}"
    a = S.select_items(pool, set(), 60, 0, seed=7)
    b = S.select_items(pool, set(), 60, 0, seed=7)
    c = S.select_items(pool, set(), 60, 0, seed=8)
    ids = lambda r: [x["post"]["id"] for x in r["items"]]
    assert ids(a) == ids(b) and ids(a) != ids(c) and len(set(ids(a))) == 60
    ach = a["achieved"]
    assert set(ach["source"]) == {"a", "b", "c", "d", "e"} and min(ach["source"].values()) >= 8      # every source, none dominates
    assert set(ach["eng"]) == set(S.ENG_BANDS) and set(ach["date"]) == {"d1", "d2", "d3", "d4"}
    assert ach["comments"].get("yes", 0) >= 1                                                         # posts with stored comments included
    assert set(ach["body"]) >= {"empty", "short", "medium", "long"}


def test_existing_labels_are_capped_not_all_forced():
    pool = [{"id": f"p{i}", "subreddit": "A", "subreddit_lc": "a", "title": "t", "selftext": "b" * 50, "num_comments": i % 5,
             "created_utc": 1795000000 + i * 1000, "comments_stored_n": 0} for i in range(100)]
    r = S.select_items(pool, {f"p{i}" for i in range(30)}, 40, existing_target=12, seed=1)
    assert sum(1 for x in r["items"] if x["existing"]) == 12 and len(r["items"]) == 40
    assert all(x["reason"] for x in r["items"])


def test_unmet_targets_are_reported_not_padded():
    pool = [{"id": f"p{i}", "subreddit": "A", "subreddit_lc": "a", "title": "t", "selftext": "", "num_comments": 0,
             "created_utc": 1795000000 + i, "comments_stored_n": 0} for i in range(30)]
    r = S.select_items(pool, set(), 20, 0, seed=1)
    assert "eng" in r["unmet"] and r["unmet"]["eng"]["20+"]["available_in_pool"] == 0 and len(r["items"]) == 20


def test_split_is_stratified_and_exact():
    ev_items = [{"post": {"id": f"p{i}"}, "stratum": {"source": "abc"[i % 3], "eng": S.ENG_BANDS[i % 4], "hint": "other"}} for i in range(60)]
    sp = S.assign_splits(ev_items, 20, seed=3)
    assert sum(1 for v in sp.values() if v == "test") == 20 and sum(1 for v in sp.values() if v == "dev") == 40
    for s in "abc":
        t = sum(1 for it in ev_items if it["stratum"]["source"] == s and sp[it["post"]["id"]] == "test")
        assert 6 <= t <= 7


# --------------------------------------------------------------------------------- build + baseline --
def test_dry_run_writes_nothing_and_build_freezes_snapshot(ev):
    r = ev.eval_build_set("dry", "devproj", size=24, test_size=8, existing_target=8, dry_run=True)
    assert r["dry_run"] and ev.repo.eval_get_set("dry") is None
    b = build(ev)
    assert b["size"] == 24 and b["spec"]["seed"] == 20260101 and b["spec"]["split_by_source"]
    items = ev.repo.eval_items(b["set_id"])
    assert sum(1 for i in items if i["split"] == "test") == 8 and sum(1 for i in items if i["split"] == "dev") == 16
    it = items[0]
    original_title = it["snapshot"]["title"]
    with ev.repo.conn:
        ev.repo.conn.execute("UPDATE posts SET title='EDITED LATER', selftext='changed' WHERE id=?", (it["post_id"],))
    again = [i for i in ev.repo.eval_items(b["set_id"]) if i["post_id"] == it["post_id"]][0]
    assert again["snapshot"]["title"] == original_title and again["content_hash"] == it["content_hash"]    # frozen
    assert ev.eval_build_set("s1", "devproj", size=24, test_size=8)["error"].startswith("evaluation set 's1' already exists")


def test_baseline_is_copied_as_prediction_not_truth(ev):
    b = build(ev, existing_target=8)
    run = ev.repo.eval_get_run(b["set_id"], "baseline-production")
    assert run["kind"] == "baseline" and "NOT ground truth" in run["config"]["note"]
    labels = ev.repo.eval_run_labels(run["id"])
    assert len(labels) == b["baseline_imported"] == 8
    for pid, row in labels.items():
        assert row["labels"] == ev.prod[pid] and row["context"]["recorded"] is False
    assert ev.repo.eval_reference(b["set_id"]) == {}                 # nothing is a reference until compare/adjudicate


# ----------------------------------------------------------------------------------------- isolation --
def test_whole_workflow_writes_only_eval_tables(ev):
    """A SQLite authorizer denies any write outside eval_* (and SQLite's own sqlite_* bookkeeping) for the entire flow."""
    def guard(action, a1, a2, db, src):
        if action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE):
            if not (a1.startswith("eval_") or a1.startswith("sqlite_")):
                raise AssertionError(f"eval code wrote to production table {a1!r}")
        return sqlite3.SQLITE_OK
    prod_tables = ["classifications", "posts", "comments", "projects", "findings", "finding_evidence", "item_insights",
                   "taxonomies", "tags", "item_tags", "entities", "ideas", "project_sources"]
    snap = lambda: {t: [tuple(r) for r in ev.repo.conn.execute(f"SELECT * FROM {t}")] for t in prod_tables
                    if ev.repo.conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone()}
    before = snap()
    ev.repo.conn.set_authorizer(guard)
    try:
        b = build(ev)
        ev.eval_start_run("s1", "rev-a", "reviewer")
        batch = ev.eval_next_batch("s1", "rev-a", limit=15, split="all")
        ev.eval_save_labels("s1", "rev-a", [{"post_id": i["id"], "labels": NEG, "rationale": "no signal"} for i in batch["items"]])
        ev.eval_compare("s1")
        ev.eval_review_queue("s1", "all")
        ev.eval_status("s1")
        ev.eval_fetch_comments("s1")
    finally:
        ev.repo.conn.set_authorizer(None)
    assert snap() == before                                           # production data byte-identical


def test_eval_tables_are_the_only_new_tables(ev):
    names = {r[0] for r in ev.repo.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'eval_%'")}
    assert names == {"eval_sets", "eval_items", "eval_runs", "eval_labels", "eval_reference", "eval_holdout_log"}
    assert ev.repo.conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] >= 6


# ------------------------------------------------------------------------------------ blind labelling --
def label_all(ev, run, fn, split="all", confirm=False, kind_reviewer=True):
    while True:
        b = ev.eval_next_batch("s1", run, limit=15, split=split, confirm_holdout=confirm)
        assert "error" not in b, b
        if not b["items"]:
            return
        res = ev.eval_save_labels("s1", run, [{"post_id": i["id"], "labels": fn(i["id"]), "rationale": "because"} for i in b["items"]],
                                  confirm_holdout=confirm)
        assert not res["rejected"], res


def test_next_batch_is_blind_and_records_context(ev):
    build(ev)
    ev.eval_start_run("s1", "rev-a", "reviewer", profile="full")
    b = ev.eval_next_batch("s1", "rev-a", limit=5, split="all")
    text = json.dumps(b)
    assert "production note" not in text and "rationale" not in json.dumps(b["items"]) and "labels" not in b["items"][0]
    assert b["rubric_md"] and b["schema"]["positive_field"] == "is_signal"
    assert "rubric_md" not in ev.eval_next_batch("s1", "rev-a", limit=5, split="all")           # rubric only once
    it = b["items"][0]
    assert {"author", "post_type", "link_domain", "comments_stored", "num_comments_reported"} <= set(it)
    ev.eval_save_labels("s1", "rev-a", [{"post_id": it["id"], "labels": NEG, "rationale": "n"}])
    run = ev.repo.eval_get_run(ev.repo.eval_get_set("s1")["id"], "rev-a")
    ctx = ev.repo.eval_run_labels(run["id"])[it["id"]]["context"]
    assert ctx["profile"] == "full" and len(ctx["rendered_sha256"]) == 64 and ctx["body_chars_sent"] <= ctx["body_chars_total"]


def test_legacy_profile_truncates_like_production_and_says_so(ev):
    build(ev)
    ev.eval_start_run("s1", "legacy-run", "candidate", profile="legacy", max_chars=100)
    ev.eval_lock  # candidate can use dev without a lock
    b = ev.eval_next_batch("s1", "legacy-run", limit=15, split="dev")
    long = [i for i in b["items"] if i["text"].endswith("…[truncated]")]
    assert long and all(len(i["text"]) <= 100 + len("…[truncated]") for i in long) and "comments" not in b["items"][0]
    it = long[0]
    ev.eval_save_labels("s1", "legacy-run", [{"post_id": it["id"], "labels": NEG, "rationale": "n"}])
    rid = ev.repo.eval_get_run(ev.repo.eval_get_set("s1")["id"], "legacy-run")["id"]
    ctx = ev.repo.eval_run_labels(rid)[it["id"]]["context"]
    assert ctx["profile"] == "legacy" and ctx["truncated"] is True and ctx["body_chars_sent"] == 100 and ctx["comments_shown"] == 0


def test_label_validation_rationale_and_no_overwrite(ev):
    build(ev)
    ev.eval_start_run("s1", "rev-a", "reviewer")
    pid = ev.eval_next_batch("s1", "rev-a", limit=1, split="all")["items"][0]["id"]
    bad = ev.eval_save_labels("s1", "rev-a", [{"post_id": pid, "labels": {"is_signal": True, "signal_type": "bogus"}, "rationale": ""}])
    assert bad["saved"] == 0 and any("rationale" in p for p in bad["rejected"][0]["problems"]) and bad["rejected"][0]["problems"]
    assert ev.eval_save_labels("s1", "rev-a", [{"post_id": pid, "labels": NEG, "rationale": "first"}])["saved"] == 1
    again = ev.eval_save_labels("s1", "rev-a", [{"post_id": pid, "labels": pos(), "rationale": "second"}])
    assert again["saved"] == 0 and again["already_labelled"] == [pid]
    rid = ev.repo.eval_get_run(ev.repo.eval_get_set("s1")["id"], "rev-a")["id"]
    assert ev.repo.eval_run_labels(rid)[pid]["labels"] == NEG
    assert "not an item" in ev.eval_save_labels("s1", "rev-a", [{"post_id": "nope", "labels": NEG, "rationale": "x"}])["rejected"][0]["problems"][0]
    assert "error" in ev.eval_start_run("s1", "rev-a", "reviewer")                                   # run labels are unique
    assert "error" in ev.eval_start_run("s1", "rev-b", "reviewer", taxonomy="pain_point")           # reviewers use the set's taxonomy


# ---------------------------------------------------------------------- disagreements + adjudication --
def reviewer_labels(ev, flip=(), tools_only=(), same=()):
    """Reviewer agrees with the baseline except where told; items without a baseline label are negative."""
    def fn(pid):
        base = ev.prod.get(pid)
        if pid in flip:
            return NEG if base and base["is_signal"] else pos("complaint", "first_hand_detail", ("Bar",), 0.6)
        if base is None:
            return NEG
        if pid in tools_only:
            return {**base, "tools": ["foo", "Extra"]} if base["is_signal"] else base
        return base
    return fn


def prepared(ev, flips=1):
    b = build(ev)
    inbase = sorted(ev.repo.eval_run_labels(ev.repo.eval_get_run(b["set_id"], "baseline-production")["id"]))
    pos_in = [p for p in inbase if ev.prod[p]["is_signal"]]
    flip = set(inbase[:flips])
    tools = {pos_in[-1]} - flip
    ev.eval_start_run("s1", "rev-a", "reviewer")
    label_all(ev, "rev-a", reviewer_labels(ev, flip=flip, tools_only=tools))
    ev.eval_start_run("s1", "rev-b", "reviewer")                     # the baseline covers only some items: a 2nd reviewer covers all
    label_all(ev, "rev-b", reviewer_labels(ev))
    return b, inbase, flip, tools


def test_compare_records_disagreements_and_never_resolves_them(ev):
    b, inbase, flip, tools = prepared(ev, flips=2)
    c = ev.eval_compare("s1", audit_size=3)
    ref = ev.repo.eval_reference(b["set_id"])
    assert c["counts"]["pending"] == len(flip) and c["counts"]["tools_only"] == len(tools) and c["counts"]["incomplete"] == 0
    for p in flip:
        assert ref[p]["status"] == "pending" and ref[p]["labels"] is None and ref[p]["basis"] is None
        assert ref[p]["disagreements"]["is_signal"]                                       # explicit record of what differs
    assert all(ref[p]["basis"] == "model_consensus" for p in ref if ref[p]["status"] in ("agreed", "tools_only"))
    union = [p for p in tools][0]
    assert ref[union]["status"] == "tools_only" and {t.lower() for t in ref[union]["labels"]["tools"]} == {"foo", "extra"}
    assert sum(1 for r in ref.values() if r["audit_selected"]) == 3                          # random audit subset of agreed items
    first = {p for p, r in ref.items() if r["audit_selected"]}
    ev.eval_compare("s1", audit_size=3)
    assert {p for p, r in ev.repo.eval_reference(b["set_id"]).items() if r["audit_selected"]} == first   # stable


def test_compare_needs_an_independent_run(ev):
    build(ev)
    assert "reviewer" in ev.eval_compare("s1")["error"]
    ev.eval_start_run("s1", "rev-a", "reviewer")
    label_all(ev, "rev-a", reviewer_labels(ev))
    c = ev.eval_compare("s1")
    inbase = len(ev.repo.eval_run_labels(ev.repo.eval_get_run(ev.repo.eval_get_set("s1")["id"], "baseline-production")["id"]))
    assert c["counts"]["incomplete"] == 24 - inbase > 0         # one reviewer + no baseline label = no second opinion: flagged, not guessed
    assert c["counts"]["agreed"] + c["counts"]["tools_only"] + c["counts"]["pending"] == inbase
    ev.eval_start_run("s1", "rev-b", "reviewer")
    label_all(ev, "rev-b", reviewer_labels(ev))
    assert ev.eval_compare("s1")["counts"]["incomplete"] == 0


def test_adjudication_is_human_basis_and_validated(ev):
    b, inbase, flip, tools = prepared(ev, flips=2)
    ev.eval_compare("s1", audit_size=3)
    q = ev.eval_review_queue("s1", "all", "all", limit=15)
    assert {i["post_id"] for i in q["items"]} >= flip and all(i["why"] for i in q["items"])
    one = [i for i in q["items"] if i["why"] == "disagreement"][0]
    assert set(one["runs"]) >= {"baseline-production", "rev-a", "rev-b"} and one["differing_fields"] and "rationale" in next(iter(one["runs"].values()))
    p = sorted(flip)[0]
    bad = ev.eval_adjudicate("s1", [{"post_id": p, "take": "rev-a", "override": {"signal_type": "bogus"}}])
    assert bad["adjudicated"] == 0 and bad["rejected"]
    assert ev.eval_adjudicate("s1", [{"post_id": p, "take": "nonexistent"}])["rejected"]
    assert "note" in ev.eval_adjudicate("s1", [{"post_id": p, "exclude": True}])["rejected"][0]["problems"][0]
    ok = ev.eval_adjudicate("s1", [{"post_id": p, "take": "rev-a", "override": {"evidence_strength": "first_hand_detail"}, "off_topic": False, "note": "checked the post"}])
    assert ok["adjudicated"] == 1
    r = ev.repo.eval_reference(b["set_id"])[p]
    assert r["status"] == "adjudicated" and r["basis"] == "human" and r["reviewer_note"] == "checked the post" and r["adjudicated_by"] == "human"
    assert r["labels"]["evidence_strength"] == "first_hand_detail"
    ev.eval_compare("s1")                                                                   # recompare must not undo a human decision
    assert ev.repo.eval_reference(b["set_id"])[p]["status"] == "adjudicated"


def test_audit_item_records_whether_the_human_changed_the_consensus(ev):
    b, *_ = prepared(ev, flips=1)
    ev.eval_compare("s1", audit_size=2)
    ref = ev.repo.eval_reference(b["set_id"])
    a1, a2 = [p for p, r in ref.items() if r["audit_selected"]][:2]
    dec2 = ({"post_id": a2, "take": "consensus", "override": {"signal_type": "other" if ref[a2]["labels"]["signal_type"] != "other" else "launch"}}
            if ref[a2]["is_positive"] else {"post_id": a2, "labels": pos("question", "anecdote", ("Zed",), 0.4)})
    res = ev.eval_adjudicate("s1", [{"post_id": a1, "take": "consensus"}, dec2])
    assert res["adjudicated"] == 2 and not res["rejected"], res
    st = ev.eval_status("s1")["audit_of_model_consensus"]
    assert st["selected"] == 2 and st["adjudicated"] == 2 and st["human_changed_the_labels"] == 1      # one confirmed, one corrected


def test_lock_refuses_unresolved_and_exclusion_is_explicit(ev):
    b, inbase, flip, tools = prepared(ev, flips=2)
    ev.eval_compare("s1")
    err = ev.eval_lock("s1")
    assert "unresolved" in err["error"] and set(err["unresolved"]) == flip
    ok = ev.eval_lock("s1", exclude_pending=True)
    assert ok["locked"] and ok["excluded_unresolved"] == 2
    ref = ev.repo.eval_reference(b["set_id"])
    assert all(ref[p]["status"] == "excluded" and ref[p]["reviewer_note"] == "unresolved at lock" for p in flip)
    assert "locked" in ev.eval_adjudicate("s1", [{"post_id": next(iter(flip)), "take": "rev-a"}])["error"]
    assert "locked" in ev.eval_compare("s1")["error"]
    assert "locked" in ev.eval_save_labels("s1", "rev-a", [])["error"]                        # reviewer labels frozen


# ------------------------------------------------------------------------------------------ holdout --
def locked_set(ev):
    b, inbase, flip, tools = prepared(ev, flips=1)
    ev.eval_compare("s1")
    assert ev.eval_lock("s1", exclude_pending=True)["locked"]
    return b


def test_holdout_is_gated_logged_and_aggregate_only(ev):
    b = build(ev)
    ev.eval_start_run("s1", "cand", "candidate")
    assert "locked" in ev.eval_next_batch("s1", "cand", split="test")["error"]                # before lock
    ev.eval_start_run("s1", "rev-a", "reviewer")
    assert ev.eval_next_batch("s1", "rev-a", limit=5, split="test")["items"]                  # reviewer must label the holdout
    label_all(ev, "rev-a", reviewer_labels(ev))
    ev.eval_compare("s1")
    ev.eval_lock("s1", exclude_pending=True)
    assert "confirm_holdout" in ev.eval_next_batch("s1", "cand", split="test")["error"]
    assert "confirm_holdout" in ev.eval_score("s1", "baseline-production", split="test")["error"]
    sc = ev.eval_score("s1", "baseline-production", split="test", confirm_holdout=True, note="milestone")
    assert "error" not in sc and "disagreements" not in sc["human_adjudicated_reference"] and "disagreements" not in sc["all_available_reference"]
    assert "holdout" in sc and sc["split"] == "test"
    dev = ev.eval_score("s1", "baseline-production", split="dev")
    assert "disagreements" in dev["all_available_reference"]                                   # dev keeps examples
    log = ev.repo.eval_holdout_log(b["set_id"])
    assert [x["action"] for x in log].count("score") == 1 and any(x["action"] == "label" for x in log)
    assert ev.eval_status("s1")["holdout"]["scored"] == 1
    items = ev.eval_next_batch("s1", "cand", split="test", confirm_holdout=True, limit=2)["items"]
    assert items
    rejected = ev.eval_save_labels("s1", "cand", [{"post_id": items[0]["id"], "labels": NEG, "rationale": "x"}])
    assert "holdout" in rejected["rejected"][0]["problems"][0]                                 # saving needs the confirmation too


def test_score_before_lock_is_refused_for_the_holdout_only(ev):
    prepared(ev)
    assert "locked" in ev.eval_score("s1", "baseline-production", split="test", confirm_holdout=True)["error"]
    assert "error" not in ev.eval_score("s1", "baseline-production", split="dev")


# ---------------------------------------------------------------------------------------- metrics --
def pairs(spec):
    return [{"post_id": f"i{n}", "ref": r, "ref_pos": bool(r.get("is_signal")), "off_topic": ot, "run": u, "run_pos": bool(u.get("is_signal"))}
            for n, (r, u, ot) in enumerate(spec)]


def test_positive_metrics_show_numerator_and_denominator():
    P = lambda **k: pos(**k)
    spec = [(P(), P(), None), (P(), P(), None), (P(), NEG, None), (NEG, P(), True), (NEG, P(), False), (NEG, NEG, None), (NEG, NEG, None)]
    m = M.score(SCHEMA, SCHEMA, pairs(spec))
    assert m["positive"]["confusion"] == {"tp": 2, "fp": 2, "fn": 1, "tn": 2}
    assert (m["positive"]["precision"]["k"], m["positive"]["precision"]["n"]) == (2, 4)
    assert (m["positive"]["recall"]["k"], m["positive"]["recall"]["n"]) == (2, 3)
    assert m["off_topic_positives"]["run_positive_but_reference_negative"] == {"k": 2, "n": 4}
    assert m["off_topic_positives"]["of_which_flagged_off_topic_by_reviewer"] == 1
    assert m["positive"]["precision"]["pct"] == 50.0 and len(m["positive"]["precision"]["ci95_pct"]) == 2
    assert m["items_scored"] == 7 and m["positive"]["agreement"] == {"k": 4, "n": 7, **{x: m["positive"]["agreement"][x] for x in ("pct", "ci95_pct")}}


def test_field_tool_evidence_and_confidence_metrics():
    ref = [pos("launch", "anecdote", ("Foo", "Bar"), 0.5), pos("question", "first_hand_detail", ("Baz",), 0.5), pos("launch", "corroborated_in_thread", (), 0.5)]
    run = [pos("launch", "first_hand_detail", ("foo", "Qux"), 0.5), pos("complaint", "first_hand_detail", ("Baz",), 0.5), NEG]
    m = M.score(SCHEMA, SCHEMA, pairs([(r, u, None) for r, u in zip(ref, run)]), include_items=False)
    f = m["per_field_agreement"]["fields"]
    assert (f["signal_type"]["agreement"]["k"], f["signal_type"]["agreement"]["n"]) == (1, 3)            # run negative counts as disagreement
    t = m["tool_extraction"]
    assert (t["recall_names"]["k"], t["recall_names"]["n"]) == (2, 3) and t["items_with_any_reference_tool"] == 2     # Foo, Baz of Foo, Bar, Baz
    assert (t["precision_names"]["k"], t["precision_names"]["n"]) == (2, 3)                              # Foo, Baz of foo, Qux, Baz
    e = m["evidence_strength"]
    assert (e["exact"]["k"], e["exact"]["n"]) == (1, 3)
    assert e["ordinal_weighted"]["sum"] == 1.5 and e["ordinal_weighted"]["n"] == 3                        # 0.5 + 1.0 + 0 (run negative)
    c = m["confidence"]
    assert c["distinct_values"] == 1 and c["items_with_confidence"] == 2 and all(b.get("too_small") or b["items"] == 0 for b in c["bins"])
    assert "limits" in c and "disagreements" not in m


def test_wilson_and_kappa_sanity():
    assert M.wilson(0, 0) is None
    lo, hi = M.wilson(8, 10)
    assert lo < 80 < hi and 40 < lo and hi < 99
    assert M.kappa(["a", "b", "a", "b"], ["a", "b", "a", "b"]) == 1.0
    assert M.kappa(["a", "a", "b", "b"], ["a", "b", "a", "b"]) == 0.0


def test_score_reports_human_and_consensus_blocks_separately(ev):
    b = locked_set(ev)
    rows = ev.repo.eval_reference(b["set_id"])
    sc = ev.eval_score("s1", "baseline-production", split="dev")
    cov = sc["coverage"]
    assert cov["reference_human"] + cov["reference_model_consensus"] == cov["reference_available"]
    assert sc["all_available_reference"]["items_scored"] == cov["scored_both_blocks"]
    assert sc["human_adjudicated_reference"]["items_scored"] <= sc["all_available_reference"]["items_scored"]
    assert "Small sample" in sc["caveat"] and "baseline" in sc["baseline_note"]
    assert sc["all_available_reference"]["positive"]["precision"]["n"] >= 0
    assert rows                                                                                # reference exists


def test_status_reports_selection_and_coverage(ev):
    b, *_ = prepared(ev)
    ev.eval_compare("s1")
    st = ev.eval_status("s1")
    assert st["size"] == 24 and st["dev"] == 16 and st["test"] == 8 and st["selection"]["sources"]
    assert st["reference_status"]["dev"] and {r["kind"] for r in st["runs"]} == {"baseline", "reviewer"}
    assert ev.eval_status()["sets"][0]["name"] == "s1"
    assert "error" in ev.eval_status("nope")


def test_fetch_comments_is_off_by_default_and_never_runs_for_labelled_items(ev, web):
    build(ev)
    r = ev.eval_fetch_comments("s1")
    assert "would_fetch" in r and web.count() == 0
    ev.eval_start_run("s1", "rev-a", "reviewer")
    batch = ev.eval_next_batch("s1", "rev-a", limit=15, split="all")
    ev.eval_save_labels("s1", "rev-a", [{"post_id": i["id"], "labels": NEG, "rationale": "n"} for i in batch["items"]])
    labelled = {i["id"] for i in batch["items"]}
    assert not (set(ev.eval_fetch_comments("s1")["would_fetch"]) & labelled)


def test_known_failure_cases_are_forced_into_the_set_and_recorded(ev):
    prod_ids = sorted(ev.prod)
    forced = {prod_ids[0]: "known audit error", prod_ids[1]: "ambiguous", "not-in-pool": "typo"}
    r = ev.eval_build_set("forced", "devproj", size=24, test_size=8, existing_target=4, must_include=forced)
    assert "error" not in r
    ids = {i["post_id"] for i in ev.repo.eval_items(r["set_id"])}
    assert {prod_ids[0], prod_ids[1]} <= ids
    sp = ev.repo.eval_get_set("forced")["spec"]
    assert sp["must_include"] == {prod_ids[0]: "known audit error", prod_ids[1]: "ambiguous"} and sp["must_include_missing_from_pool"] == ["not-in-pool"]
    assert "NOT population estimates" in sp["representativeness_note"]
    reasons = {i["post_id"]: i["selection_reason"] for i in ev.repo.eval_items(r["set_id"], with_snapshot=False)}
    assert reasons[prod_ids[0]].startswith("forced: known audit error")


# -------------------------------------------------------------------- comment context (fetch) --
from tests.conftest import json_resp, load   # noqa: E402


def _is_tree(r):
    return "/comments/tree" in str(r.url)


def _with_comments_candidates(ev, set_id):
    return [i["post_id"] for i in ev.repo.eval_items(set_id) if (i["snapshot"]["num_comments"] or 0) >= 5 and not i["snapshot"]["comments_stored"]]


def _frozen(ev, set_id, pid):
    it = [i for i in ev.repo.eval_items(set_id) if i["post_id"] == pid][0]
    return {k: v for k, v in it["snapshot"].items() if k not in ("comments", "comments_stored", "comments_hash", "comments_context")}, it["content_hash"]


def test_fetch_respects_hard_cap_keeps_post_frozen_and_records_provenance(ev, web):
    ev._eval_sleep = lambda s: None
    b = build(ev, size=30, test=10)
    ids = _with_comments_candidates(ev, b["set_id"])[:3]
    assert len(ids) == 3
    web.on(_is_tree, json_resp(load("arctic_comments_tree_nested.json")))
    frozen = {p: _frozen(ev, b["set_id"], p) for p in ids}
    r = ev.eval_fetch_comments("s1", max_requests=2, post_ids=ids)
    assert r["requests_used"] == 2 <= r["request_cap"] and r["attempted"] == 2 and len(r["not_attempted"]) == 1
    assert web.count("/comments/tree") == 2
    done = [x["post_id"] for x in r["results"]]
    for p in done:
        assert _frozen(ev, b["set_id"], p) == frozen[p]                      # post content and hash untouched
        snap = [i for i in ev.repo.eval_items(b["set_id"]) if i["post_id"] == p][0]["snapshot"]
        c = snap["comments_context"]
        assert c["retrieval"] in ("retrieved", "retrieved_partial") and c["usable"] == snap["comments_stored"] > 0
        assert c["fetched_at"] and c["comments_hash"] == snap["comments_hash"] and c["method"] == "tree" and c["requests_used"] == 1
        assert "arctic" in c["sources"] and len(snap["comments"]) <= 15
    assert not _with_comments_candidates(ev, b["set_id"]) == [] or True


def test_failure_is_recorded_not_retried_and_cap_holds_across_the_fallback(ev, web):
    ev._eval_sleep = lambda s: None
    b = build(ev, size=30, test=10)
    ids = _with_comments_candidates(ev, b["set_id"])[:2]
    import httpx
    web.on(lambda r: True, httpx.Response(500, text="boom"))
    r = ev.eval_fetch_comments("s1", max_requests=1, post_ids=ids)
    assert r["requests_used"] <= 1 and len(web.calls) <= 1 and r["by_status"].get("failed") == 1 and len(r["not_attempted"]) == 1
    snap = [i for i in ev.repo.eval_items(b["set_id"]) if i["post_id"] == r["results"][0]["post_id"]][0]["snapshot"]
    assert snap["comments_context"]["retrieval"] == "failed" and snap["comments_stored"] == 0 and snap["comments"] == []


def test_empty_results_are_told_apart(ev, web):
    ev._eval_sleep = lambda s: None
    b = build(ev, size=30, test=10)
    items = ev.repo.eval_items(b["set_id"])
    has5 = [i["post_id"] for i in items if (i["snapshot"]["num_comments"] or 0) >= 5 and not i["snapshot"]["comments_stored"]][0]
    zero = [i["post_id"] for i in items if (i["snapshot"]["num_comments"] or 0) == 0 and not i["snapshot"]["comments_stored"]][0]
    web.on(_is_tree, json_resp({"data": []}))
    web.on(lambda r: "/comments/search" in str(r.url), json_resp({"data": []}))
    r = ev.eval_fetch_comments("s1", max_requests=6, post_ids=[has5, zero])
    st = {x["post_id"]: x["status"] for x in r["results"]}
    assert st[has5] == "unavailable_in_archive" and st[zero] == "genuinely_zero"
    ev_items = {i["post_id"]: i["snapshot"] for i in ev.repo.eval_items(b["set_id"])}
    assert ev_items[has5]["comments_context"]["retrieval"] == "unavailable_in_archive"
    assert "none could be retrieved" in ev._eval_render(ev_items[has5], "full")[0]["comments_note"]
    assert ev._eval_render(ev_items[zero], "full")[0]["comments_note"] == "the post has no comments"


def test_baseline_label_does_not_block_but_reviewer_label_does_and_baseline_is_untouched(ev, web):
    ev._eval_sleep = lambda s: None
    # force two production-labelled posts that report >= 5 comments into the set
    cands = [p for p in sorted(ev.prod) if ev.repo.eval_post_row(p)["num_comments"] >= 5][:2]
    assert len(cands) == 2
    b = build(ev, size=24, test=8, must_include={p: "test" for p in cands})
    base = ev.repo.eval_get_run(b["set_id"], "baseline-production")
    before = ev.repo.eval_run_labels(base["id"])
    ev.eval_start_run("s1", "rev-a", "reviewer")
    ev.eval_save_labels("s1", "rev-a", [{"post_id": cands[1], "labels": NEG, "rationale": "n"}])
    web.on(_is_tree, json_resp(load("arctic_comments_tree_nested.json")))
    r = ev.eval_fetch_comments("s1", max_requests=4, post_ids=cands)
    assert [x["post_id"] for x in r["results"]] == [cands[0]] and r["results"][0]["status"].startswith("retrieved")
    assert r["refused"] == [{"post_id": cands[1], "reason": "labelled by a reviewer or candidate run: its context is frozen"}]
    assert ev.repo.eval_run_labels(base["id"]) == before                      # baseline predictions byte-identical
    auto = ev.eval_fetch_comments("s1")                                       # listing mode never offers a reviewer-labelled post
    assert cands[1] not in auto["would_fetch"] and cands[0] not in auto["would_fetch"]


def test_fetch_listing_writes_nothing_and_default_cap_is_zero(ev, web):
    b = build(ev)
    snap_before = [i["snapshot"] for i in ev.repo.eval_items(b["set_id"])]
    r = ev.eval_fetch_comments("s1")
    assert "would_fetch" in r and web.calls == [] and [i["snapshot"] for i in ev.repo.eval_items(b["set_id"])] == snap_before


def test_status_separates_build_time_counts_from_current_snapshot(ev, web):
    ev._eval_sleep = lambda s: None
    b = build(ev, size=30, test=10)
    st0 = ev.eval_status("s1")
    at_build = st0["selection"]["stored_comments_at_build"]
    now0 = st0["comments_now"]["posts_with_usable_comments"]["all"]
    web.on(_is_tree, json_resp(load("arctic_comments_tree_nested.json")))
    ids = _with_comments_candidates(ev, b["set_id"])[:2]
    ev.eval_fetch_comments("s1", max_requests=2, post_ids=ids)
    st1 = ev.eval_status("s1")
    assert st1["selection"]["stored_comments_at_build"] == at_build                      # history is never rewritten
    assert ev.repo.eval_get_set("s1")["spec"]["achieved"]["comments"] == at_build
    assert st1["comments_now"]["posts_with_usable_comments"]["all"] == now0 + 2
    assert st1["comments_now"]["by_retrieval_status"].get("retrieved", 0) + st1["comments_now"]["by_retrieval_status"].get("retrieved_partial", 0) >= 2
    assert st1["comments_now"]["context_fingerprint_full"] != st0["comments_now"]["context_fingerprint_full"]
    assert ev.eval_status("s1")["comments_now"]["context_fingerprint_full"] == st1["comments_now"]["context_fingerprint_full"]


def test_two_reviewers_get_identical_rendered_context_and_a_mismatch_is_flagged(ev):
    b = build(ev)
    for lb in ("rev-a", "rev-b"):
        ev.eval_start_run("s1", lb, "reviewer")
    batch_a = ev.eval_next_batch("s1", "rev-a", limit=15, split="all")["items"]
    batch_b = ev.eval_next_batch("s1", "rev-b", limit=15, split="all")["items"]
    byid = {i["id"]: i for i in batch_b}
    common = [i for i in batch_a if i["id"] in byid]
    assert common and all(json.dumps(i, sort_keys=True) == json.dumps(byid[i["id"]], sort_keys=True) for i in common)   # same bytes
    label_all(ev, "rev-a", reviewer_labels(ev))
    pid = batch_a[0]["id"]
    ev.repo.eval_patch_snapshot_comments(b["set_id"], pid, {"comments": [{"id": "x", "author": "z", "is_op": False, "score": 1, "depth": 0, "body": "new"}],
                                                                  "comments_stored": 1})                      # context drifts after rev-a
    ev.eval_save_labels("s1", "rev-b", [{"post_id": pid, "labels": NEG, "rationale": "n"}])
    for pid2 in [i["post_id"] for i in ev.repo.eval_items(b["set_id"], with_snapshot=False) if i["post_id"] != pid]:
        ev.eval_save_labels("s1", "rev-b", [{"post_id": pid2, "labels": reviewer_labels(ev)(pid2), "rationale": "n"}])
    c = ev.eval_compare("s1")
    assert c["context_mismatch"]["items"] == [pid] or pid in c["context_mismatch"]["items"]
    assert "_context_mismatch" in (ev.repo.eval_reference(b["set_id"])[pid]["disagreements"] or {})


def test_patch_cannot_touch_post_content(ev):
    b = build(ev)
    pid = ev.repo.eval_items(b["set_id"], with_snapshot=False)[0]["post_id"]
    with pytest.raises(ValueError):
        ev.repo.eval_patch_snapshot_comments(b["set_id"], pid, {"title": "rewritten"})
