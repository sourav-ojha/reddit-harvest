"""Metrics for the evaluation harness. Pure functions. Every rate is returned with its numerator and denominator and a
Wilson 95% interval, because the sets are small (60 items) and a bare percentage would overstate what we know."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

CONF_BINS = [(0.0, 0.3), (0.3, 0.5), (0.5, 0.7), (0.7, 1.01)]
MIN_BIN_N = 10


def wilson(k: int, n: int, z: float = 1.96) -> list[float] | None:
    if n <= 0:
        return None
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, centre - half) * 100, 1), round(min(1.0, centre + half) * 100, 1)]


def frac(k: int, n: int) -> dict[str, Any]:
    return {"k": k, "n": n, "pct": round(100 * k / n, 1) if n else None, "ci95_pct": wilson(k, n)}


def norm_tool(name: str, aliases: dict[str, str] | None = None) -> str:
    s = re.sub(r"[^a-z0-9.+#\- ]", "", str(name).lower()).strip()
    s = re.sub(r"\s+", " ", s)
    return (aliases or {}).get(s, s)


def tool_set(v: Any, aliases: dict[str, str] | None = None) -> set[str]:
    return {t for t in (norm_tool(x, aliases) for x in (v or [])) if t}


def shared_fields(ref_schema: dict[str, Any], run_schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Fields both schemas define with the same type (and, for enums, the same values). Only these are comparable."""
    out = {}
    for name, spec in ref_schema["fields"].items():
        other = run_schema["fields"].get(name)
        if not other or other["type"] != spec["type"]:
            continue
        if spec["type"] == "enum" and list(other["values"]) != list(spec["values"]):
            continue
        out[name] = spec
    return out


def _same(spec: dict[str, Any], a: Any, b: Any, aliases: dict[str, str] | None) -> bool:
    if spec["type"] == "list":
        return tool_set(a, aliases) == tool_set(b, aliases)
    return a == b


def field_diffs(schema: dict[str, Any], labels: list[dict[str, Any]], aliases: dict[str, str] | None = None) -> dict[str, list[Any]]:
    """Fields (bool, enum and list; free text and numbers are not compared) on which two or more label sets disagree."""
    out: dict[str, list[Any]] = {}
    for name, spec in schema["fields"].items():
        if spec["type"] not in ("bool", "enum", "list"):
            continue
        vals = []
        for lb in labels:
            v = lb.get(name)
            if v is None:
                continue
            vals.append(sorted(tool_set(v, aliases)) if spec["type"] == "list" else v)
        if len(vals) >= 2 and any(x != vals[0] for x in vals[1:]):
            out[name] = vals
    return out


def kappa(a: list[Any], b: list[Any]) -> float | None:
    n = len(a)
    if n == 0:
        return None
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return None if pe == 1 else round((po - pe) / (1 - pe), 3)


