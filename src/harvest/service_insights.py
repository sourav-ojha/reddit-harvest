"""Phases C and D (v2) service: entities, trends and rising terms, digest, report/export, tag management, finding actions.
Mixed into HarvestService."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from .normalize import reddit_url
from .store.repo_insights import ENTITY_KINDS
from .store.repo_ws import norm_tag
from .timeutil import iso

DAY = 86400
_WORD = re.compile(r"[a-z][a-z'\-]{2,}")
_POST_REF = re.compile(r"(?:/comments/|^)([a-z0-9]{5,10})(?:/|$)")
STOP = set("""a about above after again all also am an and any are aren't as at be because been before being below between both but by
can can't cannot could couldn't did didn't do does doesn't doing don't down during each few for from further get got had hadn't has hasn't
have haven't having he her here hers him his how i i'd i'll i'm i've if in into is isn't it it's its just like me more most my myself no nor
not now of off on once one only or other our out over own really same she should so some such than that that's the their them then there
these they this those through to too under until up us very want was wasn't we were weren't what when where which while who whom why will
with won't would you your yours yourself anyone anything someone something thing things know think need looking look make made using use
used help does way new best good getting going don im ive dont cant didnt also much many even still every always never maybe sure
please thanks thank hello hi hey etc let's lets""".split())


def _terms(title: str, body: str) -> set[str]:
    """Unigrams and bigrams of non-stop words, counted once per post (document frequency)."""
    toks = _WORD.findall(f"{title} {body}".lower())
    out: set[str] = set()
    prev: str | None = None
    for t in toks:
        if t in STOP or len(t) < 3:
            prev = None
            continue
        out.add(t)
        if prev:
            out.add(f"{prev} {t}")
        prev = t
    return out


def _clip(s: str | None, n: int) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


