"""Phase 3.5 service methods: classification (Claude labels over MCP), request queue, watches + sync, ideas.
Mixed into HarvestService."""
from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from typing import Any

from . import classify
from .normalize import reddit_url
from .timeutil import iso, parse_when

DAY = 86400
MAINT_POINTS = {"A": 100, "B": 85, "C": 45, "D": 15}


class Phase35Service:
    # ============================================================================ taxonomies ==
    def ensure_default_taxonomies(self) -> None:
        self.repo.normalize_prefilter_rows()
        cur = self.repo.get_taxonomy("pain_point")
        if not cur:
            self.repo.insert_taxonomy("pain_point", 1, classify.PAIN_POINT_RUBRIC + classify.RUBRIC_ADDENDUM,
                                      classify.PAIN_POINT_SCHEMA)
            return
        rubric, schema, changed = classify.upgrade_pain_point(cur["rubric_md"], cur["schema"])
        if changed:  # optional fields only: existing labels stay valid, no version bump
            self.repo.update_taxonomy(cur["id"], rubric, schema)

    def define_taxonomy(self, name: str, rubric_md: str, schema: dict[str, Any]) -> dict[str, Any]:
        errs = classify.validate_schema_definition(schema)
        if errs:
            return {"error": "invalid schema", "problems": errs}
        cur = self.repo.get_taxonomy(name)
        if cur and cur["schema"] == schema and cur["rubric_md"] == rubric_md:
            return {"name": name, "version": cur["version"], "id": cur["id"], "created": False}
        version = (cur["version"] + 1) if cur else 1
        tid = self.repo.insert_taxonomy(name, version, rubric_md, schema)
        note = "new version: all items count as unclassified again for this version" if cur else ""
        return {"name": name, "version": version, "id": tid, "created": True, "note": note}

    def list_taxonomies(self) -> dict[str, Any]:
        return {"taxonomies": self.repo.list_taxonomies()}

    def _tax(self, name: str) -> dict[str, Any] | None:
        return self.repo.get_taxonomy(name)

    def _resolve_tax(self, taxonomy: str | None, project: str | None = None
                     ) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str | None]:
        """Pick the taxonomy: explicit name > the project's default_taxonomy > (compat) 'pain_point' with a note.
        Returns (taxonomy, error, note)."""
        note = None
        if taxonomy is None:
            if project is not None:
                p = self.repo.project_row(project)
                if not p:
                    return None, {"error": f"no project {project!r}"}, None
                taxonomy = p.get("default_taxonomy")
                if not taxonomy:
                    return None, {"error": f"project {p['name']!r} has no default_taxonomy: pass taxonomy=, or set it "
                                           "with project_update(project, default_taxonomy=...)",
                                  "known": [t["name"] for t in self.repo.list_taxonomies()]}, None
            else:
                taxonomy = "pain_point"
                note = "no project or taxonomy given: defaulted to 'pain_point'. Pass project= or taxonomy=."
        tax = self.repo.get_taxonomy(taxonomy)
        if not tax:
            return None, {"error": f"unknown taxonomy {taxonomy!r}",
                          "known": sorted({t["name"] for t in self.repo.list_taxonomies()})}, None
        return tax, None, note

    # ========================================================================= classification ==
    def get_unclassified(
        self, taxonomy: str | None = None, subreddit: str | None = None, after: Any = None, before: Any = None,
        min_comments: int = 0, min_score: int | None = None, prefilter: str | None = None, limit: int = 20,
        max_chars: int = 800, include_rubric: bool | None = None, skip_noise: bool | None = None, auto_skip: bool = False,
        project: str | None = None,
    ) -> dict[str, Any]:
        """Next batch to label. prefilter: 'signals' (must contain problem/tool-seeking phrases), 'signals_or_engaged'
        (phrases OR real engagement), 'none'. skip_noise drops solicitation/self-promo titles. auto_skip records every
        filtered-out post as a negative so it is not rescanned. include_rubric=None sends the rubric once per server
        session (it is ~1.5k tokens)."""
        tax, err, tnote = self._resolve_tax(taxonomy, project)
        if err:
            return err
        cfg = classify.resolve_prefilter(tax["schema"])
        prefilter = prefilter if prefilter is not None else cfg["mode"]
        if prefilter not in classify.PREFILTER_MODES:
            return {"error": "prefilter must be signals | signals_or_engaged | none"}
        skip_noise = cfg["skip_noise"] if skip_noise is None else skip_noise
        phrases = cfg["phrases"]
        pf_note = None
        if prefilter != "none" and not phrases:
            prefilter, pf_note = "none", f"taxonomy {tax['name']!r} defines no prefilter phrases: ran with prefilter='none'"
        # a project scopes the batch to its own non-rejected sources; an explicit subreddit overrides that
        scope_subs, scope = None, None
        if project is not None and not subreddit:
            proj = self.repo.project_row(project)
            if not proj:
                return {"error": f"no project {project!r}"}
            scope_subs = [x["subreddit"] for x in self.repo.project_sources(proj["id"]) if x["role"] != "rejected"]
            scope = {"project": proj["name"], "sources": scope_subs}
            if not scope_subs:
                return {"error": f"project {proj['name']!r} has no sources yet: add them with project_add_subreddits, "
                                 "or pass subreddit="}
        now = self._now()
        limit = max(1, min(limit, 50))
        a, b = parse_when(after, None, now), parse_when(before, None, now)
        items: list[dict[str, Any]] = []
        scanned, offset, chunk = 0, 0, 200
        n_noise = n_nosignal = n_held = 0
        to_skip: list[tuple[str, str]] = []
        while len(items) < limit and scanned < 3000:
            rows = self.repo.unclassified_posts(tax["id"], subreddit, a, b, min_comments, min_score, chunk, offset, scope_subs)
            if not rows:
                break
            offset += chunk
            for r in rows:
                scanned += 1
                hits = classify.phrase_hits(f"{r['title']}\n{r['selftext'] or ''}", phrases)
                if prefilter != "none":
                    flags = classify.noise_flags(r["title"], r["selftext"]) if skip_noise else []
                    if flags:
                        n_noise += 1
                        to_skip.append((r["id"], f"noise:{flags[0]}"))
                        continue
                    engaged = (r["score"] or 0) >= 5 and (r["num_comments"] or 0) >= 5
                    passes = classify.passes_phrases(f"{r['title']}\n{r['selftext'] or ''}", phrases)
                    if not passes and not (prefilter == "signals_or_engaged" and engaged):
                        n_nosignal += 1
                        if (r["num_comments"] or 0) >= classify.HELD_BACK_MIN_COMMENTS:
                            n_held += 1          # busy thread: hide from this batch but never auto-skip it
                        else:
                            to_skip.append((r["id"], "prefilter:no-signal"))
                        continue
                body = (r["selftext"] or "").strip()
                items.append({
                    "id": r["id"], "subreddit": r["subreddit"], "title": r["title"],
                    "text": body[:max_chars] + ("…[truncated]" if len(body) > max_chars else ""),
                    "score": r["score"], "num_comments": r["num_comments"], "created": iso(r["created_utc"]),
                    "signals": hits[:4], "url": reddit_url(r["permalink"]),
                })
                if len(items) >= limit:
                    break
        auto_skipped = 0
        if auto_skip and to_skip:
            auto_skipped = self._record_skips(tax, to_skip, by="prefilter")
        sent = getattr(self, "_rubric_sent", None)
        if sent is None:
            sent = self._rubric_sent = set()
        key = (tax["name"], tax["version"], hash(tax["rubric_md"]))
        send_rubric = include_rubric if include_rubric is not None else key not in sent
        out: dict[str, Any] = {
            "taxonomy": {"name": tax["name"], "version": tax["version"]},
            "items": items,
            "scanned": scanned,
            "filtered_out": {"noise_solicitation_or_promo": n_noise, "no_signal": n_nosignal, "auto_skipped": auto_skipped,
                             "held_back_busy_threads": n_held},
            "prefilter_used": {"mode": prefilter, "skip_noise": skip_noise},
            "unclassified_total": self.repo.count_unclassified_posts(tax["id"], subreddit, scope_subs),
            **({"scope": scope} if scope else {}),
            "how_to_save": "call save_classifications(taxonomy, results=[{item_id, labels, rationale, score?}]); "
                           "call mark_skipped(taxonomy, item_ids, reason) for items that are plain noise",
        }
        if tnote:
            out["taxonomy_note"] = tnote
        if pf_note:
            out["prefilter_note"] = pf_note
        if send_rubric:
            out["rubric"] = tax["rubric_md"]
            out["label_schema"] = classify.schema_summary(tax["schema"])
            sent.add(key)
        else:
            out["rubric"] = "(already sent earlier in this session; pass include_rubric=true to resend)"
        if not items:
            out["note"] = ("nothing left matching the pre-filter; try prefilter='signals_or_engaged' or 'none', other "
                           "filters, or fetch more posts " if scanned else "no unclassified posts match; fetch/sync more posts first")
        if n_noise + n_nosignal and not auto_skip:
            out["tip"] = "pass auto_skip=true to mark filtered-out posts as pre-filter skips so they are not rescanned"
        if n_held:
            out["held_back_tip"] = (f"{n_held} busy threads (>= {classify.HELD_BACK_MIN_COMMENTS} comments) lack problem phrases "
                                    "and were NOT auto-skipped; review them with prefilter='signals_or_engaged' or 'none'")
        return out

    def _record_skips(self, tax: dict[str, Any], skips: list[tuple[str, str]], by: str, item_kind: str = "post") -> int:
        """Claude's mark_skipped is a real negative (is_positive=0). The automatic pre-filter (by='prefilter') only
        says 'not looked at': is_positive/score stay NULL so it is never counted as a labelled negative."""
        pos_field = tax["schema"].get("positive_field")
        labels = {pos_field: False} if pos_field else {}
        auto = by == "prefilter"
        n = 0
        for item_id, reason in skips:
            res = self.repo.upsert_classification(tax["id"], item_kind, item_id, labels,
                                                  None if (auto or not pos_field) else 0,
                                                  None if auto else 0.0, f"skipped: {reason}", by)
            n += res == "saved"
        return n

    def reset_prefilter_skips(self, taxonomy: str | None = None, subreddit: str | None = None,
                              min_comments: int | None = None, project: str | None = None) -> dict[str, Any]:
        """Undo auto_skip: posts the pre-filter skipped become unclassified again. Labels from Claude or a human stay."""
        tax, err, tnote = self._resolve_tax(taxonomy, project)
        if err:
            return err
        return {"reset": self.repo.reset_prefilter_skips(tax["id"], subreddit, min_comments)}

    def mark_skipped(self, taxonomy: str | None, item_ids: list[str], reason: str = "noise", item_kind: str = "post",
                     project: str | None = None) -> dict[str, Any]:
        """Bulk-reject plain noise as negatives without writing a full label set per item."""
        tax, err, tnote = self._resolve_tax(taxonomy, project)
        if err:
            return err
        ids = [str(i) for i in item_ids][:500]
        known = self.repo.existing_post_ids(ids) if item_kind == "post" else set(ids)
        n = self._record_skips(tax, [(i, reason) for i in ids if i in known], by="claude-skip", item_kind=item_kind)
        return {"skipped": n, "unknown_ids": [i for i in ids if i not in known][:10]}

    def save_classifications(self, taxonomy: str | None, results: list[dict[str, Any]], by: str = "claude",
                             item_kind: str = "post", project: str | None = None) -> dict[str, Any]:
        tax, err, tnote = self._resolve_tax(taxonomy, project)
        if err:
            return err
        schema = tax["schema"]
        pos_field = schema.get("positive_field")
        known = self.repo.existing_post_ids([str(r.get("item_id")) for r in results]) if item_kind == "post" else set()
        saved, skipped, rejected = 0, [], []
        for r in results:
            item_id = str(r.get("item_id") or "")
            labels = r.get("labels") or {}
            problems = classify.validate_labels(schema, labels)
            if item_kind == "post" and item_id not in known:
                problems.append("item_id is not a stored post")
            if problems:
                rejected.append({"item_id": item_id, "problems": problems})
                continue
            score = r.get("score")
            if score is None:
                score = classify.score_for(schema, labels)
            is_pos = int(bool(labels.get(pos_field))) if pos_field else None
            res = self.repo.upsert_classification(
                tax["id"], item_kind, item_id, labels, is_pos, score, r.get("rationale"), by
            )
            if res == "saved":
                saved += 1
            else:
                skipped.append({"item_id": item_id, "reason": res})
        out: dict[str, Any] = {"saved": saved, "rejected": rejected, "skipped": skipped}
        if tnote:
            out["taxonomy_note"] = tnote
        out["stats"] = self.repo.classification_stats(tax["id"])
        if rejected:
            out["hint"] = "fix the problems listed and resend only the rejected items"
        return out

    def get_classified(
        self, taxonomy: str | None = None, positive_only: bool = True, min_score: float | None = None,
        review_status: list[str] | None = None, labels: dict[str, Any] | None = None, subreddit: str | None = None,
        limit: int = 25, offset: int = 0, project: str | None = None,
    ) -> dict[str, Any]:
        tax, err, tnote = self._resolve_tax(taxonomy, project)
        if err:
            return err
        filters = {k: (v if isinstance(v, list) else [v]) for k, v in (labels or {}).items()}
        try:
            rows = self.repo.query_classified(
                tax["id"], positive_only, min_score, review_status, filters, set(tax["schema"]["fields"]), subreddit,
                min(limit, 100), offset,
            )
        except ValueError as e:
            return {"error": str(e), "fields": sorted(tax["schema"]["fields"])}
        for r in rows:
            r["created"] = iso(r.pop("created_utc", None))
            r["url"] = reddit_url(r.pop("permalink", None))
        return {"taxonomy": {"name": tax["name"], "version": tax["version"]}, "count": len(rows), "items": rows,
                "stats": self.repo.classification_stats(tax["id"])}

    def review_classification(self, taxonomy: str | None, item_id: str, status: str, labels: dict[str, Any] | None = None,
                              note: str | None = None, item_kind: str = "post", project: str | None = None) -> dict[str, Any]:
        tax, err, tnote = self._resolve_tax(taxonomy, project)
        if err:
            return err
        if status not in ("confirmed", "rejected", "overridden", "auto"):
            return {"error": "status must be confirmed | rejected | overridden | auto"}
        if labels is not None:
            problems = classify.validate_labels(tax["schema"], labels)
            if problems:
                return {"error": "invalid labels", "problems": problems}
            status = "overridden"
        ok = self.repo.review_classification(tax["id"], item_kind, item_id, status, labels, note)
        return {"updated": ok}

    # ============================================================================== requests ==
    def request_create(self, kind: str, payload: dict[str, Any] | None = None, by: str = "claude") -> dict[str, Any]:
        return {"request_id": self.repo.create_request(kind, payload or {}, by)}

    def get_pending_requests(self, kinds: list[str] | None = None, limit: int = 10) -> dict[str, Any]:
        reqs = self.repo.pending_requests(kinds, limit)
        for r in reqs:
            r["created"] = iso(r.pop("created_at"))
        return {"count": len(reqs), "requests": reqs,
                "how": "do the work, then complete_request(request_id, status='done'|'failed', result={...})"}

    def complete_request(self, request_id: int, status: str = "done", result: dict[str, Any] | None = None) -> dict[str, Any]:
        if status not in ("done", "failed", "cancelled"):
            return {"error": "status must be done | failed | cancelled"}
        return {"updated": self.repo.complete_request(request_id, status, result)}

    # ================================================================================= watches ==
    def watch_add(self, name: str, subreddit: str | None = None, query: str | None = None, author: str | None = None,
                  backfill_days: float = 30, every_hours: float = 24, max_age_hours: float = 6,
                  enabled: bool = True) -> dict[str, Any]:
        if not (subreddit or author):
            return {"error": "a watch needs a subreddit or author (remote archive search must be scoped)"}
        now = self._now()
        w = self.repo.upsert_watch(
            name, subreddit=(subreddit or "").removeprefix("r/") or None, query=query, author=author,
            backfill_after=int(now - backfill_days * DAY), schedule_s=int(every_hours * 3600),
            max_age_s=int(max_age_hours * 3600), enabled=enabled,
        )
        return self._watch_view(w)

    def watch_update(self, name: str, enabled: bool | None = None, every_hours: float | None = None,
                     backfill_days: float | None = None, query: str | None = None) -> dict[str, Any]:
        if not self.repo.get_watch(name):
            return {"error": f"no watch {name!r}"}
        now = self._now()
        w = self.repo.upsert_watch(
            name, enabled=enabled, query=query,
            schedule_s=int(every_hours * 3600) if every_hours else None,
            backfill_after=int(now - backfill_days * DAY) if backfill_days else None,
        )
        return self._watch_view(w)

    def watch_remove(self, name: str) -> dict[str, Any]:
        return {"removed": self.repo.delete_watch(name)}

    def watch_list(self) -> dict[str, Any]:
        return {"watches": [self._watch_view(w) for w in self.repo.list_watches()]}

    def _watch_view(self, w: dict[str, Any]) -> dict[str, Any]:
        return {
            "name": w["name"], "subreddit": w["subreddit"], "query": w["query"], "author": w["author"],
            "enabled": bool(w["enabled"]), "keeps_back_to": iso(w["backfill_after"]),
            "every_hours": round(w["schedule_s"] / 3600, 2), "last_run": iso(w["last_run_at"]),
            "next_run": iso(w["next_run_at"]), "last_status": w["last_status"], "last_error": w["last_error"],
            "new_items_total": w["new_items_total"],
        }

    # ===================================================================================== sync ==
    @contextmanager
    def _sync_lock(self):
        """Single sync at a time across processes (CLI, MCP, worker)."""
        path = f"{self.repo.path}.sync.lock" if self.repo.path != ":memory:" else None
        if path is None:
            yield True
            return
        fd = os.open(path, os.O_CREAT | os.O_RDWR)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                yield False
                return
            yield True
        finally:
            os.close(fd)

    def sync_run(self, watch: str | None = None, only_due: bool = False, max_requests: int = 6) -> dict[str, Any]:
        now = self._now()
        if watch:
            w = self.repo.get_watch(watch)
            if not w:
                return {"error": f"no watch {watch!r}"}
            watches = [w]
        else:
            watches = self.repo.list_watches(due_before=now if only_due else None, enabled_only=True)
        with self._sync_lock() as got:
            if not got:
                return {"status": "busy", "note": "another sync is running; try again later"}
            budget = min(max_requests, self.s.hard_max_requests * 3)
            results = []
            for w in watches:
                if budget <= 0:
                    results.append({"watch": w["name"], "status": "skipped", "note": "global request budget used up"})
                    continue
                run_id = self.repo.start_sync_run(w["id"])
                try:
                    r = self.search_posts(
                        subreddit=w["subreddit"], query=w["query"], author=w["author"], after=w["backfill_after"],
                        before=None, sort="new", limit=1, max_requests=budget, max_age_hours=w["max_age_s"] / 3600,
                    )
                    prov = r["provenance"]
                    used = prov["requests_made"]
                    status = prov["status"]
                    err = "; ".join(prov["errors"]) or None
                    new = prov["new_or_updated_posts"]
                    srcs = prov["sources_used"]
                except Exception as e:  # keep the worker alive; record the failure loudly
                    used, status, err, new, srcs = 0, "error", f"{type(e).__name__}: {e}", 0, []
                budget -= max(used, 1)
                # unfinished backfill -> come back soon; finished -> normal schedule
                nxt = self._now() + (600 if status != "ok" else w["schedule_s"])
                self.repo.finish_sync_run(run_id, w["id"], status, new, used, srcs, err, nxt)
                results.append({"watch": w["name"], "status": status, "requests": used, "posts_fetched": new,
                                "sources": srcs, "error": err, "next_run": iso(nxt),
                                "note": "backlog remains; will continue on next run" if status == "partial" else ""})
            return {"status": "ok", "ran": len(results), "results": results}

    def sync_status(self) -> dict[str, Any]:
        now = self._now()
        return {
            "watches": [{**self._watch_view(w), "due": (w["next_run_at"] or 0) <= now and bool(w["enabled"])}
                        for w in self.repo.list_watches()],
            "recent_runs": [{**r, "started_at": iso(r["started_at"]), "finished_at": iso(r["finished_at"])}
                            for r in self.repo.recent_sync_runs(10)],
            "pending_requests": [{"id": r["id"], "kind": r["kind"], "payload": r["payload"]}
                                 for r in self.repo.pending_requests(limit=20)],
        }

    def process_requests(self, kinds: tuple[str, ...] = ("sync", "fetch_comments")) -> list[dict[str, Any]]:
        """Handle queued requests that need no LLM (used by `harvest worker`)."""
        done = []
        for req in self.repo.pending_requests(list(kinds), limit=20):
            if not self.repo.claim_request(req["id"]):
                continue
            try:
                if req["kind"] == "sync":
                    res = self.sync_run(watch=req["payload"].get("watch"))
                elif req["kind"] == "fetch_comments":
                    res = self.fetch_comments(req["payload"]["post_id"], force=bool(req["payload"].get("force")))
                else:
                    res = {"error": "unsupported"}
                ok = "error" not in res and res.get("status") != "busy"
                self.repo.complete_request(req["id"], "done" if ok else "failed", res)
                done.append({"id": req["id"], "kind": req["kind"], "ok": ok})
            except Exception as e:
                self.repo.complete_request(req["id"], "failed", {"error": f"{type(e).__name__}: {e}"})
                done.append({"id": req["id"], "kind": req["kind"], "ok": False})
        return done

    # ==================================================================================== ideas ==
    @staticmethod
    def idea_total(demand: float | None, feasibility: float | None, profile: str | None) -> float | None:
        """Demand-gated score: total = demand^0.6 * quality^0.4 (weighted geometric mean), where
        quality = 0.55*feasibility + 0.45*maintenance points (A100 B85 C45 D15). All inputs 0-100.
        Unlike a weighted sum, an easy-and-cheap idea nobody wants cannot outrank an idea people want."""
        if demand is None or feasibility is None:
            return None
        quality = 0.55 * feasibility + 0.45 * MAINT_POINTS.get(profile or "", 30)
        return round((max(demand, 0.0) ** 0.6) * (max(quality, 0.0) ** 0.4), 1)

    def idea_rescore(self) -> dict[str, Any]:
        """Recompute total_score of every idea with the current formula (run after the formula changes)."""
        changed = 0
        for i in self.repo.ideas_for_scoring():
            new = self.idea_total(i["demand_score"], i["feasibility_score"], i["maintenance_profile"])
            if new != i["total_score"]:
                self.repo.set_idea_total(i["id"], new)
                changed += 1
        return {"rescored": changed}

    def idea_upsert(self, title: str | None = None, idea_id: int | None = None, **f: Any) -> dict[str, Any]:
        prof = f.get("maintenance_profile")
        if prof and prof not in MAINT_POINTS:
            return {"error": "maintenance_profile must be A, B, C or D"}
        for k in ("demand_score", "feasibility_score"):
            if f.get(k) is not None and not (0 <= float(f[k]) <= 100):
                return {"error": f"{k} must be 0-100"}
        if f.get("status") and f["status"] not in ("new", "validating", "building", "shipped", "dropped"):
            return {"error": "status must be new|validating|building|shipped|dropped"}
        existing = self.repo.get_idea(idea_id) if idea_id else None
        if idea_id and not existing:
            return {"error": f"no idea {idea_id}"}
        if not idea_id and not title:
            return {"error": "title required for a new idea"}
        merged = {**(existing or {}), **{k: v for k, v in f.items() if v is not None}}
        if title:
            merged["title"] = title
        fields = {k: merged.get(k) for k in ("title", "problem_statement", "personas", "domain", "status",
                                              "maintenance_profile", "revenue_model", "build_effort", "demand_score",
                                              "feasibility_score", "notes_md", "project") if k in merged}
        if "project" in fields and fields["project"]:  # keep the link to the project row, not only its name
            pr = self.repo.project_row(fields["project"])
            fields["project_id"] = pr["id"] if pr else None
        fields["total_score"] = self.idea_total(merged.get("demand_score"), merged.get("feasibility_score"),
                                                merged.get("maintenance_profile"))
        new_id = self.repo.upsert_idea(idea_id, fields)
        return {"idea_id": new_id, "total_score": fields["total_score"]}

    def idea_link_evidence(self, idea_id: int, items: list[dict[str, Any]]) -> dict[str, Any]:
        if not self.repo.get_idea(idea_id):
            return {"error": f"no idea {idea_id}"}
        bad = [i for i in items if i.get("kind") not in ("post", "comment") or not i.get("ref_id")]
        if bad:
            return {"error": "each item needs kind (post|comment) and ref_id", "bad": bad[:3]}
        return {"linked": self.repo.link_idea_evidence(idea_id, items)}

    def idea_list(self, status: str | None = None, profiles: list[str] | None = None,
                  min_total: float | None = None, limit: int = 25) -> dict[str, Any]:
        return {"ideas": self.repo.list_ideas(status, profiles, min_total, min(limit, 100))}

    def idea_get(self, idea_id: int) -> dict[str, Any]:
        idea = self.repo.get_idea(idea_id)
        if not idea:
            return {"error": f"no idea {idea_id}"}
        ev = self.repo.idea_evidence(idea_id)
        posts = [e for e in ev if e["kind"] == "post" and e["subreddit"]]
        hint = {
            "evidence_posts": len(posts),
            "evidence_comments": sum(1 for e in ev if e["kind"] == "comment"),
            "distinct_subreddits": len({e["subreddit"] for e in ev if e["subreddit"]}),
            "total_comments_on_evidence": sum(e["num_comments"] or 0 for e in posts),
            "total_score_on_evidence": sum(e["score"] or 0 for e in posts),
        }
        for e in ev:
            link = e.pop("permalink", None)
            if link and e["kind"] == "comment":
                link = f"{link.rstrip('/')}/{e['ref_id']}/"  # reddit resolves post-permalink + comment id
            e["url"] = reddit_url(link)
            e["created"] = iso(e.pop("created_utc", None))
        return {"idea": idea, "evidence": ev, "demand_hint": hint,
                "scoring": "total = demand^0.6 * (0.55*feasibility + 0.45*maintenance)^0.4 (maintenance A100 B85 C45 D15)"}
