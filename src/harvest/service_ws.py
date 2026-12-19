"""Phase A (v2) service: the research workspace. Mixed into HarvestService.

A project is the unit of memory. Everything Claude learns lands in a project (sources with roles, tags, findings,
actions, versioned summaries) so a new session can resume from one call (`project_brief`) instead of rediscovering."""
from __future__ import annotations

import datetime as dt
from typing import Any

from . import classify
from .normalize import reddit_url
from .store.repo_ws import norm_sub, norm_tag
from .timeutil import iso, parse_when

DAY = 86400
FINDING_TYPES = ("signal", "pain", "competitor", "quote", "trend", "risk", "question")
ROLES = ("core", "candidate", "rejected")


def _day_epoch(when: Any) -> int | None:
    """Due dates are day-level: accept 'YYYY-MM-DD' (or anything parse_when understands) and keep the UTC day start."""
    if when in (None, ""):
        return None
    try:
        ts = parse_when(when)
    except ValueError:
        return None
    return int(ts) - int(ts) % DAY if ts is not None else None


def _clip(s: str | None, n: int) -> str | None:
    if s is None:
        return None
    s = str(s)
    return s if len(s) <= n else s[: n - 1] + "…"


class WorkspaceService:
    # ============================================================================== resolve ==
    def _project(self, project: str | int) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        p = self.repo.project_row(project)
        if not p:
            names = [r["name"] for r in self.repo.projects_overview()][:12]
            return None, {"error": f"no project {project!r}", "existing_projects": names,
                          "hint": "create it with project_create(name, goal)"}
        return p, None

    # ============================================================================== projects ==
    def project_update(self, project: str, goal: str | None = None, status: str | None = None,
                       question: str | None = None, actor: str = "claude", default_taxonomy: str | None = None,
                       method_md: str | None = None) -> dict[str, Any]:
        p, err = self._project(project)
        if err:
            return err
        if status and status not in ("active", "paused", "done"):
            return {"error": "status must be active | paused | done"}
        if default_taxonomy is not None and default_taxonomy != "" and not self.repo.get_taxonomy(default_taxonomy):
            return {"error": f"unknown taxonomy {default_taxonomy!r}",
                    "known": sorted({t["name"] for t in self.repo.list_taxonomies()}),
                    "hint": "create it first with define_taxonomy"}
        fields = {k: v for k, v in (("goal", goal), ("status", status), ("question", question),
                                    ("method_md", method_md)) if v is not None}
        if default_taxonomy is not None:  # "" clears the binding
            fields["default_taxonomy"] = default_taxonomy or None
        self.repo.update_project(p["id"], fields)
        if fields:
            self.repo.log(p["id"], actor, "project updated", ", ".join(fields))
        return {"project": self.repo.project_row(p["id"])}

    def project_merge(self, sources: list[str], into: str, actor: str = "claude") -> dict[str, Any]:
        """Fold several projects into one (e.g. per-run projects into one topic project). Moves sources, items, notes,
        ideas, findings, actions, summaries, tags and the log, then removes the emptied projects. Not an MCP tool: run it
        from the CLI after a database backup."""
        dst, err = self._project(into)
        if err:
            return err
        src_ids = []
        for name in sources:
            p, err = self._project(name)
            if err:
                return err
            src_ids.append(p["id"])
        moved = self.repo.merge_projects(src_ids, dst["id"])
        self.repo.log(dst["id"], actor, "projects merged", ", ".join(sources))
        return {"merged": sources, "into": dst["name"], "moved": moved}

    def project_set_summary(self, project: str, summary_md: str, key_findings: list[str] | None = None,
                            open_questions: list[str] | None = None, actor: str = "claude") -> dict[str, Any]:
        p, err = self._project(project)
        if err:
            return err
        if not summary_md or not summary_md.strip():
            return {"error": "summary_md is empty"}
        ver = self.repo.add_summary(p["id"], summary_md.strip(), list(key_findings or []), list(open_questions or []), actor)
        self.repo.log(p["id"], actor, f"summary v{ver} written")
        return {"version": ver}

    # =============================================================================== sources ==
    def project_add_subreddits(self, project: str, items: list[dict[str, Any]], actor: str = "claude") -> dict[str, Any]:
        """items: {name, role?: core|candidate|rejected, why?, yield_note?}. Upserts; a rejected source keeps its reason."""
        p, err = self._project(project)
        if err:
            return err
        bad = []
        done = []
        for it in items:
            name = norm_sub(it.get("name") or "")
            role = it.get("role")
            if not name or (role is not None and role not in ROLES):
                bad.append(it)
                continue
            if role == "rejected" and not (it.get("why") or "").strip():
                bad.append({**it, "problem": "a rejected source needs a reason (why)"})
                continue
            self.repo.upsert_project_subreddit(p["id"], name, role, it.get("why"), it.get("yield_note"), actor)
            done.append(name)
        if bad:
            return {"error": "some items were invalid; nothing was written for them", "bad": bad[:5], "saved": done}
        self.repo.log(p["id"], actor, f"sources updated ({len(done)})", ", ".join(done))
        return {"saved": done}

    def project_remove_subreddit(self, project: str, name: str, actor: str = "claude") -> dict[str, Any]:
        p, err = self._project(project)
        if err:
            return err
        ok = self.repo.remove_project_subreddit(p["id"], norm_sub(name))
        if ok:
            self.repo.log(p["id"], actor, "source removed", norm_sub(name))
        return {"removed": ok}

    def project_sources(self, project: str) -> dict[str, Any]:
        p, err = self._project(project)
        if err:
            return err
        return {"project": p["name"], "sources": [self._source_view(s) for s in self.repo.project_sources(p["id"])]}

    def _source_view(self, s: dict[str, Any]) -> dict[str, Any]:
        return {
            "subreddit": s["subreddit"], "role": s["role"], "why": s["why"], "yield_note": s["yield_note"],
            "posts_stored": s["posts_stored"], "newest": iso(s["newest"]), "oldest": iso(s["oldest"]),
            "removed_ratio": s["removed_ratio"], "reviewed": s["reviewed"], "positives": s["positives"],
            "signal_rate": s["signal_rate"], "watch": s["watch"], "watch_enabled": bool(s["watch_enabled"]) if s["watch"] else None,
            "last_sync": iso(s["last_run_at"]), "subscribers": s["subscribers"],
        }

    # ================================================================================== tags ==
    def _normalise_items(self, items: list[dict[str, Any]]) -> tuple[list[tuple[str, str]], dict[str, Any] | None]:
        out, bad = [], []
        for i in items:
            kind, ref = i.get("kind"), str(i.get("ref_id") or i.get("id") or "")
            if kind not in ("post", "comment", "idea", "finding", "subreddit") or not ref:
                bad.append(i)
            else:
                out.append((kind, norm_sub(ref) if kind == "subreddit" else ref))
        if bad:
            return [], {"error": "each item needs kind (post|comment|idea|finding|subreddit) and ref_id", "bad": bad[:3]}
        return out, None

    def tag_items(self, items: list[dict[str, Any]], tags: list[str], project: str | None = None,
                  actor: str = "claude") -> dict[str, Any]:
        """Add free-form tags. Reuse existing tags (list_tags) before inventing new ones."""
        pid = 0
        if project:
            p, err = self._project(project)
            if err:
                return err
            pid = p["id"]
        norm = [(t, norm_tag(t)) for t in tags]
        bad_tags = [raw for raw, n in norm if n is None]
        if bad_tags:
            return {"error": "invalid tags (use short lower-case words, a-z 0-9 _ . : -)", "bad": bad_tags}
        pairs, err = self._normalise_items(items)
        if err:
            return err
        for kind in ("post", "comment"):
            ids = [r for k, r in pairs if k == kind]
            missing = [r for r in ids if r not in self.repo.existing_items(kind, ids)]
            if missing:
                return {"error": f"{kind}s not stored locally: {missing[:5]}; fetch them first"}
        added = self.repo.tag_items(pairs, [n for _, n in norm if n], pid, actor)
        if pid:
            self.repo.log(pid, actor, f"tagged {len(pairs)} item(s)", ", ".join(n for _, n in norm if n))
        return {"tagged": added, "tags": [n for _, n in norm if n]}

    def untag(self, kind: str, ref_id: str, tag: str, project: str | None = None) -> dict[str, Any]:
        pid = None
        if project:
            p, err = self._project(project)
            if err:
                return err
            pid = p["id"]
        n = norm_tag(tag)
        return {"removed": self.repo.untag_item(kind, ref_id, n, pid) if n else 0}

    def list_tags(self, project: str | None = None, limit: int = 100) -> dict[str, Any]:
        pid = None
        if project:
            p, err = self._project(project)
            if err:
                return err
            pid = p["id"]
        return {"tags": self.repo.list_tags(pid, min(limit, 300))}

    def save_insights(self, project: str, items: list[dict[str, Any]], actor: str = "claude") -> dict[str, Any]:
        """Per-item takeaways. item: {kind: post|comment, ref_id, takeaway, quote?, worth_acting_on?, tags?}.
        Quotes are checked against the stored text and flagged quote_verified."""
        p, err = self._project(project)
        if err:
            return err
        rows, problems, tag_batches = [], [], []
        for i in items:
            kind, ref = i.get("kind"), str(i.get("ref_id") or "")
            if kind not in ("post", "comment") or not ref:
                problems.append({"item": i, "problem": "need kind post|comment and ref_id"})
                continue
            if self.repo.item_text(kind, ref) is None:
                problems.append({"item": ref, "problem": "not stored locally"})
                continue
            if not (i.get("takeaway") or i.get("tags")):
                problems.append({"item": ref, "problem": "need a takeaway or tags"})
                continue
            quote = _clip(i.get("quote"), 600)
            rows.append({"kind": kind, "ref_id": ref, "takeaway": _clip(i.get("takeaway"), 600), "quote": quote,
                         "quote_verified": self.repo.verify_quote(kind, ref, quote),
                         "worth_acting_on": bool(i.get("worth_acting_on"))})
            if i.get("tags"):
                tag_batches.append(((kind, ref), [norm_tag(t) for t in i["tags"] if norm_tag(t)]))
        if problems and not rows:
            return {"error": "nothing saved", "problems": problems[:5]}
        n = self.repo.save_insights(p["id"], [r for r in rows if r["takeaway"] or r["quote"]], actor)
        for pair, tgs in tag_batches:
            self.repo.tag_items([pair], tgs, p["id"], actor)
        self.repo.log(p["id"], actor, f"insights saved ({len(rows)})")
        unverified = [r["ref_id"] for r in rows if r["quote_verified"] == 0]
        out: dict[str, Any] = {"saved": len(rows), "insights": n}
        if unverified:
            out["quotes_not_found_verbatim"] = unverified
        if problems:
            out["skipped"] = problems[:5]
        return out

    def mark_worth_acting(self, project: str, items: list[dict[str, Any]], flag: bool = True, actor: str = "claude") -> dict[str, Any]:
        p, err = self._project(project)
        if err:
            return err
        n = 0
        for i in items:
            kind, ref = i.get("kind"), str(i.get("ref_id") or "")
            if kind in ("post", "comment") and self.repo.item_text(kind, ref) is not None:
                self.repo.set_worth_acting(p["id"], kind, ref, flag, actor)
                n += 1
        if n:
            self.repo.log(p["id"], actor, f"marked {n} item(s) {'worth acting on' if flag else 'not actionable'}")
        return {"updated": n}

    # =============================================================================== findings ==
    def _evidence_rows(self, evidence: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        rows, bad = [], []
        for e in evidence:
            kind, ref = e.get("kind"), str(e.get("ref_id") or "")
            if kind not in ("post", "comment") or not ref:
                bad.append({"item": e, "problem": "need kind post|comment and ref_id"})
                continue
            if self.repo.item_text(kind, ref) is None:
                bad.append({"item": ref, "problem": f"{kind} not stored locally (fetch it first, never cite from memory)"})
                continue
            stance = e.get("stance", "support")
            if stance not in ("support", "counter"):
                bad.append({"item": ref, "problem": "stance must be support|counter"})
                continue
            q = _clip(e.get("quote"), 600)
            rows.append({"kind": kind, "ref_id": ref, "stance": stance, "quote": q,
                         "quote_verified": self.repo.verify_quote(kind, ref, q)})
        return rows, ({"error": "bad evidence; nothing saved", "problems": bad[:5]} if bad else None)

    def finding_add(self, project: str, title: str, type: str = "signal", body_md: str | None = None,
                    why_it_matters: str | None = None, confidence: float | None = None,
                    evidence: list[dict[str, Any]] | None = None, tags: list[str] | None = None,
                    idea_id: int | None = None, actor: str = "claude") -> dict[str, Any]:
        """A finding is a takeaway WITH evidence: evidence = [{kind, ref_id, quote?, stance?: support|counter}].
        Include counter-evidence when you have it. Every cited item must be stored locally."""
        p, err = self._project(project)
        if err:
            return err
        if type not in FINDING_TYPES:
            return {"error": f"type must be one of {', '.join(FINDING_TYPES)}"}
        if not (title or "").strip():
            return {"error": "title required"}
        if confidence is not None and not (0 <= float(confidence) <= 1):
            return {"error": "confidence must be 0..1"}
        if idea_id is not None and not self.repo.get_idea(idea_id):
            return {"error": f"no idea {idea_id}"}
        rows, err = self._evidence_rows(evidence or [])
        if err:
            return err
        fid = self.repo.insert_finding(p["id"], {"type": type, "title": title.strip(), "body_md": body_md,
                                                 "why_it_matters": why_it_matters, "confidence": confidence,
                                                 "idea_id": idea_id}, actor)
        self.repo.link_finding_evidence(fid, rows)
        if tags:
            self.repo.tag_items([("finding", str(fid))], [t for t in (norm_tag(x) for x in tags) if t], p["id"], actor)
        self.repo.log(p["id"], actor, "finding added", title.strip())
        out: dict[str, Any] = {"finding_id": fid, "evidence": len(rows)}
        unverified = [r["ref_id"] for r in rows if r["quote_verified"] == 0]
        if unverified:
            out["quotes_not_found_verbatim"] = unverified
        if not rows:
            out["warning"] = "no evidence attached; a finding without evidence is only an opinion"
        return out

    def finding_update(self, finding_id: int, status: str | None = None, title: str | None = None,
                       body_md: str | None = None, why_it_matters: str | None = None, confidence: float | None = None,
                       type: str | None = None, add_evidence: list[dict[str, Any]] | None = None,
                       idea_id: int | None = None, actor: str = "claude") -> dict[str, Any]:
        f = self.repo.get_finding(finding_id)
        if not f:
            return {"error": f"no finding {finding_id}"}
        if status and status not in ("new", "confirmed", "rejected"):
            return {"error": "status must be new | confirmed | rejected"}
        if type and type not in FINDING_TYPES:
            return {"error": f"type must be one of {', '.join(FINDING_TYPES)}"}
        if confidence is not None and not (0 <= float(confidence) <= 1):
            return {"error": "confidence must be 0..1"}
        rows, err = self._evidence_rows(add_evidence or [])
        if err:
            return err
        fields = {k: v for k, v in (("status", status), ("title", title), ("body_md", body_md),
                                    ("why_it_matters", why_it_matters), ("confidence", confidence), ("type", type),
                                    ("idea_id", idea_id)) if v is not None}
        self.repo.update_finding(finding_id, fields)
        if rows:
            self.repo.link_finding_evidence(finding_id, rows)
        self.repo.log(f["project_id"], actor, "finding updated", f"#{finding_id} " + ", ".join(fields))
        return {"finding_id": finding_id, "updated": list(fields), "evidence_added": len(rows)}

    def finding_get(self, finding_id: int) -> dict[str, Any]:
        f = self.repo.get_finding(finding_id)
        if not f:
            return {"error": f"no finding {finding_id}"}
        ev = [{**e, "url": reddit_url(e["permalink"]) if e["permalink"] else None} for e in self.repo.finding_evidence(finding_id)]
        for e in ev:
            e.pop("permalink", None)
        return {**f, "evidence": ev, "tags": [t["name"] for t in self.repo.item_tags("finding", str(finding_id))]}

    # ================================================================================ actions ==
    def action_add(self, project: str, title: str, detail: str | None = None, owner: str = "you", priority: int = 2,
                   due: Any = None, related_finding_id: int | None = None, related_idea_id: int | None = None,
                   actor: str = "claude") -> dict[str, Any]:
        p, err = self._project(project)
        if err:
            return err
        if not (title or "").strip():
            return {"error": "title required"}
        if owner not in ("you", "claude"):
            return {"error": "owner must be 'you' or 'claude'"}
        if priority not in (1, 2, 3):
            return {"error": "priority must be 1 (high), 2 or 3"}
        if related_finding_id is not None and not self.repo.get_finding(related_finding_id):
            return {"error": f"no finding {related_finding_id}"}
        if related_idea_id is not None and not self.repo.get_idea(related_idea_id):
            return {"error": f"no idea {related_idea_id}"}
        due_ts = _day_epoch(due)
        if due not in (None, "") and due_ts is None:
            return {"error": f"could not read due date {due!r}; use YYYY-MM-DD"}
        aid = self.repo.insert_action(p["id"], {"title": title.strip(), "detail": detail, "owner": owner,
                                                "priority": priority, "due": due_ts,
                                                "related_finding_id": related_finding_id,
                                                "related_idea_id": related_idea_id}, actor)
        self.repo.log(p["id"], actor, "action added", title.strip())
        return {"action_id": aid}

    def action_update(self, action_id: int, status: str | None = None, title: str | None = None,
                      detail: str | None = None, owner: str | None = None, priority: int | None = None,
                      due: Any = None, actor: str = "claude") -> dict[str, Any]:
        a = self.repo.get_action(action_id)
        if not a:
            return {"error": f"no action {action_id}"}
        if status and status not in ("todo", "doing", "done", "dropped"):
            return {"error": "status must be todo | doing | done | dropped"}
        if owner and owner not in ("you", "claude"):
            return {"error": "owner must be 'you' or 'claude'"}
        if priority is not None and priority not in (1, 2, 3):
            return {"error": "priority must be 1, 2 or 3"}
        fields: dict[str, Any] = {k: v for k, v in (("status", status), ("title", title), ("detail", detail),
                                                   ("owner", owner), ("priority", priority)) if v is not None}
        if due is not None:
            d = _day_epoch(due)
            if due != "" and d is None:
                return {"error": f"could not read due date {due!r}; use YYYY-MM-DD"}
            fields["due"] = d
        self.repo.update_action(action_id, fields)
        self.repo.log(a["project_id"], actor, f"action #{action_id} " + (status or "updated"), a["title"])
        return {"action_id": action_id, "updated": list(fields)}

    def action_list(self, project: str, status: str = "open") -> dict[str, Any]:
        p, err = self._project(project)
        if err:
            return err
        rows = self.repo.project_actions(p["id"], None if status == "all" else status)
        return {"project": p["name"], "actions": [self._action_view(a) for a in rows]}

    def _action_view(self, a: dict[str, Any]) -> dict[str, Any]:
        due = a["due"]
        return {"id": a["id"], "title": a["title"], "detail": a["detail"], "status": a["status"], "owner": a["owner"],
                "priority": a["priority"], "due": dt.datetime.fromtimestamp(due, dt.UTC).strftime("%Y-%m-%d") if due else None,
                "overdue": bool(due and due < self._now() and a["status"] in ("todo", "doing")),
                "finding": a.get("finding_title"), "idea": a.get("idea_title")}

    # ================================================================================== brief ==
    def project_brief(self, project: str) -> dict[str, Any]:
        """One call to resume a project: goal, latest summary, sources with live yield, findings, open actions, ideas,
        what is stale or unfinished. Start every 'continue project X' session with this."""
        p, err = self._project(project)
        if err:
            return err
        pid = p["id"]
        counts = self.repo.project_counts(pid)
        summ = self.repo.latest_summary(pid)
        sources = [self._source_view(s) for s in self.repo.project_sources(pid)]
        counts["rejected_sources"] = sum(1 for x in sources if x["role"] == "rejected")
        findings = []
        for f in self.repo.project_findings(pid, limit=12):
            findings.append({"id": f["id"], "type": f["type"], "title": f["title"], "status": f["status"],
                             "confidence": f["confidence"], "support": f["support"], "counter": f["counter"],
                             "why_it_matters": _clip(f["why_it_matters"], 240)})
        return {
            "project": {"name": p["name"], "goal": p["goal"], "question": p["question"], "status": p["status"],
                       "updated": iso(p["updated_at"]), "last_reviewed": iso(p["last_reviewed_at"])},
            "method": self._method_view(p),
            "summary": ({"version": summ["version"], "written": iso(summ["created_at"]), "text": summ["summary_md"],
                         "key_findings": summ["key_findings"], "open_questions": summ["open_questions"]} if summ else None),
            "counts": counts,
            "sources": [x if x["role"] != "rejected" else {"subreddit": x["subreddit"], "role": "rejected", "why": x["why"]}
                        for x in sources],
            "findings": findings,
            "ideas": [{"id": i["id"], "title": i["title"], "status": i["status"], "profile": i["maintenance_profile"],
                       "score": round(i["total_score"], 1) if i["total_score"] is not None else None}
                      for i in self.repo.project_ideas(pid, p["name"])[:8]],
            "open_actions": [self._action_view(a) for a in self.repo.project_actions(pid, "open", 15)],
            "next_steps": self._next_steps(p, counts, sources, summ),
            "tags": self.repo.list_tags(pid, 25),
            "recent_activity": [{"when": iso(a["ts"]), "actor": a["actor"], "what": a["what"]}
                                for a in self.repo.activity(pid, 8)],
        }

    def _method_view(self, p: dict[str, Any]) -> dict[str, Any]:
        """How this project is researched: its taxonomy (labels + positive field) and written method."""
        t = self.repo.project_taxonomy(p["id"])
        if not t:
            return {"taxonomy": None, "method_md": p.get("method_md"),
                    "hint": "no default taxonomy: define_taxonomy(...) then project_update(project, default_taxonomy=...)"}
        import json as _json
        sch = _json.loads(t["schema_json"])
        return {"taxonomy": {"name": t["name"], "version": t["version"], "positive_field": sch.get("positive_field"),
                             "prefilter": classify.resolve_prefilter(sch)["mode"]},
                "method_md": p.get("method_md"), "stats": self.repo.classification_stats(t["id"])}

    def project_next_steps(self, project: str) -> dict[str, Any]:
        p, err = self._project(project)
        if err:
            return err
        counts = self.repo.project_counts(p["id"])
        sources = [self._source_view(s) for s in self.repo.project_sources(p["id"])]
        return {"project": p["name"], "next_steps": self._next_steps(p, counts, sources, self.repo.latest_summary(p["id"]))}

    def _next_steps(self, p: dict[str, Any], counts: dict[str, int], sources: list[dict[str, Any]],
                    summ: dict[str, Any] | None) -> list[str]:
        now = self._now()
        steps: list[str] = []
        live = [s for s in sources if s["role"] != "rejected"]
        if not p.get("default_taxonomy"):
            steps.append("No taxonomy set: define_taxonomy(...) then project_update(project, default_taxonomy=...) so "
                         "classification tools and stats know this project's method.")
        if not live:
            steps.append("No sources yet: find_subreddits for candidates, then project_add_subreddits with role and why.")
        stale = [s["subreddit"] for s in live if s["role"] == "core" and s["newest"] and
                 now - parse_when(s["newest"]) > 3 * DAY]
        if stale:
            steps.append(f"Core sources with data older than 3 days: {', '.join(stale)}. Run sync_run or search_posts to refresh.")
        nowatch = [s["subreddit"] for s in live if s["role"] == "core" and not s["watch"]]
        if nowatch:
            steps.append(f"No watch on core sources: {', '.join(nowatch)}. watch_add keeps them synced.")
        failing = [s["subreddit"] for s in live if s["last_sync"] and s["watch"] and s["watch_enabled"] is False]
        if failing:
            steps.append(f"Disabled watches: {', '.join(failing)}.")
        _t = self.repo.project_taxonomy(p["id"])
        backlog = self.repo.subreddit_backlog([s["subreddit"] for s in live if s["role"] != "candidate"], _t["id"] if _t else None)
        if backlog:
            top = sorted(backlog.items(), key=lambda kv: -kv[1])[:3]
            steps.append("Unreviewed posts (get_unclassified): " + ", ".join(f"r/{k} {v}" for k, v in top) + ".")
        if counts["findings_new"]:
            steps.append(f"{counts['findings_new']} finding(s) wait for review/confirmation.")
        overdue = [a for a in self.repo.project_actions(p["id"], "open") if a["due"] and a["due"] < now]
        if overdue:
            steps.append(f"{len(overdue)} overdue action(s): " + "; ".join(a["title"] for a in overdue[:3]) + ".")
        if summ is None and (counts["reviewed"] or counts["findings"]):
            steps.append("No summary yet: write one with project_set_summary (what we know, what is uncertain).")
        elif summ and counts["findings"]:
            newer = [f for f in self.repo.project_findings(p["id"], limit=50) if f["created_at"] > summ["created_at"]]
            if newer:
                steps.append(f"{len(newer)} finding(s) newer than the latest summary: refresh it with project_set_summary.")
        if summ and summ["open_questions"]:
            steps.append("Open questions from the last summary: " + " | ".join(summ["open_questions"][:3]))
        if not steps:
            steps.append("Nothing urgent. Consider widening sources (find_subreddits) or a new insight pass.")
        return steps

    # ============================================================================== dashboard ==
    def workspace_overview(self) -> dict[str, Any]:
        return {"projects": self.repo.projects_overview(), "attention": self.repo.attention(),
                "activity": self.repo.recent_activity(15), "store": self.repo.stats()}