class InsightsService:
    # ================================================================================ entities ==
    def entity_add_mentions(self, project: str, entities: list[dict[str, Any]], actor: str = "claude") -> dict[str, Any]:
        """entities: [{kind: tool|competitor|price|persona|term, name, note?, mentions?: [{kind: post|comment, ref_id,
        sentiment?: positive|negative|neutral, quote?}]}]. Cited items must be stored locally; quotes are verified."""
        p, err = self._project(project)
        if err:
            return err
        saved, problems = [], []
        for e in entities:
            kind, name = e.get("kind"), " ".join(str(e.get("name") or "").split())[:80]
            if kind not in ENTITY_KINDS or not name:
                problems.append({"entity": e.get("name"), "problem": f"kind must be one of {', '.join(ENTITY_KINDS)} and name is required"})
                continue
            rows = []
            for m in e.get("mentions") or []:
                mk, ref = m.get("kind"), str(m.get("ref_id") or "")
                if mk not in ("post", "comment") or self.repo.item_text(mk, ref) is None:
                    problems.append({"entity": name, "mention": ref, "problem": "need kind post|comment and an item stored locally"})
                    continue
                if m.get("sentiment") not in (None, "positive", "negative", "neutral"):
                    problems.append({"entity": name, "mention": ref, "problem": "sentiment must be positive|negative|neutral"})
                    continue
                q = _clip(m.get("quote"), 500) or None
                rows.append({"kind": mk, "ref_id": ref, "sentiment": m.get("sentiment"), "quote": q,
                             "quote_verified": self.repo.verify_quote(mk, ref, q)})
            eid = self.repo.upsert_entity(p["id"], kind, name, e.get("note"))
            self.repo.add_entity_mentions(eid, rows)
            saved.append({"id": eid, "name": name, "mentions": len(rows)})
        if saved:
            self.repo.log(p["id"], actor, f"entities saved ({len(saved)})", ", ".join(s["name"] for s in saved))
        out: dict[str, Any] = {"saved": saved}
        if problems:
            out["problems"] = problems[:8]
        return out

    def entity_list(self, project: str, kind: str | None = None) -> dict[str, Any]:
        p, err = self._project(project)
        if err:
            return err
        ents = self.repo.project_entities(p["id"], kind)
        return {"project": p["name"], "entities": [
            {"id": e["id"], "kind": e["kind"], "name": e["name"], "note": e["note"], "mentions": e["mentions"],
             "positive": e["pos"] or 0, "negative": e["neg"] or 0, "neutral": e["neu"] or 0} for e in ents]}

    def entity_remove(self, entity_id: int, actor: str = "claude") -> dict[str, Any]:
        e = self.repo.get_entity(entity_id)
        if not e:
            return {"error": f"no entity {entity_id}"}
        self.repo.delete_entity(entity_id)
        self.repo.log(e["project_id"], actor, "entity removed", e["name"])
        return {"removed": True}

    # ================================================================================= trends ==
    def _live_subs(self, pid: int) -> list[str]:
        return [s["subreddit"] for s in self.repo.project_sources(pid) if s["role"] != "rejected"]

    def _anchor(self, subs: list[str]) -> int:
        """'Now' for trend windows: the newest stored post (archives lag), never later than the clock."""
        newest = self.repo.newest_post_ts(subs) if subs else None
        return min(self._now(), int(newest) + 1) if newest else self._now()

    def rising_terms(self, project: str, days: int = 7, base_days: int = 28, min_count: int = 3, limit: int = 15) -> dict[str, Any]:
        """Words and phrases that appear in more posts in the last `days` than in the `base_days` before: what is rising."""
        p, err = self._project(project)
        if err:
            return err
        return {"project": p["name"], **self._rising(self._live_subs(p["id"]), days, base_days, min_count, limit)}

    def _rising(self, subs: list[str], days: int, base_days: int, min_count: int, limit: int, min_history: int = 20) -> dict[str, Any]:
        """Compare only subreddits with enough stored posts in BOTH windows; otherwise a source whose history starts
        yesterday would make every common word look like it is surging. Excluded sources are reported."""
        if not subs:
            return {"terms": [], "recent_posts": 0, "base_posts": 0, "used": [], "excluded": []}
        anchor = self._anchor(subs)
        recent_from, base_from = anchor - days * DAY, anchor - (days + base_days) * DAY
        recent: list[set[str]] = []
        base: list[set[str]] = []
        used, excluded = [], []
        for sub in subs:
            r = self.repo.post_texts([sub], recent_from, anchor + 1)
            b = self.repo.post_texts([sub], base_from, recent_from)
            if len(r) >= min_history and len(b) >= min_history:
                used.append(sub)
                recent += [_terms(t, x) for t, x in r]
                base += [_terms(t, x) for t, x in b]
            else:
                excluded.append({"subreddit": sub, "recent_posts": len(r), "baseline_posts": len(b)})
        cr, cb = Counter(), Counter()
        for st in recent:
            cr.update(st)
        for st in base:
            cb.update(st)
        n_r, n_b = max(len(recent), 1), max(len(base), 1)
        scored = []
        for term, c in cr.items():
            if c < (min_count if " " in term else min_count + 2):  # single words are noisier than phrases
                continue
            ratio = (c / n_r) / ((cb.get(term, 0) + 0.5) / (n_b + 1))
            if ratio >= 1.5:
                scored.append({"term": term, "recent": c, "before": cb.get(term, 0), "ratio": round(ratio, 1),
                               "_k": ratio * math.log(c + 1) * (1.4 if " " in term else 1)})
        scored.sort(key=lambda x: -x["_k"])
        for sc in scored:
            sc.pop("_k")
        out = {"terms": scored[:limit], "recent_posts": len(recent), "base_posts": len(base), "used": used, "excluded": excluded,
               "window": f"last {days}d vs the {base_days}d before, ending {iso(anchor)}"}
        if not used:
            out["note"] = (f"no source has at least {min_history} stored posts in both windows; sync more history "
                           "(watch_add with a longer backfill) before reading trends")
        return out

    def trends(self, pid: int, days: int = 60) -> dict[str, Any]:
        subs = self._live_subs(pid)
        tid = self.repo._tid(pid)
        anchor = self._anchor(subs) if subs else self._now()
        start = anchor - days * DAY
        daily = {d["day"]: d for d in self.repo.daily_counts(subs, start, anchor + DAY, tid)}
        series = []
        d0 = (start // DAY) * DAY
        for i in range(days + 1):
            day = d0 + i * DAY
            r = daily.get(day, {})
            series.append({"day": day, "posts": r.get("posts", 0), "positives": r.get("positives") or 0})
        weekly = {}
        for r in self.repo.weekly_source_signal(subs, start, anchor + DAY, tid):
            weekly.setdefault(r["sub"], []).append(r)
        tagw: dict[str, list[dict[str, Any]]] = {}
        for r in self.repo.tag_weekly(pid, start, anchor + DAY):
            tagw.setdefault(r["name"], []).append(r)
        return {"anchor": anchor, "days": days, "series": series, "signal": weekly, "tags": tagw,
                "rising": self._rising(subs, 7, 28, 3, 15)}

    # ================================================================================== digest ==
    def project_digest(self, project: str, days: int = 7) -> dict[str, Any]:
        """What changed in the last `days` days: new posts per source, strongest new posts, findings and actions, rising terms."""
        p, err = self._project(project)
        if err:
            return err
        days = max(1, min(int(days), 90))
        pid = p["id"]
        subs = self._live_subs(pid)
        anchor = self._anchor(subs) if subs else self._now()
        after = anchor - days * DAY
        dp = self.repo.digest_posts(subs, after, anchor + 1, tid=self.repo._tid(pid), pid=pid) if subs else {"per_sub": [], "top": [], "unreviewed": 0}
        now = self._now()
        acts = self.repo.actions_changed_since(pid, now - days * DAY)
        open_actions = self.repo.project_actions(pid, "open")
        return {
            "project": p["name"], "days": days, "window": f"{iso(after)} to {iso(anchor)} (archive time, lags the clock)",
            "per_source": [{"subreddit": r["sub"], "posts": r["posts"], "removed": r["removed"] or 0} for r in dp["per_sub"]],
            "top_posts": [{"id": r["id"], "subreddit": r["subreddit"], "title": r["title"], "comments": r["num_comments"],
                           "pain_score": r["pain_score"], "takeaway": r["takeaway"]} for r in dp["top"]],
            "unreviewed_new_posts": dp["unreviewed"],
            "new_findings": [{"id": f["id"], "type": f["type"], "title": f["title"], "status": f["status"]}
                             for f in self.repo.findings_since(pid, now - days * DAY)],
            "actions_done": [a["title"] for a in acts["done"]], "actions_created": [a["title"] for a in acts["created"]],
            "overdue_actions": [a["title"] for a in open_actions if a["due"] and a["due"] < now],
            "due_next_7_days": [a["title"] for a in open_actions if a["due"] and now <= a["due"] < now + 7 * DAY],
            "rising_terms": self._rising(subs, days, 28, 3, 10)["terms"],
        }

    def digest_markdown(self, project: str, days: int = 7) -> str:
        d = self.project_digest(project, days)
        if "error" in d:
            return f"# {project}\n\n{d['error']}\n"
        L = [f"# Digest: {d['project']} (last {d['days']} days)", "", f"_Window: {d['window']}_", ""]
        L += ["## New posts per source", ""] + [f"- r/{r['subreddit']}: {r['posts']} posts ({r['removed']} removed)" for r in d["per_source"]]
        if not d["per_source"]:
            L.append("- none")
        L += ["", f"{d['unreviewed_new_posts']} new posts are still unreviewed.", "", "## Strongest new posts", ""]
        for t in d["top_posts"]:
            extra = f" (pain {t['pain_score']:.0f})" if t["pain_score"] is not None else ""
            L.append(f"- r/{t['subreddit']}: {_clip(t['title'], 110)}{extra}" + (f" — {t['takeaway']}" if t["takeaway"] else ""))
        L += ["", "## Findings added", ""] + ([f"- [{f['type']}] {f['title']} ({f['status']})" for f in d["new_findings"]] or ["- none"])
        L += ["", "## Actions", ""]
        L += [f"- done: {t}" for t in d["actions_done"]] + [f"- new: {t}" for t in d["actions_created"]]
        L += [f"- OVERDUE: {t}" for t in d["overdue_actions"]] + [f"- due soon: {t}" for t in d["due_next_7_days"]]
        if not (d["actions_done"] or d["actions_created"] or d["overdue_actions"] or d["due_next_7_days"]):
            L.append("- nothing changed")
        L += ["", "## Rising terms", ""] + ([f"- {t['term']} ({t['recent']} posts now, {t['before']} before)" for t in d["rising_terms"]] or ["- none"])
        return "\n".join(L) + "\n"

    # ================================================================================== report ==
    def project_report_md(self, project: str) -> str:
        """One-page markdown report of a project: for sharing, Obsidian or Notion. No usernames are included."""
        p, err = self._project(project)
        if err:
            return f"# {project}\n\n{err['error']}\n"
        pid = p["id"]
        summ = self.repo.latest_summary(pid)
        L = [f"# {p['name']}", ""]
        if p["goal"]:
            L += [f"**Goal.** {p['goal']}", ""]
        L += [f"_Status: {p['status']} · exported {iso(self._now())}_", ""]
        if summ:
            L += ["## Summary", "", summ["summary_md"], ""]
            if summ["key_findings"]:
                L += ["### Key findings", ""] + [f"- {k}" for k in summ["key_findings"]] + [""]
            if summ["open_questions"]:
                L += ["### Open questions", ""] + [f"- {k}" for k in summ["open_questions"]] + [""]
        ideas = self.repo.project_ideas(pid, p["name"])
        if ideas:
            L += ["## Ideas (ranked)", "", "| Idea | Status | Profile | Demand | Feasibility | Score |", "|---|---|---|---|---|---|"]
            for i in ideas:
                f = lambda v: "–" if v is None else f"{v:.0f}"  # noqa: E731
                L.append(f"| {i['title'].replace('|', '/')} | {i['status']} | {i['maintenance_profile'] or '–'} | {f(i['demand_score'])} | "
                         f"{f(i['feasibility_score'])} | {'–' if i['total_score'] is None else format(i['total_score'], '.1f')} |")
            L.append("")
        fs = [f for f in self.repo.project_findings(pid, limit=100) if f["status"] != "rejected"]
        if fs:
            L += ["## Findings", ""]
            for f in fs:
                conf = "" if f["confidence"] is None else f" · confidence {f['confidence']:.1f}"
                L += [f"### {f['title']}", f"_{f['type']} · {f['status']}{conf}_", ""]
                if f["why_it_matters"]:
                    L += [f"**Why it matters.** {f['why_it_matters']}", ""]
                if f["body_md"]:
                    L += [f["body_md"], ""]
                for e in self.repo.finding_evidence(f["id"]):
                    url = reddit_url(e["permalink"]) if e["permalink"] else ""
                    tag = "against" if e["stance"] == "counter" else "for"
                    quote = f"“{_clip(e['quote'], 280)}” " if e["quote"] else ""
                    L.append(f"- ({tag}) {quote}r/{e['subreddit']}" + (f" — {url}" if url else ""))
                L.append("")
        srcs = self.repo.project_sources(pid)
        if srcs:
            L += ["## Sources", "", "| Subreddit | Role | Posts | Signal | Why |", "|---|---|---|---|---|"]
            for s in srcs:
                sig = "–" if s["signal_rate"] is None else f"{s['positives']}/{s['reviewed']}"
                L.append(f"| r/{s['subreddit']} | {s['role']} | {s['posts_stored']} | {sig} | {(s['why'] or '').replace('|', '/')} |")
            L.append("")
        acts = self.repo.project_actions(pid, None)
        if acts:
            L += ["## Actions", ""] + [f"- [{'x' if a['status'] == 'done' else ' '}] {a['title']} ({a['owner']}, {a['status']})" for a in acts] + [""]
        ents = self.repo.project_entities(pid)
        if ents:
            L += ["## Tools, competitors and prices mentioned", ""] + [f"- {e['kind']}: {e['name']} ({e['mentions']} mentions)" for e in ents[:40]] + [""]
        return "\n".join(L)

    # ============================================================================ tag management ==
    def tag_rename(self, old: str, new: str) -> dict[str, Any]:
        o, n = norm_tag(old), norm_tag(new)
        if not o or not n:
            return {"error": "invalid tag name"}
        if o == n:
            return {"result": "unchanged"}
        return {"result": self.repo.rename_tag(o, n)}

    def tag_delete(self, name: str) -> dict[str, Any]:
        n = norm_tag(name)
        return {"deleted": bool(n and self.repo.delete_tag(n))}

    # =============================================================================== finding actions ==
    def resolve_post_ref(self, text: str) -> str | None:
        """Post id from a bare id or a Reddit URL, if that post is stored locally."""
        t = (text or "").strip()
        m = re.search(r"/comments/([a-z0-9]+)", t) or _POST_REF.search(t)
        pid_ = m.group(1) if m else None
        return pid_ if pid_ and self.repo.item_text("post", pid_) is not None else None

    def finding_remove_evidence(self, finding_id: int, kind: str, ref_id: str, actor: str = "claude") -> dict[str, Any]:
        f = self.repo.get_finding(finding_id)
        if not f:
            return {"error": f"no finding {finding_id}"}
        n = self.repo.unlink_finding_evidence(finding_id, kind, ref_id)
        if n:
            self.repo.log(f["project_id"], actor, "evidence removed", f"finding #{finding_id}")
        return {"removed": n}

    def finding_promote_to_idea(self, finding_id: int, title: str | None = None, actor: str = "claude") -> dict[str, Any]:
        """Turn a finding into an idea card (status new), copy its supporting evidence, and link both ways."""
        f = self.repo.get_finding(finding_id)
        if not f:
            return {"error": f"no finding {finding_id}"}
        if f["idea_id"] and self.repo.get_idea(f["idea_id"]):
            return {"idea_id": f["idea_id"], "note": "already linked"}
        proj = self.repo.conn.execute("SELECT name FROM projects WHERE id=?", (f["project_id"],)).fetchone()["name"]
        r = self.idea_upsert(title=(title or f["title"]).strip()[:200], problem_statement=f["why_it_matters"] or f["body_md"],
                             project=proj, notes_md=f"Promoted from finding #{finding_id}.")
        iid = r["idea_id"]
        ev = [{"kind": e["kind"], "ref_id": e["ref_id"], "quote": e["quote"]} for e in self.repo.finding_evidence(finding_id)
              if e["stance"] == "support"]
        if ev:
            self.idea_link_evidence(iid, ev)
        self.repo.update_finding(finding_id, {"idea_id": iid})
        self.repo.log(f["project_id"], actor, "idea created from finding", f"#{finding_id} -> idea #{iid}")
        return {"idea_id": iid, "evidence_linked": len(ev)}
