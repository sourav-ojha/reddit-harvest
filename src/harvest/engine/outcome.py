"""Rules, not judgement: counting independent evidence, checking references, deriving the outcome, ranking."""
from __future__ import annotations

from typing import Any

MARKET = ("problem_demand", "commercial_intent", "differentiation", "distribution", "monetization")
LABEL = {"problem_demand": "Problem demand", "commercial_intent": "Commercial intent", "differentiation": "Competitive differentiation",
         "distribution": "Distribution feasibility", "monetization": "Monetization potential", "maintenance": "Maintenance requirements"}
GATE = {"threads": 3, "authors": 5, "spread": 2}        # spread: communities or calendar weeks
NEAR = {"threads": 2, "authors": 3}                     # below this, a problem is not investigated at all
WEEK = 7 * 86400


def count_evidence(signals: list[dict[str, Any]]) -> dict[str, int]:
    """Independent voices. Each known author counts once, in the first thread they appear in; posting the same complaint
    in five places is still one person."""
    voices: dict[str, dict] = {}
    for s in sorted(signals, key=lambda s: (s["said_at"] or 0, s["id"])):
        if s["stance"] == "supports" and s["role"] == "first_hand" and s["certainty"] == "clear" and s["author_key"]:
            voices.setdefault(s["author_key"], s)
    v = list(voices.values())
    return {"signals": len(signals), "authors": len(v), "threads": len({s["post_id"] for s in v}),
            "communities": len({s["community"] for s in v}), "weeks": len({(s["said_at"] or 0) // WEEK for s in v}),
            "against": len({s["author_key"] or s["item_id"] for s in signals if s["stance"] == "against"}),
            "stated_payment": len({s["author_key"] for s in signals if s["payment"] in ("paying", "would_pay") and s["author_key"]
                                   and s["role"] == "first_hand"})}


def enough_evidence(e: dict[str, int]) -> bool:
    return e["threads"] >= GATE["threads"] and e["authors"] >= GATE["authors"] and max(e["communities"], e["weeks"]) >= GATE["spread"]


def worth_investigating(e: dict[str, int]) -> bool:
    return e["threads"] >= NEAR["threads"] and e["authors"] >= NEAR["authors"]


def clean_evaluation(ev: dict[str, Any], valid: set[str]) -> dict[str, Any]:
    """A rating that cites nothing real becomes unknown; an inference that rests on nothing becomes an assumption."""
    out = dict(ev)
    for k in MARKET:
        refs = [r for r in ev[k]["refs"] if r in valid]
        out[k] = {**ev[k], "refs": refs}
        if not refs and ev[k]["band"] != "unknown":
            out[k] |= {"band": "unknown", "reason": f"Rated {ev[k]['band']} without citing evidence: {ev[k]['reason']}"}
    p = ev["core_function_prohibited"]
    refs = [r for r in p["refs"] if r in valid and r.startswith("E")]
    out["core_function_prohibited"] = {**p, "refs": refs} | ({"value": "unknown"} if p["value"] == "yes" and not refs else {})
    good, loose = [], []
    for i in ev["inferences"]:
        refs = [r for r in i["refs"] if r in valid]
        (good if refs else loose).append({**i, "refs": refs})
    out["inferences"] = good
    out["assumptions"] = list(ev["assumptions"]) + [{"text": i["text"], "how_to_test": "Not specified"} for i in loose]
    return out


def clean_objections(sk: dict[str, Any], valid: set[str]) -> dict[str, Any]:
    out = []
    for o in sk["objections"]:
        refs = [r for r in o["refs"] if r in valid]
        out.append({**o, "refs": refs, "severity": "serious" if o["severity"] == "fatal" and not refs else o["severity"]})
    return {"objections": out}


def decide(evidence: dict[str, int], ev: dict | None, skeptic: dict | None, facts: list[dict]) -> dict[str, Any]:
    """REJECT, SHORTLIST or RESEARCH FURTHER. Missing payment evidence can block a shortlist but never causes a rejection."""
    if ev is None:
        why = "market research" if not facts else "evaluation"
        return {"outcome": "RESEARCH FURTHER", "reasons": [], "missing": [f"The {why} did not complete in this run"], "strength": 0}
    bands = {k: ev[k]["band"] for k in MARKET}
    reasons = []
    if ev["maintenance"]["level"] == "high":
        reasons.append(f"Needs too much ongoing maintenance: {ev['maintenance']['reason']}")
    if ev["build_fit"]["value"] == "no":
        reasons.append(f"Not realistic for one person or a small team: {ev['build_fit']['reason']}")
    if ev["core_function_prohibited"]["value"] == "yes":
        reasons.append(f"Rules prohibit the core function: {ev['core_function_prohibited']['reason']}")
    weak = [k for k in MARKET if k != "commercial_intent" and bands[k] == "weak"]
    if len(weak) >= 2:
        reasons += [f"{LABEL[k]} is weak: {ev[k]['reason']}" for k in weak]
    strength = sum((b == "strong") - (b == "weak") for b in bands.values())
    if reasons:
        return {"outcome": "REJECT", "reasons": reasons, "missing": [], "strength": strength}
    missing = []
    if not enough_evidence(evidence):
        missing.append(f"More independent evidence: {evidence['threads']} threads and {evidence['authors']} first-hand authors so far; at least "
                       f"{GATE['threads']} threads and {GATE['authors']} authors needed, from 2 communities or weeks")
    missing += [f"{LABEL[k]} is {bands[k]}: {ev[k]['reason']}" for k in MARKET if bands[k] in ("weak", "unknown")]
    if not evidence["stated_payment"] and not any(f.get("kind", f.get("topic")) == "price" for f in facts):
        missing.append("Proof that anyone pays: no sourced price for a comparable product and no stated payment")
    if ev["maintenance"]["level"] == "unknown":
        missing.append("Maintenance effort is unknown")
    if ev["build_fit"]["value"] == "unknown":
        missing.append("Unclear whether one person can build it")
    if skeptic is None:
        missing.append("The critical review did not complete in this run")
    else:
        missing += [f"Open objection: {o['text']}" for o in skeptic["objections"] if o["severity"] == "fatal"]
    return {"outcome": "RESEARCH FURTHER" if missing else "SHORTLIST", "reasons": [], "missing": missing, "strength": strength}


ORDER = {"SHORTLIST": 0, "RESEARCH FURTHER": 1, "REJECT": 2}


def rank(rows: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Best first. The limit is a ceiling: nothing is moved up to reach it."""
    rows = sorted(rows, key=lambda r: (ORDER[r["decision"]["outcome"]], len(r["decision"]["missing"]), -r["decision"]["strength"],
                                       -r["evidence"]["threads"], -r["evidence"]["authors"], r["id"]))
    n = 0
    for r in rows:
        if r["decision"]["outcome"] == "SHORTLIST":
            n += 1
            if n > limit:
                r["decision"] = {**r["decision"], "outcome": "RESEARCH FURTHER", "missing": [f"Qualified, but below the limit of {limit} for this run"]}
    return rows
