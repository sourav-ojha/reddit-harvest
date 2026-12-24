"""Store the owner's exported labels apart from all model output, once, read-only, with checksums.
  .venv/bin/python docs/phase1.5/scripts/lock_labels.py FOLDER_WITH_EXPORTS [DESTINATION, default data/phase1.5/labels]
  .venv/bin/python docs/phase1.5/scripts/lock_labels.py --verify [DESTINATION]"""
import hashlib, json, sys, time
from pathlib import Path

DATA = Path("data/phase1.5")
FROZEN = DATA / "prelabel_checksums.json"          # sample key, predictions, pages and scoring script as they were before labelling
FIELDS = {"statements": {"speaker": {"first_hand", "observer", "seller", "unsure"}, "problem": {"yes", "no", "unsure"},
                         "stance": {"has", "rejects", "neither"}, "promo": {"yes", "no", "unsure"}},
          "pairs": {"same": {"same", "different", "unsure"}}, "matching": {"match": None}}
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()


def problems(kind, export, key):
    out = []
    if export.get("kind") != kind or export.get("stamp") != key["files"][kind]["stamp"]:
        return [f"{kind}: file was made for a different page or sample"]
    ids = ({u for u in key[kind]} if kind in key else
           set(json.loads((DATA / "match_predictions.json").read_text())["predictions"]))
    answers = export.get("answers", {})
    if extra := set(answers) - ids:
        out.append(f"{kind}: unknown items {sorted(extra)[:5]}")
    for u in sorted(ids):
        for q, allowed in FIELDS[kind].items():
            v = answers.get(u, {}).get(q)
            if not v or (allowed and v not in allowed):
                out.append(f"{kind}: item {u} has no valid answer for '{q}'")
    return out


def verify(dest):
    manifest = json.loads((dest / "LOCK.json").read_text())
    bad = [n for n, h in manifest["labels"].items() if sha(dest / n) != h]
    bad += [n for n, h in json.loads(FROZEN.read_text()).items() if sha(n) != h]
    print("lock intact" if not bad else f"CHANGED: {bad}")
    return not bad


def lock(source, dest):
    if (dest / "LOCK.json").exists():
        sys.exit("already locked; labels are not overwritten")
    changed = [n for n, h in json.loads(FROZEN.read_text()).items() if sha(n) != h]
    if changed:
        sys.exit(f"sample or scoring changed since it was frozen: {changed}")
    key = json.loads((DATA / "labelling_key.json").read_text())
    raw, wrong = {}, []
    for kind in FIELDS:
        f = source / f"labels-{kind}.json"
        if not f.exists():
            wrong.append(f"{kind}: {f.name} not found")
            continue
        raw[f.name] = f.read_bytes()
        wrong += problems(kind, json.loads(raw[f.name]), key)
    if wrong:
        sys.exit("not locked:\n" + "\n".join(wrong[:20]) + (f"\n... {len(wrong) - 20} more" if len(wrong) > 20 else ""))
    dest.mkdir(parents=True, exist_ok=True)
    manifest = {"locked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "prelabel": sha(FROZEN), "labels": {}}
    for name, data in raw.items():                  # exactly the bytes exported
        (dest / name).write_bytes(data)
        (dest / name).chmod(0o444)
        manifest["labels"][name] = hashlib.sha256(data).hexdigest()
    (dest / "LOCK.json").write_text(json.dumps(manifest, indent=1))
    (dest / "LOCK.json").chmod(0o444)
    print(json.dumps(manifest, indent=1))


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "--verify":
        sys.exit(0 if verify(Path(args[1]) if len(args) > 1 else DATA / "labels") else 1)
    if not args:
        sys.exit(__doc__)
    lock(Path(args[0]), Path(args[1]) if len(args) > 1 else DATA / "labels")
