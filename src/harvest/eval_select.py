"""Deterministic stratified selection of an evaluation set (Research Quality v1, C1). Pure functions, no I/O.

Why not 'newest first': the production labels were all taken from the newest, least-discussed posts. The set has to cover
the whole stored window, every source, every engagement level, different post shapes and different kinds of content.

Method (greedy balanced selection): each candidate is scored by how much unfilled quota its strata still have across all
dimensions; the highest-need candidate is taken, ties broken by a seeded random jitter. The same seed and the same pool
always give the same set. Targets that the data cannot meet are reported, never padded."""
from __future__ import annotations

import hashlib
import random
import re
from collections import Counter
from typing import Any

SELECTOR_VERSION = "eval-select-v1"

ENG_BANDS = ("0", "1-4", "5-19", "20+")
BODY_BANDS = ("empty", "short", "medium", "long")
DIMS = ("source", "date", "eng", "body", "hint", "comments")

# Heuristic content hints. They only steer sampling toward variety; they are NOT labels and are never used as truth.
_HINTS: list[tuple[str, re.Pattern[str]]] = [
    ("launch", re.compile(
        r"\b(i built|i made|i created|i developed|we built|we made|introducing|just launched|launched|released|show hn|"
        r"open[- ]source|check (it )?out|feedback (welcome|appreciated)|my (new )?(app|extension|plugin|tool)|v\d+\.\d+)\b", re.I)),
    ("migration", re.compile(
        r"\b(alternative|alternatives|switch(ed|ing)? (from|to)|moving (from|to)|migrat\w*|replac(e|ing)|leaving)\b", re.I)),
    ("pricing", re.compile(r"\b(price|pricing|paywall|subscription|free (plan|tier)|limit|billing|cost)\b", re.I)),
    ("complaint", re.compile(
        r"\b(annoying|frustrat\w*|hate|broken|bug|doesn't work|disappointed|worst|sucks|unusable|problem|issue)\b", re.I)),
    ("question", re.compile(r"\?\s*$|^\s*(how|what|which|is there|are there|can i|can you|does|do you|anyone|has anyone)\b", re.I)),
    ("adoption", re.compile(r"\b(i use|i've been using|been using|using it|my setup|daily driver)\b", re.I)),
    ("workflow", re.compile(r"\b(workflow|my vault|how i|template|automation|stack)\b", re.I)),
]


def hint_type(title: str | None, body: str | None) -> str:
    text_t, text_b = title or "", (body or "")[:1500]
    for name, rx in _HINTS:
        if rx.search(text_t) or rx.search(text_b):
            return name
    return "other"


def eng_band(comments: int | None) -> str:
    c = comments or 0
    return "0" if c == 0 else "1-4" if c < 5 else "5-19" if c < 20 else "20+"


def body_band(body: str | None) -> str:
    n = len((body or "").strip())
    return "empty" if n == 0 else "short" if n < 300 else "medium" if n < 1500 else "long"


def date_band(ts: int | None, lo: int, hi: int, k: int) -> str:
    if hi <= lo:
        return "d1"
    i = min(k - 1, int((((ts or lo) - lo) / (hi - lo + 1)) * k))
    return f"d{i + 1}"


def content_hash(title: str | None, body: str | None) -> str:
    return hashlib.sha256(f"{title or ''}\n\n{body or ''}".encode()).hexdigest()


