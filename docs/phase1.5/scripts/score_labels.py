"""Score the owner's labels. Written before any label existed, so the measures are fixed in advance.
Run from the project root: .venv/bin/python docs/phase1.5/scripts/score_labels.py [folder with labels-*.json, default data/phase1.5]"""
import collections, json, math, sqlite3, sys
from pathlib import Path
from harvest.engine import outcome

data = Path("data/phase1.5")
folder = Path(sys.argv[1]) if len(sys.argv) > 1 else data
key = json.loads((data / "labelling_key.json").read_text())
db = sqlite3.connect("file:data/harvest.db?mode=ro", uri=True)
db.row_factory = sqlite3.Row
sig = {r["id"]: dict(r) for r in db.execute("SELECT * FROM signals")}


def load(kind):
    f = folder / f"labels-{kind}.json"
    if not f.exists():
        print(f"\n## {kind}: no labels yet")
        return None
    d = json.loads(f.read_text())
    if d["stamp"] != key["files"][kind]["stamp"]:
        sys.exit(f"{f} was made for a different sample")
    print(f"\n## {kind}: {len(d['answers'])} of {key['files'][kind]['items']} answered")
    return d["answers"]


def share(k, n):
    if not n:
        return "n/a"
    p, z = k / n, 1.96
    mid, half = (p + z * z / (2 * n)) / (1 + z * z / n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return f"{k}/{n} = {p:.0%} (95% interval {max(0, mid - half):.0%} to {min(1, mid + half):.0%})"


complete = lambda a: all(a.get(q) for q in ("speaker", "problem", "stance", "promo"))
valid = lambda a: a["speaker"] == "first_hand" and a["problem"] == "yes" and a["stance"] == "has" and a["promo"] == "no"
counted = lambda s: s["stance"] == "supports" and s["role"] == "first_hand" and s["certainty"] == "clear"

if (ans := load("statements")) is not None:
    for group in ("random", "dossier"):
        rows = [(u, k) for u, k in key["statements"].items() if k["group"] == group and complete(ans.get(u, {}))]
        used = [(u, k) for u, k in rows if counted(sig[k["signal_ids"][0]])]
        print(f"{group}: counted statements that are first-hand, real, not promotional: {share(sum(valid(ans[u]) for u, _ in used), len(used))}")
        for q in ("speaker", "problem", "stance", "promo"):
            print(f"   {q}: {dict(collections.Counter(ans[u][q] for u, _ in used))}")
    bad = {i for u, k in key["statements"].items() if k["group"] == "dossier" and complete(ans.get(u, {})) and not valid(ans[u]) for i in k["signal_ids"]}
    print("evidence gate after removing rejected statements:")
    for o in db.execute("SELECT id, title FROM opportunities WHERE run_id=2 AND outcome IS NOT NULL ORDER BY id"):
        rows = [dict(r) for r in db.execute("SELECT s.* FROM opportunity_signals x JOIN signals s ON s.id=x.signal_id WHERE x.opportunity_id=? AND x.kept=1", (o["id"],))]
        before, after = outcome.count_evidence(rows), outcome.count_evidence([r for r in rows if r["id"] not in bad])
        print(f"   {o['title'][:50]:50} authors {before['authors']}->{after['authors']} threads {before['threads']}->{after['threads']} "
              f"gate {outcome.enough_evidence(before)}->{outcome.enough_evidence(after)}")

if (ans := load("pairs")) is not None:
    got = {s: collections.Counter(ans[u]["same"] for u, k in key["pairs"].items() if k["stratum"] == s and ans.get(u, {}).get("same"))
           for s in ("grouped", "lookalike", "random")}
    for s, c in got.items():
        print(s, dict(c))
    g = got["grouped"]
    print("pair precision, unsure left out:", share(g["same"], g["same"] + g["different"]))
    print("pair precision, unsure counted as wrong:", share(g["same"], sum(g.values())))
    pool = key["pools"]
    size = {"grouped": pool["grouped_pairs"], "lookalike": min(400, pool["apart_pairs"]), "random": pool["apart_pairs"] - min(400, pool["apart_pairs"])}
    est = {s: size[s] * (got[s]["same"] / sum(got[s].values()) if got[s] else 0) for s in size}
    if sum(est.values()):
        print(f"estimated pair recall {est['grouped'] / sum(est.values()):.0%} (very rough: a single missed random pair moves it by hundreds of pairs)")

if (ans := load("matching")) is not None:
    pred = json.loads((data / "match_predictions.json").read_text())["predictions"]
    posts = lambda oid: {r[0] for r in db.execute("SELECT s.post_id FROM opportunity_signals x JOIN signals s ON s.id=x.signal_id WHERE x.opportunity_id=? AND x.kept=1", (oid,))}
    title = dict(db.execute("SELECT id, title FROM opportunities"))
    tp, fp, fn, unsure, fresh = [], [], [], [], []
    for a, p in pred.items():
        ref = ans.get(a, {}).get("match")
        if not ref:
            continue
        if "unsure" in ref:
            unsure.append((a, "reference"))
            continue
        ref = {r for r in ref if r != "none"}
        for b in set(p["matches"]) | ref:
            how = p["matches"].get(b, "missed")
            (tp if b in ref and b in p["matches"] else fp if b in p["matches"] else fn).append((a, b, how))
            if b in ref:
                fresh.append((a, b, len(posts(int(b)) - posts(int(a)))))
        if p["confidence"] == "uncertain":
            unsure.append((a, "proposal"))
    print(f"matches found {len(tp)}, false merges {len(fp)}, missed {len(fn)}, uncertain {len(unsure)}")
    print("precision", share(len(tp), len(tp) + len(fp)), "| recall", share(len(tp), len(tp) + len(fn)))
    for name, rows in (("false merge", fp), ("missed", fn)):
        for a, b, how in rows:
            print(f"   {name} ({how}): {title[int(a)]}  <->  {title[int(b)]}")
    for how in ("shared_statement", "shared_post", "proposed"):
        print(f"   by {how}: right {sum(h == how for *_, h in tp)}, wrong {sum(h == how for *_, h in fp)}")
    print(f"reference matches with no new thread in run 2 (same evidence, not confirmation): {sum(n == 0 for *_, n in fresh)} of {len(fresh)}")