def score(ref_schema: dict[str, Any], run_schema: dict[str, Any], pairs: list[dict[str, Any]],
          aliases: dict[str, str] | None = None, evidence_field: str = "evidence_strength",
          confidence_field: str = "confidence", include_items: bool = True) -> dict[str, Any]:
    """pairs: [{post_id, ref: labels, ref_pos: bool, off_topic: bool|None, run: labels, run_pos: bool}] where both exist."""
    pos = ref_schema.get("positive_field")
    shared = shared_fields(ref_schema, run_schema)
    out: dict[str, Any] = {"items_scored": len(pairs), "positive_field": pos}
    if not pos or pos not in shared:
        return {**out, "error": f"positive field {pos!r} is not shared by the reference and run schemas: nothing comparable"}
    tp = sum(1 for p in pairs if p["ref_pos"] and p["run_pos"])
    fp = sum(1 for p in pairs if not p["ref_pos"] and p["run_pos"])
    fn = sum(1 for p in pairs if p["ref_pos"] and not p["run_pos"])
    tn = sum(1 for p in pairs if not p["ref_pos"] and not p["run_pos"])
    prec, rec = frac(tp, tp + fp), frac(tp, tp + fn)
    f1 = round(2 * tp / (2 * tp + fp + fn), 3) if (2 * tp + fp + fn) else None
    out["positive"] = {"confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn}, "precision": prec, "recall": rec, "f1": f1,
                       "agreement": frac(tp + tn, len(pairs)),
                       "kappa": kappa([p["ref_pos"] for p in pairs], [p["run_pos"] for p in pairs]),
                       "definition": "precision = TP/(TP+FP) = run positives the reference confirms; recall = TP/(TP+FN)"}
    fps = [p for p in pairs if not p["ref_pos"] and p["run_pos"]]
    out["off_topic_positives"] = {
        "run_positive_but_reference_negative": {"k": len(fps), "n": tp + fp},
        "of_which_flagged_off_topic_by_reviewer": sum(1 for p in fps if p.get("off_topic")),
        "definition": "run said signal, reference says not. The reviewer may additionally flag a reference-negative item as off-topic."}
    ref_pos_pairs = [p for p in pairs if p["ref_pos"]]
    fields: dict[str, Any] = {}
    for name, spec in shared.items():
        if name == pos or spec["type"] not in ("bool", "enum", "list"):
            continue
        rel = [p for p in ref_pos_pairs if p["ref"].get(name) is not None]
        k = sum(1 for p in rel if p["run_pos"] and p["run"].get(name) is not None and _same(spec, p["run"][name], p["ref"][name], aliases))
        entry: dict[str, Any] = {"agreement": frac(k, len(rel)), "type": spec["type"]}
        if spec["type"] == "enum":
            both = [p for p in rel if p["run_pos"] and p["run"].get(name) is not None]
            entry["kappa_when_both_positive"] = {"value": kappa([p["ref"][name] for p in both], [p["run"][name] for p in both]), "n": len(both)}
        fields[name] = entry
    out["per_field_agreement"] = {
        "definition": "denominator = items the reference marks positive and that define the field; a run that calls the item "
                      "negative or omits the field counts as a disagreement",
        "fields": fields}
    comparable = [n for n, s in shared.items() if s["type"] in ("bool", "enum", "list")]
    exact = sum(1 for p in pairs if all(_same(shared[n], p["run"].get(n), p["ref"].get(n), aliases) for n in comparable
                                        if p["ref"].get(n) is not None or p["run"].get(n) is not None))
    out["all_fields_exact"] = {"agreement": frac(exact, len(pairs)), "fields_compared": comparable}
    # tool-name extraction recall
    if "tools" in shared and shared["tools"]["type"] == "list":
        tot = found = got_total = got_ok = items_w = items_any = 0
        for p in ref_pos_pairs:
            ref_t, run_t = tool_set(p["ref"].get("tools"), aliases), tool_set(p["run"].get("tools"), aliases)
            if not ref_t:
                continue
            items_w += 1
            tot += len(ref_t)
            hit = len(ref_t & run_t)
            found += hit
            items_any += 1 if hit else 0
            got_total += len(run_t)
            got_ok += hit
        out["tool_extraction"] = {"recall_names": frac(found, tot), "items_with_any_reference_tool": items_w,
                                  "items_where_at_least_one_found": frac(items_any, items_w),
                                  "precision_names": frac(got_ok, got_total),
                                  "definition": "names normalised (lower-case, punctuation stripped, alias map); only items whose reference lists >=1 tool"}
    # evidence-strength agreement (exact and ordinal-weighted)
    ev = shared.get(evidence_field)
    if ev and ev["type"] == "enum":
        vals = list(ev["values"])
        rel = [p for p in ref_pos_pairs if p["ref"].get(evidence_field) is not None]
        both = [p for p in rel if p["run_pos"] and p["run"].get(evidence_field) is not None]
        k = sum(1 for p in rel if p["run_pos"] and p["run"].get(evidence_field) == p["ref"][evidence_field])
        wsum = sum(1 - abs(vals.index(p["run"][evidence_field]) - vals.index(p["ref"][evidence_field])) / max(1, len(vals) - 1) for p in both)
        out["evidence_strength"] = {
            "exact": frac(k, len(rel)),
            "ordinal_weighted": {"sum": round(wsum, 2), "n": len(rel), "pct": round(100 * wsum / len(rel), 1) if rel else None},
            "note": "ordinal weighting treats the enum order as an ordinal scale; missing run labels score 0",
            "confusion": dict(Counter(f"{p['ref'][evidence_field]} -> {p['run'].get(evidence_field) if p['run_pos'] else 'run:negative'}" for p in rel))}
    # confidence distribution and calibration
    cf = shared.get(confidence_field) or run_schema["fields"].get(confidence_field)
    if cf and cf["type"] == "float":
        withc = [p for p in pairs if isinstance(p["run"].get(confidence_field), (int, float))]
        vals = [float(p["run"][confidence_field]) for p in withc]
        bins = []
        for lo, hi in CONF_BINS:
            inb = [p for p in withc if lo <= float(p["run"][confidence_field]) < hi]
            ok = sum(1 for p in inb if p["run_pos"] == p["ref_pos"])
            b = {"range": [lo, min(hi, 1.0)], "items": len(inb), "correct_positive_decision": frac(ok, len(inb))}
            if len(inb) < MIN_BIN_N:
                b["too_small"] = True
            bins.append(b)
        out["confidence"] = {
            "items_with_confidence": len(withc),
            "min": min(vals) if vals else None, "max": max(vals) if vals else None,
            "mean": round(sum(vals) / len(vals), 3) if vals else None, "distinct_values": len(set(vals)),
            "bins": bins,
            "brier_positive_decision": round(sum((float(p["run"][confidence_field]) - (1.0 if p["run_pos"] == p["ref_pos"] else 0.0)) ** 2
                                                  for p in withc) / len(withc), 3) if withc else None,
            "limits": ("Confidence is only evidence-based if it varies with the evidence shown. Bins under "
                       f"{MIN_BIN_N} items are flagged too_small; with a few dozen items calibration cannot be established, "
                       "only checked for obvious nonsense (e.g. all values in one narrow band).")}
    if include_items:
        diffs = []
        for p in pairs:
            d = {}
            if p["ref_pos"] != p["run_pos"]:
                d[pos] = {"run": p["run_pos"], "reference": p["ref_pos"]}
            for n in comparable:
                if n == pos:
                    continue
                if (p["ref"].get(n) is not None or p["run"].get(n) is not None) and not _same(shared[n], p["run"].get(n), p["ref"].get(n), aliases):
                    d[n] = {"run": p["run"].get(n), "reference": p["ref"].get(n)}
            if d:
                diffs.append({"post_id": p["post_id"], "fields": d})
        out["disagreements"] = diffs
    return out