def default_targets(n: int, sources: dict[str, int], date_bands: int = 4) -> dict[str, dict[str, int]]:
    """Targets for n items. Sources: equal share, capped by availability, the remainder redistributed."""
    share: dict[str, int] = {}
    left, open_ = n, dict(sources)
    while left > 0 and open_:
        each = max(1, left // len(open_))
        for s in sorted(open_):
            take = min(each, open_[s] - share.get(s, 0), left)
            share[s] = share.get(s, 0) + take
            left -= take
            if share[s] >= open_[s]:
                open_.pop(s, None)
            if left <= 0:
                break
    per_date = n // date_bands
    return {
        "source": share,
        "date": {f"d{i + 1}": per_date for i in range(date_bands)},
        "eng": {"0": round(n * 0.23), "1-4": round(n * 0.27), "5-19": round(n * 0.30), "20+": round(n * 0.20)},
        "body": {"empty": round(n * 0.08), "short": round(n * 0.25), "medium": round(n * 0.40), "long": round(n * 0.27)},
        "hint": {"launch": round(n * 0.14), "question": round(n * 0.10), "complaint": round(n * 0.10),
                 "workflow": round(n * 0.10), "pricing": round(n * 0.07), "migration": round(n * 0.05),
                 "adoption": round(n * 0.05), "other": round(n * 0.20)},
        "comments": {"yes": round(n * 0.2), "no": n},        # 'yes' means: take as many posts with stored comments as exist
    }


def _strata(p: dict[str, Any], windows: dict[str, tuple[int, int]], bands: int) -> dict[str, str]:
    """The date band is relative to the post's OWN source window: obsidianmd, software and selfhosted only hold a few days
    of posts, so a global calendar split would make 'covers the window' impossible for them."""
    lo, hi = windows[p["subreddit_lc"]]
    return {
        "source": p["subreddit_lc"],
        "date": date_band(p.get("created_utc"), lo, hi, bands),
        "eng": eng_band(p.get("num_comments")),
        "body": body_band(p.get("selftext")),
        "hint": hint_type(p.get("title"), p.get("selftext")),
        "comments": "yes" if (p.get("comments_stored_n") or 0) > 0 else "no",
    }


def select_items(pool: list[dict[str, Any]], existing_ids: set[str], n: int, existing_target: int, seed: int,
                 targets: dict[str, dict[str, int]] | None = None, date_bands: int = 4,
                 must_include: dict[str, str] | None = None) -> dict[str, Any]:
    """Pick n posts. Returns {items: [{post, stratum, reason, from_existing}], targets, strata_counts, unmet, notes}."""
    if not pool:
        return {"items": [], "targets": {}, "unmet": {}, "notes": ["empty candidate pool"]}
    n = min(n, len(pool))
    lo = min(p["created_utc"] or 0 for p in pool)
    hi = max(p["created_utc"] or 0 for p in pool)
    sources = Counter(p["subreddit_lc"] for p in pool)
    windows: dict[str, tuple[int, int]] = {}
    for src in sources:
        ts = [p["created_utc"] or 0 for p in pool if p["subreddit_lc"] == src]
        windows[src] = (min(ts), max(ts))
    tg = default_targets(n, dict(sources), date_bands)
    if targets:
        for dim, vals in targets.items():
            tg[dim] = dict(vals)
    # comments: 'yes' target = every post with stored comments that exists, up to the quota
    have_comments = sum(1 for p in pool if (p.get("comments_stored_n") or 0) > 0)
    tg["comments"] = {"yes": min(have_comments, max(tg["comments"].get("yes", 0), 1)), "no": n}
    rng = random.Random(seed)
    cand = []
    for p in sorted(pool, key=lambda x: x["id"]):
        cand.append({"post": p, "stratum": _strata(p, windows, date_bands), "jitter": rng.random(), "existing": p["id"] in existing_ids})
    counts: dict[str, Counter] = {d: Counter() for d in DIMS}
    chosen: list[dict[str, Any]] = []

    weight = {"source": 1.5, "date": 1.0, "eng": 1.0, "body": 0.7, "hint": 0.7, "comments": 3.0}   # comments: rare, take them

    def need(dim: str, val: str) -> float:
        """>0 while the stratum's quota is unfilled; negative once it is full, so full strata stop attracting picks."""
        t = tg.get(dim, {}).get(val, 0)
        if not t:
            return 0.0
        rem = t - counts[dim][val]
        return weight[dim] * (rem / t) if rem > 0 else -weight[dim] * 1.5

    def pick(candidates: list[dict[str, Any]], k: int, tag: str) -> None:
        pool_left = list(candidates)
        while pool_left and k > 0:
            best, best_score = None, float("-inf")
            for c in pool_left:
                s = sum(need(d, c["stratum"][d]) for d in DIMS) + c["jitter"] * 1e-3
                if s > best_score:
                    best, best_score = c, s
            assert best is not None
            fills = [f"{d}={best['stratum'][d]}" for d in DIMS if need(d, best["stratum"][d]) > 0]
            best["reason"] = (f"{tag}; fills " + ", ".join(fills)) if fills else f"{tag}; all quotas already met, variety pick"
            chosen.append(best)
            for d in DIMS:
                counts[d][best["stratum"][d]] += 1
            pool_left.remove(best)
            k -= 1

    forced = [c for c in cand if c["post"]["id"] in (must_include or {})]
    for c in forced:                                   # known failure cases are always tested, whatever the quotas say
        c["reason"] = f"forced: {must_include[c['post']['id']]}"
        chosen.append(c)
        for d in DIMS:
            counts[d][c["stratum"][d]] += 1
    existing_c = [c for c in cand if c["existing"] and c not in forced]
    pick(existing_c, max(0, min(existing_target - len([c for c in forced if c["existing"]]), len(existing_c))), "existing production label")
    # existing labels beyond existing_target are deliberately left out (the most redundant ones), not re-added as "new"
    pick([c for c in cand if not c["existing"] and c not in forced], n - len(chosen), "new post")

    achieved = {d: dict(counts[d]) for d in DIMS}
    unmet = {}
    for d in DIMS:
        for v, t in tg.get(d, {}).items():
            if d == "comments" and v == "no":
                continue
            got = counts[d].get(v, 0)
            if got < t:
                unmet.setdefault(d, {})[v] = {"target": t, "got": got,
                                              "available_in_pool": sum(1 for c in cand if c["stratum"][d] == v)}
    return {"items": chosen, "targets": tg, "achieved": achieved, "unmet": unmet, "forced": [c["post"]["id"] for c in forced],
            "pool_size": len(pool), "pool_by_source": dict(sources), "date_range": [lo, hi], "date_bands": date_bands,
            "source_windows": {k: list(v) for k, v in windows.items()},
            "notes": []}


def assign_splits(items: list[dict[str, Any]], n_test: int, seed: int) -> dict[str, str]:
    """Stratified dev/test split: the test set gets a proportional, evenly spread share of each source."""
    rng = random.Random(seed + 1)
    by_src: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        by_src.setdefault(it["stratum"]["source"], []).append(it)
    total = len(items)
    raw = {s: len(v) * n_test / total for s, v in by_src.items()}
    alloc = {s: int(r) for s, r in raw.items()}
    for s in sorted(raw, key=lambda s: (-(raw[s] - alloc[s]), s))[: n_test - sum(alloc.values())]:
        alloc[s] += 1
    out: dict[str, str] = {}
    eng_order = {b: i for i, b in enumerate(ENG_BANDS)}
    for s, group in by_src.items():
        group = sorted(group, key=lambda it: (eng_order[it["stratum"]["eng"]], it["stratum"]["hint"], rng.random()))
        t = min(alloc[s], len(group))
        test_idx = {min(len(group) - 1, int((j + 0.5) * len(group) / t)) for j in range(t)} if t else set()
        for i, it in enumerate(group):
            out[it["post"]["id"]] = "test" if i in test_idx else "dev"
    return out


def distribution(rows: list[dict[str, str]], dim: str) -> dict[str, int]:
    return dict(Counter(r[dim] for r in rows))
