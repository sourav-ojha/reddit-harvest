"""Outcomes and the Markdown report. Written by code from stored rows; no model call."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from ..normalize import reddit_url
from ..timeutil import iso
from . import outcome
from .stages import Ctx

HEAD = {"SHORTLIST": "Shortlist", "RESEARCH FURTHER": "Research further", "REJECT": "Rejected"}


def md(x: Any) -> str:
    """Text from posts and pages must not be able to break or restyle the report."""
    t = " ".join(str(x or "").split())
    for ch in "\\`*_[]<>|#":
        t = t.replace(ch, "\\" + ch)
    return t


def finish(c: Ctx, out_dir: Path, status: str, reason: str | None) -> Path:
    """Derive and store the outcomes, then write the report. Safe to repeat."""
    ev, sk = c.repo.engine_outputs(c.id, "evaluate"), c.repo.engine_outputs(c.id, "skeptic")
    chosen = set(c.repo.engine_outputs(c.id, "plan:research").get("plan", {}).get("units", {}))
    rows = []
    for o in c.repo.engine_opportunities(c.id):
        if o["cluster_key"] not in chosen:
            continue
        st = c.repo.engine_statements(o["id"])
        e = (ev.get(o["cluster_key"]) or {}).get("evaluation")
        rows.append({**o, "statements": st, "evaluation": e, "skeptic": sk.get(o["cluster_key"]),
                     "decision": outcome.decide(o["evidence"], e, sk.get(o["cluster_key"]), [s for s in st if s["class"] == "external"])})
    rows = outcome.rank(rows, c.cfg.max_opportunities)
    with c.repo.engine_tx():
        for n, r in enumerate(rows, 1):
            c.repo.engine_update_opportunity(r["id"], outcome=r["decision"]["outcome"], outcome_json={**r["decision"], "rank": n})
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"run-{c.id:04}.md"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(render(c, rows, status, reason), encoding="utf-8")
    os.replace(tmp, path)
    return path


def render(c: Ctx, rows: list[dict], status: str, reason: str | None) -> str:
    short = [r for r in rows if r["decision"]["outcome"] == "SHORTLIST"]
    L = [f"# Product opportunities: {md(c.run['project'])}, run {c.id}", "", f"**Objective:** {md(c.run['objective'])}", "",
         f"**Status:** {status}" + (f" ({md(reason)})" if reason else "") + f" · {iso(c.svc._now())}", "", "## Result", ""]
    if short:
        L.append(f"**{len(short)} shortlisted** out of at most {c.cfg.max_opportunities}.")
    else:
        L.append("**No opportunity met the shortlist criteria in this run.** The list is not filled up to reach a number.")
    if rows:
        L += ["", "| # | Opportunity | Outcome | Authors | Threads | Main point |", "|---|---|---|---|---|---|"]
        for n, r in enumerate(rows, 1):
            d, e = r["decision"], r["evidence"]
            point = (d["reasons"] or d["missing"] or [(r["evaluation"] or {}).get("summary", "")])[0]
            L.append(f"| {n} | {md(r['title'])} | **{d['outcome']}** | {e['authors']} | {e['threads']} | {md(point)} |")
    L += ["", "How to read references: **S** = statement in a stored discussion, **E** = external source, **I** = inference, **A** = assumption. "
          "Authors and threads are independent ones: a person counts once.", ""]
    for n, r in enumerate(rows, 1):
        L += _opportunity(c, n, r)
    L += _misses(c, {r["id"] for r in rows}) + _process(c) + _cost(c)
    return "\n".join(L) + "\n"


def _refs(refs: list[str]) -> str:
    return " " + "".join(f"[{r}]" for r in refs) if refs else ""


def _opportunity(c: Ctx, n: int, r: dict) -> list[str]:
    d, e, ev, st = r["decision"], r["evidence"], r["evaluation"], r["statements"]
    L = [f"## {n}. {md(r['title'])}", "", f"**{d['outcome']}**", "", f"**Problem.** {md(r['problem'])}", "", f"**Customer.** {md(r['customer'])}", ""]
    if ev:
        L += [f"**Smallest sellable version.** {md(ev['product_concept'])}", "", f"**Assessment.** {md(ev['summary'])}", ""]
    if d["reasons"]:
        L += ["**Why rejected**", ""] + [f"- {md(x)}" for x in d["reasons"]] + [""]
    if d["missing"]:
        L += ["**What is missing**", ""] + [f"- {md(x)}" for x in d["missing"]] + [""]
    if ev:
        L += ["| Dimension | Rating | Why |", "|---|---|---|"]
        L += [f"| {outcome.LABEL[k]} | {ev[k]['band']} | {md(ev[k]['reason'])}{_refs(ev[k]['refs'])} |" for k in outcome.MARKET]
        L += [f"| {outcome.LABEL['maintenance']} | {ev['maintenance']['level'].replace('_', ' ')} | {md(ev['maintenance']['reason'])} |",
              f"| Buildable by a small team | {ev['build_fit']['value']} | {md(ev['build_fit']['reason'])}{_refs(ev['build_fit']['refs'])} |", "",
              f"**Revenue model.** {md(ev['revenue_model'])}", "", f"**Cheapest test.** {md(ev['cheapest_test'])}", "",
              f"**What would end it.** {md(ev['what_would_change'])}", ""]
    if r["skeptic"]:
        L += ["**Objections**", ""] + ([f"- {o['severity'].capitalize()}: {md(o['text'])}{_refs(o['refs'])}" for o in r["skeptic"]["objections"]]
                                       or ["- None raised."]) + [""]
    L += [f"**Evidence from discussions.** {e['authors']} independent first-hand authors, {e['threads']} threads, {e['communities']} communities, "
          f"{e['weeks']} weeks. {e['against']} disagree. {e['stated_payment']} mention paying.", ""]
    sig = {s["id"]: s for s in c.repo.engine_opportunity_signals(r["id"])}
    for s in [s for s in st if s["class"] == "source"][:15]:
        g = sig[s["signal_id"]]
        link = f" ([r/{g['community']}]({reddit_url(g['permalink'])}))" if g["permalink"] else f" (r/{g['community']})"
        L.append(f"- [{s['ref']}] {'Against: ' if g['stance'] == 'against' else ''}“{md(s['text'])}”{link}")
    if (k := sum(s["class"] == "source" for s in st)) > 15:
        L.append(f"- … and {k - 15} more stored with the run")
    ext = [s for s in st if s["class"] == "external"]
    if ext:
        L += ["", "**External research** (code checked that each link was seen during research; excerpts are quoted by the model and not checked)", ""] + [f"- [{s['ref']}] {md(s['text'])} ([source]({s['url'].replace(')', '%29')})) “{md(s['excerpt'])}”" for s in ext]
    res = c.repo.engine_outputs(c.id, "research").get(r["cluster_key"])
    if res and res["not_found"]:
        L += ["", "**Searched for, not found:** " + "; ".join(md(x) for x in res["not_found"])]
    inf, ass = [s for s in st if s["class"] == "inference"], [s for s in st if s["class"] == "assumption"]
    if inf:
        L += ["", "**Inference** (conclusions, not facts)", ""] + [f"- [{s['ref']}] {md(s['text'])}{_refs(s['refs'])}" for s in inf]
    if ass:
        L += ["", "**Assumptions** (unproven)", ""] + [f"- [{s['ref']}] {md(s['text'])} Test: {md(s['excerpt'])}" for s in ass]
    return L + [""]


def _misses(c: Ctx, shown: set[int]) -> list[str]:
    rest = [o for o in c.repo.engine_opportunities(c.id) if o["id"] not in shown]
    if not rest:
        return []
    rest.sort(key=lambda o: (-o["evidence"]["threads"], -o["evidence"]["authors"], o["id"]))
    return ["## Not investigated", "", f"{len(rest)} further problems had too little independent evidence, or fell below this run's research limit. Closest:", "",
            "| Problem | Authors | Threads |", "|---|---|---|"] + [
        f"| {md(o['title'])} | {o['evidence']['authors']} | {o['evidence']['threads']} |" for o in rest[:10]] + [""]


def _process(c: Ctx) -> list[str]:
    out = {s: c.repo.engine_outputs(c.id, s) for s in ("collect", "triage", "deepen", "extract", "cluster", "verify", "research")}
    tri = [r for o in out["triage"].values() for r in o["results"]]
    bad_q, bad_l = sum(o["quotes_rejected"] for o in out["extract"].values()), sum(o["links_rejected"] for o in out["research"].values())
    L = ["## How this was produced", "",
         f"- Communities: {', '.join('r/' + md(s) for s in c.cfg.subreddits)}; posts of the last {c.cfg.window_days} days.",
         f"- Newly collected posts: {sum(o['posts'] for o in out['collect'].values())}." + ("" if c.cfg.collect else " Collection was switched off; stored posts only."),
         f"- {len(tri)} posts screened → {sum(len(u) for k, u in _units(c, 'extract').items() if k in out['extract'])} read closely → "
         f"{len(c.repo.engine_signals(c.id))} statements → {len(c.repo.engine_opportunities(c.id))} problems → {len(out['research'])} researched.",
         f"- Rejected by code: {bad_q} quote{'s' * (bad_q != 1)} not found in the original text, {bad_l} link{'s' * (bad_l != 1)} the model never opened or saw."]
    if (n := sum(o["left_out"] for o in out["cluster"].values())):
        L.append(f"- {n} statements were not compared because the limit of {c.cfg.max_signals} was reached.")
    if (n := sum(r["injection_suspected"] for r in tri)):
        L.append(f"- {n} posts looked like attempts to instruct the model.")
    pr = c.repo.engine_problems(c.id)
    if pr:
        L += ["", "**Problems during the run**", "", "| Stage | Items | What happened | Example |", "|---|---|---|---|"]
        what = {"source_unavailable": "archive did not answer; stored data used", "budget": "stage limit or run limit reached, not started"}
        L += [f"| {p['stage']} | {p['items']} | {what.get(p['error_class'], p['status'] + ': ' + str(p['error_class']))} | {md((p['example'] or '')[:160])} |" for p in pr]
    return L + [""]


def _units(c: Ctx, stage: str) -> dict:
    return c.repo.engine_outputs(c.id, f"plan:{stage}").get("plan", {}).get("units", {})


def _cost(c: Ctx) -> list[str]:
    use, sp = c.repo.engine_usage(c.id), c.repo.engine_spend(c.id)
    L = ["## Usage", "", f"**${sp['settled_usd']:.2f} list-price equivalent** of a ${c.run['budget_usd']:.2f} limit. This is what the tokens would cost on the paid API. "
         "The run used the Claude subscription, so it was not billed."]
    if sp["unknown_cost_usd"]:
        L.append(f"${sp['unknown_cost_usd']:.2f} of it belongs to calls whose real cost is unknown and is counted at the maximum.")
    if use:
        L += ["", "| Stage | Calls | Answered | Input tokens | Output tokens | List-price equivalent |", "|---|---|---|---|---|---|"]
        L += [f"| {u['stage']} | {u['calls']} | {u['ok']} | {u['tokens_in']:,} | {u['tokens_out']:,} | ${u['cost_usd']:.2f} |" for u in use]
    a, b = c.repo.engine_quota(c.id)
    if b:
        L += ["", "**Subscription windows** (first and last call of the run, including any other use at the same time): " + "; ".join(
            f"{w.replace('_', ' ')} {(a.get(w) or v)['used']:.0%} → {v['used']:.0%}" for w, v in b.items() if v.get("used") is not None)]
    return L
