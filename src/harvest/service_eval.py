"""Evaluation harness service (Research Quality v1, C1). Mixed into HarvestService.

Purpose: measure how good the labelling pipeline is, on a fixed, isolated, 60-post set, before anything is changed.

Isolation: every write below goes to an eval_* table. Production classifications, findings, insights, tags, projects and
statistics are only READ (to build a frozen snapshot and to copy the existing labels as a baseline). The single exception
is eval_fetch_comments, an explicit collection step that is off unless asked for.

Reference labels are never invented silently:
  * 'agreed'      the independent runs gave the same labels: provisional reference, basis=model_consensus
  * 'tools_only'  they differ only in tool names: provisional reference with the union of names
  * 'pending'     they disagree on a signal/enum field: NO reference until a human adjudicates
  * 'adjudicated' a human decided (basis=human): the only ground truth
A random subset of 'agreed' items is selected for the human to confirm, which measures how trustworthy the model
consensus is."""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from . import classify, eval_metrics as M, eval_select as S
from .core.models import Attempt, Routed
from .timeutil import iso

HOLDOUT_NOTE = ("The holdout (split=test) exists to measure, not to tune. Scoring it is logged and returns aggregates only, "
                "never per-item errors. Do not adjust prompts, taxonomies or profiles after looking at holdout results; "
                "if you do, build a new set. This protection is procedural plus an audit log, not access control.")
CAVEAT = ("Small sample: every rate carries a Wilson 95% interval. Read the interval, not the point value. "
          "Reference labels marked model_consensus are provisional; only basis=human is ground truth.")
BASELINE_CONTEXT = {"recorded": False,
                    "note": "production prediction imported as-is; the exact text the labeller saw was not recorded at the time"}


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _post_type(snap: dict[str, Any]) -> str:
    d = (snap.get("domain") or "").lower()
    if snap.get("is_self"):
        return "self"
    return "image" if d == "i.redd.it" else "video" if d == "v.redd.it" else "link"


RETRIEVED_STATES = ("retrieved", "retrieved_partial", "genuinely_zero", "unavailable_in_archive", "unavailable_deleted")


def comment_retrieval(reported: int, st: dict[str, Any]) -> str:
    """How a post's comments ended up in the frozen context. Distinguishes success from emptiness from failure:
    retrieved / retrieved_partial (<80% of the reported count) / genuinely_zero (the archive reports 0) /
    unavailable_in_archive (reports N but returned none) / unavailable_deleted (only removed or deleted ones) / not_fetched."""
    if reported == 0 and st["total"] == 0:
        return "genuinely_zero"
    if st["usable"] > 0:
        return "retrieved" if (reported == 0 or st["usable"] >= 0.8 * reported) else "retrieved_partial"
    if st["total"] > 0:
        return "unavailable_deleted"
    if not st["post_comments_fetched_at"]:
        return "not_fetched"
    return "unavailable_in_archive"


class EvalService:
    # ============================================================================================ helpers ==
    def _eval_set(self, ref: str | int) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        s = self.repo.eval_get_set(ref)
        if not s:
            names = [x["name"] for x in self.repo.eval_list_sets()]
            return None, {"error": f"no evaluation set {ref!r}", "existing_sets": names}
        return s, None

    def _eval_comment_patch(self, post_id: str, reported: int, op: str | None, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        """The comment part of a snapshot, with provenance: where they came from, when, how many, and a content hash."""
        comments = self.repo.eval_post_comments(post_id, 15)
        shown = [{"id": c["id"], "author": c["author"], "is_op": bool(op and c["author"] == op),
                  "score": c["score"], "depth": c["depth"], "body": (c["body"] or "")[:1500]} for c in comments]
        st = self.repo.eval_comment_stats(post_id)
        fetched = st["last_fetched"] or st["post_comments_fetched_at"]
        ctx = {"retrieval": comment_retrieval(reported, st), "reported_frozen": reported, "reported_at_fetch": st["reported_now"],
               "stored_total": st["total"], "usable": st["usable"], "removed_or_deleted": st["unusable"],
               "completeness": round(min(st["usable"] / reported, 1.0), 2) if reported else None, "sources": st["sources"],
               "fetched_at": fetched, "fetched_at_iso": iso(fetched) if fetched else None, "shown": len(shown),
               "comments_hash": _h(json.dumps(shown, sort_keys=True)), "attached_at": self._now(), **(extra or {})}
        return {"comments": shown, "comments_stored": st["usable"], "comments_hash": ctx["comments_hash"], "comments_context": ctx}

    def _eval_snapshot(self, post: dict[str, Any]) -> dict[str, Any]:
        snap = {
            "id": post["id"], "subreddit": post["subreddit"], "author": post["author"], "title": post["title"],
            "body": post["selftext"] or "", "url": post["url"], "permalink": post["permalink"], "domain": post["domain"],
            "score": post["score"], "num_comments": post["num_comments"], "upvote_ratio": post["upvote_ratio"],
            "created_utc": post["created_utc"], "flair": post["link_flair_text"], "is_self": post["is_self"],
        }
        snap.update(self._eval_comment_patch(post["id"], post["num_comments"] or 0, post["author"], {"method": "stored_at_build"}))
        return snap

    @staticmethod
    def _eval_comments_note(snap: dict[str, Any], shown: int) -> str:
        ctx = snap.get("comments_context") or {}
        rep, retr = snap.get("num_comments") or 0, ctx.get("retrieval")
        if snap.get("comments_stored"):
            part = " (partial: the archive returned fewer than reported)" if retr == "retrieved_partial" else ""
            return f"{shown} of {snap['comments_stored']} usable stored comments shown; the post reports {rep}{part}"
        if retr == "genuinely_zero":
            return "the post has no comments"
        if retr in ("unavailable_in_archive", "unavailable_deleted"):
            return f"the post reports {rep} comments but none could be retrieved (archive returned none): judge from the body only"
        return "comments are not stored for this post: judge from the body only"

    def _eval_render(self, snap: dict[str, Any], profile: str, max_chars: int = 800) -> tuple[dict[str, Any], dict[str, Any]]:
        """What the labeller is shown, and a record of exactly that. Deterministic: same snapshot + profile = same bytes."""
        body = snap.get("body") or ""
        if profile == "legacy":
            sent = body.strip()[:max_chars]
            item = {"id": snap["id"], "subreddit": snap["subreddit"], "title": snap["title"],
                    "text": sent + ("…[truncated]" if len(body.strip()) > max_chars else ""),
                    "score": snap["score"], "num_comments": snap["num_comments"], "created": iso(snap["created_utc"]),
                    "url": snap["url"]}
            n_comments = 0
            trunc = len(body.strip()) > max_chars
        else:  # 'full'
            cap = 6000
            sent = body[:cap]
            trunc = len(body) > cap
            cm = snap["comments"][:8]
            item = {"id": snap["id"], "subreddit": snap["subreddit"], "title": snap["title"], "author": snap["author"],
                    "created": iso(snap["created_utc"]), "post_type": _post_type(snap), "link_domain": snap["domain"],
                    "flair": snap["flair"], "score": snap["score"], "upvote_ratio": snap["upvote_ratio"],
                    "num_comments_reported": snap["num_comments"], "comments_stored": snap["comments_stored"],
                    "body": sent + ("…[truncated]" if trunc else ""),
                    "comments": [{"author": c["author"], "is_op": c["is_op"], "score": c["score"], "depth": c["depth"],
                                  "text": c["body"][:600] + ("…" if len(c["body"]) > 600 else "")} for c in cm],
                    "comments_note": self._eval_comments_note(snap, len(cm)),
                    "url": snap["url"]}
            n_comments = len(cm)
        meta = {"profile": profile, "max_chars": max_chars if profile == "legacy" else 6000, "body_chars_total": len(body),
                "body_chars_sent": len(sent), "truncated": trunc, "comments_shown": n_comments,
                "comments_stored": snap["comments_stored"],
                "rendered_sha256": _h(json.dumps(item, sort_keys=True, ensure_ascii=False))}
        return item, meta

    def _eval_aliases(self, s: dict[str, Any]) -> dict[str, str]:
        return {M.norm_tool(k): M.norm_tool(v) for k, v in (s["spec"].get("tool_aliases") or {}).items()}

    def _eval_inputs(self, set_id: int) -> list[dict[str, Any]]:
        return [r for r in self.repo.eval_list_runs(set_id) if r["kind"] in ("baseline", "reviewer")]

    # ============================================================================================== build ==
    def eval_build_set(self, name: str, project: str, taxonomy: str | None = None, size: int = 60, test_size: int = 20,
                       seed: int = 20260101, existing_target: int = 24, targets: dict[str, Any] | None = None,
                       tool_aliases: dict[str, str] | None = None, import_baseline: bool = True,
                       dry_run: bool = False, must_include: dict[str, str] | None = None) -> dict[str, Any]:
        """Select `size` stored posts of the project's sources, stratified, and freeze them (title, body, stored
        comments) in an isolated eval set. Existing production labels of the taxonomy are copied as the 'baseline' run.
        dry_run=true shows the selection without writing anything."""
        if not (name or "").strip():
            return {"error": "name required"}
        if self.repo.eval_get_set(name):
            return {"error": f"evaluation set {name!r} already exists; sets are immutable, choose a new name"}
        if not (0 < test_size < size):
            return {"error": "need 0 < test_size < size"}
        p, err = self._project(project)
        if err:
            return err
        tax, err, tnote = self._resolve_tax(taxonomy, project)
        if err:
            return err
        subs = [x["subreddit"] for x in self.repo.project_sources(p["id"]) if x["role"] != "rejected"]
        pool = self.repo.eval_pool_posts(subs)
        if len(pool) < size:
            return {"error": f"only {len(pool)} usable posts in the project's sources; need {size}"}
        prod = self.repo.eval_production_labels(tax["id"])
        pool_ids = {x["id"] for x in pool}
        existing_ids = {r["item_id"] for r in prod} & pool_ids
        forced = {k: v for k, v in (must_include or {}).items() if k in pool_ids}
        sel = S.select_items(pool, existing_ids, size, max(len(forced), min(existing_target, len(existing_ids))), seed, targets,
                             must_include=forced)
        splits = S.assign_splits(sel["items"], test_size, seed)
        by_id = {r["item_id"]: r for r in prod}
        rows = []
        for c in sel["items"]:
            post = c["post"]
            snap = self._eval_snapshot(post)
            rows.append({"post_id": post["id"], "split": splits[post["id"]], "stratum": c["stratum"], "reason": c["reason"],
                         "content_hash": S.content_hash(post["title"], post["selftext"]), "snapshot": snap})
        flat = [{**r["stratum"], "split": r["split"]} for r in rows]
        spec = {
            "selector": S.SELECTOR_VERSION, "seed": seed, "size": size, "test_size": test_size, "dev_size": size - test_size,
            "project": p["name"], "sources": subs, "taxonomy": {"id": tax["id"], "name": tax["name"], "version": tax["version"]},
            "must_include": forced, "must_include_missing_from_pool": sorted(set(must_include or {}) - set(forced)),
            "representativeness_note": ("deliberately includes known failure cases (must_include) and keeps existing labelled posts, "
                                        "so rates measured here are NOT population estimates of production quality"),
            "existing_target": existing_target, "existing_included": sum(1 for c in sel["items"] if c["existing"]),
            "existing_production_labels_total": len(prod), "existing_labels_in_pool": len(existing_ids),
            "requested_targets": targets, "targets_used": sel["targets"], "achieved": sel["achieved"], "unmet_targets": sel["unmet"],
            "pool_size": sel["pool_size"], "pool_by_source": sel["pool_by_source"],
            "date_range": [iso(sel["date_range"][0]), iso(sel["date_range"][1])], "date_bands": sel["date_bands"],
            "date_band_meaning": "relative to each source's own stored window (see source_windows), so short-history sources are spread too",
            "source_windows": {k: [iso(v[0]), iso(v[1])] for k, v in sel["source_windows"].items()},
            "achieved_by_calendar_week": {w: sum(1 for c in sel["items"] if c["post"]["created_utc"] and
                                                 iso(c["post"]["created_utc"] - (c["post"]["created_utc"] % 604800))[:10] == w)
                                          for w in sorted({iso(c["post"]["created_utc"] - (c["post"]["created_utc"] % 604800))[:10]
                                                           for c in sel["items"] if c["post"]["created_utc"]})},
            "split_by_source": {s: {sp: sum(1 for r in flat if r["source"] == s and r["split"] == sp) for sp in ("dev", "test")}
                                for s in sorted({r["source"] for r in flat})},
            "split_by_engagement": {b: {sp: sum(1 for r in flat if r["eng"] == b and r["split"] == sp) for sp in ("dev", "test")}
                                    for b in S.ENG_BANDS},
            "tool_aliases": {M.norm_tool(k): M.norm_tool(v) for k, v in (tool_aliases or {}).items()},
            "exclusions": "removed or deleted posts are not candidates (they cannot be labelled)",
            "hint_note": "content hints (launch, question, complaint, ...) are keyword heuristics used only to diversify the "
                         "sample. They are not labels. Real type coverage is reported after the reference exists (eval_status).",
            "selection_method": "greedy balanced stratified selection over source, date band, engagement band, body length, "
                                "content hint and stored-comments availability; seeded jitter breaks ties",
            "taxonomy_note": tnote,
        }
        out: dict[str, Any] = {"set": name, "dry_run": dry_run, "size": len(rows), "spec": spec,
                               "sample_reasons": {r["post_id"]: r["reason"] for r in rows[:8]}}
        if dry_run:
            return out
        sid = self.repo.eval_create_set(name, p["id"], tax["id"], seed, spec, rows, self._now())
        out["set_id"] = sid
        if import_baseline:
            in_set = {r["post_id"] for r in rows}
            run_id = self.repo.eval_create_run(
                sid, "baseline", "baseline-production", tax["id"], "unknown",
                {"source": "classifications table, copied read-only", "taxonomy": tax["name"], "taxonomy_version": tax["version"],
                 "production_labels_total": len(prod), "imported": len(in_set & set(by_id)),
                 "not_in_set": sorted(set(by_id) - in_set), "classified_by": sorted({r["classified_by"] for r in prod}),
                 "note": "model predictions made during the acceptance test from short previews; NOT ground truth"},
                "import", self._now())
            lab = []
            for pid in sorted(in_set & set(by_id)):
                r = by_id[pid]
                labels = json.loads(r["labels_json"])
                lab.append({"post_id": pid, "labels": labels, "is_positive": r["is_positive"],
                            "rationale": r["rationale"], "context": BASELINE_CONTEXT})
            self.repo.eval_insert_labels(run_id, lab, self._now())
            out["baseline_imported"] = len(lab)
        out["next"] = ("Label the set independently with eval_start_run(kind='reviewer') + eval_next_batch + eval_save_labels, "
                       "then eval_compare, then adjudicate with eval_review_queue + eval_adjudicate.")
        return out

    _eval_sleep = staticmethod(time.sleep)

    def eval_fetch_comments(self, set_name: str, max_requests: int = 0, post_ids: list[str] | None = None,
                            pause_s: float = 6.0) -> dict[str, Any]:
        """OPTIONAL collection step for comment context.

        max_requests=0 only lists what would be fetched (no network, no writes). With max_requests=N it fetches at most
        N archive requests in total (a hard cap: tree-then-flat fallback counts as two), one post at a time with a pause,
        and never retries. Post content and content_hash stay frozen; only the comment part of the snapshot is replaced,
        together with provenance (source, time, counts, removed/deleted, hash) and a retrieval status:
        retrieved | retrieved_partial | genuinely_zero | unavailable_in_archive | unavailable_deleted | failed.
        Posts that carry a label from any reviewer or candidate run are never touched (their context is what they saw);
        imported baseline labels do not block, because the baseline's context was never recorded."""
        s, err = self._eval_set(set_name)
        if err:
            return err
        sid = s["id"]
        items = {i["post_id"]: i for i in self.repo.eval_items(sid)}
        locked_ctx = self.repo.eval_labelled_by_reviewers(sid)
        refused: list[dict[str, str]] = []

        def usable(pid: str) -> int:
            return items[pid]["snapshot"].get("comments_stored") or 0

        if post_ids:
            todo = []
            for pid in post_ids:
                if pid not in items:
                    refused.append({"post_id": pid, "reason": "not in this set"})
                elif pid in locked_ctx:
                    refused.append({"post_id": pid, "reason": "labelled by a reviewer or candidate run: its context is frozen"})
                elif usable(pid) > 0:
                    refused.append({"post_id": pid, "reason": "already has usable stored comments"})
                else:
                    todo.append(pid)
        else:
            todo = [pid for pid, it in items.items() if (it["snapshot"]["num_comments"] or 0) >= 5 and usable(pid) == 0
                    and pid not in locked_ctx
                    and (it["snapshot"].get("comments_context") or {}).get("retrieval") not in RETRIEVED_STATES]
        todo.sort()
        if max_requests <= 0:
            return {"would_fetch": todo, "count": len(todo), "refused": refused,
                    "hint": "pass max_requests=N (hard cap on archive requests) to fetch; post_ids=[...] restricts it"}

        # 1) provenance for snapshots that predate it (no network): comments already stored, never altered
        backfilled = []
        for pid, it in items.items():
            if "comments_context" not in it["snapshot"] and pid not in locked_ctx:
                self.repo.eval_patch_snapshot_comments(sid, pid, self._eval_comment_patch(
                    pid, it["snapshot"]["num_comments"] or 0, it["snapshot"]["author"], {"method": "stored_before_provenance"}))
                backfilled.append(pid)

        # 2) fetch under a hard cap on real network requests
        used = [0]
        orig = self.router.fetch

        def capped(kind: str, params: dict[str, Any], accept=None, only=None) -> Routed:
            remaining = max_requests - used[0]
            if remaining <= 0:
                return Routed(None, [Attempt("-", "skipped", "evaluation request cap reached", network=False)])
            chain = [x for x in self.router.routes.get(kind, []) if only is None or x in only]
            routed = orig(kind, params, accept=accept, only=chain[:remaining] if len(chain) > remaining else only)
            used[0] += routed.requests
            return routed

        results: list[dict[str, Any]] = []
        not_attempted: list[str] = []
        self.router.fetch = capped
        try:
            for n, pid in enumerate(todo):
                if used[0] >= max_requests:
                    not_attempted.append(pid)
                    continue
                before = used[0]
                res = self.fetch_comments(pid)
                spent = used[0] - before
                snap = items[pid]["snapshot"]
                reported = snap["num_comments"] or 0
                if "error" in res:
                    attempts = [f"{a['status']}: {a['message'][:70]}" for a in res.get("attempts", [])]
                    patch = self._eval_comment_patch(pid, reported, snap["author"], {"retrieval": "failed", "method": "failed",
                                                                                      "requests_used": spent, "attempts": attempts})
                    self.repo.eval_patch_snapshot_comments(sid, pid, patch)
                    results.append({"post_id": pid, "status": "failed", "requests": spent, "attempts": attempts})
                    retry = max([a.get("retry_after_s", 0) for a in res.get("attempts", [])] or [0])
                    if retry:
                        self._eval_sleep(min(retry, 60))
                else:
                    method = "cache" if res.get("from_cache") else ("flat" if any("flat" in x for x in res.get("notes", [])) else "tree")
                    patch = self._eval_comment_patch(pid, reported, snap["author"], {
                        "method": method, "requests_used": spent, "source": res.get("source")})
                    self.repo.eval_patch_snapshot_comments(sid, pid, patch)
                    c = patch["comments_context"]
                    results.append({"post_id": pid, "status": c["retrieval"], "requests": spent, "usable": c["usable"],
                                    "reported": reported, "removed_or_deleted": c["removed_or_deleted"], "method": method})
                if n < len(todo) - 1:
                    self._eval_sleep(pause_s)
        finally:
            self.router.fetch = orig
        by_status: dict[str, int] = {}
        for r in results:
            by_status[r["status"]] = by_status.get(r["status"], 0) + 1
        return {"requests_used": used[0], "request_cap": max_requests, "attempted": len(results), "by_status": by_status,
                "results": results, "not_attempted": not_attempted, "refused": refused,
                "provenance_attached_without_network": backfilled}

    # ============================================================================================== runs ==
    def eval_start_run(self, set_name: str, label: str, kind: str = "reviewer", taxonomy: str | None = None, profile: str = "full",
                       max_chars: int = 800, config: dict[str, Any] | None = None, by: str = "claude") -> dict[str, Any]:
        """kind=reviewer: an independent, blind labelling used to form the reference (must use the set's taxonomy).
        kind=candidate: a pipeline version being measured. profile: 'full' (whole body + comments) or 'legacy'
        (title + first max_chars of the body, like production)."""
        s, err = self._eval_set(set_name)
        if err:
            return err
        if kind not in ("reviewer", "candidate"):
            return {"error": "kind must be reviewer | candidate (the baseline is imported when the set is built)"}
        if profile not in ("full", "legacy"):
            return {"error": "profile must be full | legacy"}
        if not (label or "").strip():
            return {"error": "label required"}
        if self.repo.eval_get_run(s["id"], label):
            return {"error": f"run {label!r} already exists in set {s['name']!r}; labels are never overwritten, use a new label"}
        if s["locked_at"] and kind == "reviewer":
            return {"error": "set is locked: reviewer runs can no longer form the reference. Start a candidate run instead"}
        if taxonomy:
            t = self.repo.get_taxonomy(taxonomy)
            if not t:
                return {"error": f"no taxonomy {taxonomy!r}"}
        else:
            t = self.repo.eval_taxonomy_by_id(s["taxonomy_id"])
        if kind == "reviewer" and t["id"] != s["taxonomy_id"]:
            return {"error": "reviewer runs must use the set's own taxonomy version, because they form its reference"}
        cfg = dict(config or {})
        cfg["max_chars"] = max_chars
        rid = self.repo.eval_create_run(s["id"], kind, label, t["id"], profile, cfg, by, self._now())
        return {"run": label, "run_id": rid, "kind": kind, "taxonomy": f"{t['name']}@v{t['version']}", "profile": profile,
                "next": f"eval_next_batch(set={s['name']!r}, run={label!r})"}

    def _eval_split_gate(self, s: dict[str, Any], run: dict[str, Any], split: str, confirm: bool, action: str) -> dict[str, Any] | None:
        if split not in ("dev", "test", "all"):
            return {"error": "split must be dev | test | all"}
        if split == "dev":
            return None
        if run["kind"] == "reviewer":
            return None            # the blind reviewer must label the holdout too: it is how the reference is formed
        if not s["locked_at"]:
            return {"error": "the holdout can only be used by candidate runs once the set is locked (eval_lock freezes the reference)"}
        if not confirm:
            return {"error": "holdout access needs confirm_holdout=true. " + HOLDOUT_NOTE}
        return None

    def eval_next_batch(self, set_name: str, run: str, limit: int = 10, split: str = "dev", confirm_holdout: bool = False,
                        include_rubric: bool | None = None) -> dict[str, Any]:
        """Next posts for this run to label. BLIND: shows no existing labels, no reference, no other run's labels."""
        s, err = self._eval_set(set_name)
        if err:
            return err
        r = self.repo.eval_get_run(s["id"], run)
        if not r:
            return {"error": f"no run {run!r}: start it with eval_start_run"}
        if r["kind"] == "baseline":
            return {"error": "the baseline run is imported, not labelled"}
        gate = self._eval_split_gate(s, r, split, confirm_holdout, "label")
        if gate:
            return gate
        done = set(self.repo.eval_run_labels(r["id"]))
        items = [i for i in self.repo.eval_items(s["id"], split) if i["post_id"] not in done]
        items.sort(key=lambda i: _h(f"{s['seed']}:{run}:{i['post_id']}"))
        limit = max(1, min(limit, 15))
        batch = items[:limit]
        if any(i["split"] == "test" for i in batch):
            self.repo.eval_log_holdout(s["id"], run, "label", f"served {sum(1 for i in batch if i['split'] == 'test')} holdout item(s)", self._now())
        max_chars = (r["config"] or {}).get("max_chars", 800)
        out_items = [self._eval_render(i["snapshot"], r["profile"], max_chars)[0] for i in batch]
        out: dict[str, Any] = {"set": s["name"], "run": run, "profile": r["profile"], "items": out_items,
                               "remaining_in_split": len(items) - len(batch)}
        sent = getattr(self, "_eval_rubric_sent", None)
        if sent is None:
            sent = self._eval_rubric_sent = set()
        if include_rubric or (include_rubric is None and (s["id"], run) not in sent):
            t = self.repo.eval_taxonomy_by_id(r["taxonomy_id"])
            out["rubric_md"], out["schema"] = t["rubric_md"], t["schema"]
            sent.add((s["id"], run))
        out["instructions"] = ("Label each item on its own merits with the schema above. Give a one-sentence rationale per item. "
                               "Do not look up or infer any earlier label for these posts. Then call eval_save_labels.")
        if not batch:
            out["done"] = True
        return out

    def eval_save_labels(self, set_name: str, run: str, results: list[dict[str, Any]], confirm_holdout: bool = False) -> dict[str, Any]:
        """results: [{post_id, labels, rationale}]. Labels are validated against the run's taxonomy. A label that
        already exists is never overwritten (use a new run)."""
        s, err = self._eval_set(set_name)
        if err:
            return err
        r = self.repo.eval_get_run(s["id"], run)
        if not r:
            return {"error": f"no run {run!r}"}
        if r["kind"] == "baseline":
            return {"error": "the baseline run is read-only"}
        if r["kind"] == "reviewer" and s["locked_at"]:
            return {"error": "set is locked: reviewer labels are frozen"}
        t = self.repo.eval_taxonomy_by_id(r["taxonomy_id"])
        schema, pos_field = t["schema"], t["schema"].get("positive_field")
        items = {i["post_id"]: i for i in self.repo.eval_items(s["id"])}
        max_chars = (r["config"] or {}).get("max_chars", 800)
        rows, rejected = [], []
        for res in results:
            pid = str(res.get("post_id") or "")
            if pid not in items:
                rejected.append({"post_id": pid, "problems": ["not an item of this set"]})
                continue
            if items[pid]["split"] == "test" and r["kind"] != "reviewer":
                if not s["locked_at"] or not confirm_holdout:
                    rejected.append({"post_id": pid, "problems": ["holdout item: needs a locked set and confirm_holdout=true"]})
                    continue
            labels = res.get("labels") or {}
            problems = classify.validate_labels(schema, labels)
            if not (res.get("rationale") or "").strip():
                problems.append("rationale required (one sentence)")
            if problems:
                rejected.append({"post_id": pid, "problems": problems})
                continue
            _, ctx = self._eval_render(items[pid]["snapshot"], r["profile"], max_chars)
            rows.append({"post_id": pid, "labels": labels, "is_positive": int(bool(labels.get(pos_field))) if pos_field else None,
                         "rationale": str(res["rationale"]).strip()[:600], "context": ctx})
        saved, existing = self.repo.eval_insert_labels(r["id"], rows, self._now())
        out: dict[str, Any] = {"saved": saved, "already_labelled": existing, "rejected": rejected,
                               "labelled_total": len(self.repo.eval_run_labels(r["id"])), "set_items": len(items)}
        if rejected:
            out["hint"] = "fix the listed problems and resend only the rejected items"
        return out

    # ========================================================================================== reference ==
    def eval_compare(self, set_name: str, audit_size: int = 10) -> dict[str, Any]:
        """Compare the independent input runs (baseline + reviewer runs) item by item and record disagreements
        explicitly. Disagreements stay 'pending' until a human adjudicates them. Re-runnable: adjudicated and excluded
        items are never touched."""
        s, err = self._eval_set(set_name)
        if err:
            return err
        if s["locked_at"]:
            return {"error": "set is locked"}
        runs = self._eval_inputs(s["id"])
        if not [r for r in runs if r["kind"] == "reviewer"]:
            return {"error": "need at least one reviewer run. The baseline only covers items that had a production label, so "
                             "use two independent reviewer runs to cover every item"}
        t = self.repo.eval_taxonomy_by_id(s["taxonomy_id"])
        schema, pos_field, aliases = t["schema"], t["schema"].get("positive_field"), self._eval_aliases(s)
        labels = {r["label"]: self.repo.eval_run_labels(r["id"]) for r in runs}
        reviewers = [r["label"] for r in runs if r["kind"] == "reviewer"]
        ref = self.repo.eval_reference(s["id"])
        now = self._now()
        counts = {"agreed": 0, "tools_only": 0, "pending": 0, "incomplete": 0, "kept_human": 0}
        mismatched: dict[str, dict[str, str | None]] = {}
        for it in self.repo.eval_items(s["id"], with_snapshot=False):
            pid = it["post_id"]
            if ref.get(pid, {}).get("status") in ("adjudicated", "excluded"):
                counts["kept_human"] += 1
                continue
            have = {lb: labels[lb][pid] for lb in labels if pid in labels[lb]}
            primary = next((lb for lb in reviewers if lb in have), None)
            if len(have) < 2 or primary is None:      # a reference needs two independent labels, at least one from a reviewer
                self.repo.eval_upsert_reference(s["id"], pid, now, status="incomplete", labels=None, is_positive=None, basis=None,
                                                disagreements={"labelled_by": sorted(have), "missing_runs": sorted(set(labels) - set(have)),
                                                               "needs": "a second independent label (another reviewer run)"})
                counts["incomplete"] += 1
                continue
            seen_ctx = {lb: have[lb]["context"].get("rendered_sha256") for lb in reviewers if lb in have}
            if len(set(seen_ctx.values())) > 1:        # two reviewers must have judged exactly the same frozen context
                mismatched[pid] = seen_ctx
            diffs = M.field_diffs(schema, [v["labels"] for v in have.values()], aliases)
            # the positive field also disagrees when runs differ on is_positive even if labels lack the key
            pos_vals = {bool(v["is_positive"]) for v in have.values()}
            if pos_field and len(pos_vals) > 1:
                diffs.setdefault(pos_field, [bool(v["is_positive"]) for v in have.values()])
            detail = {f: {lb: (sorted(M.tool_set(v["labels"].get(f), aliases)) if schema["fields"][f]["type"] == "list" else v["labels"].get(f))
                          for lb, v in have.items()} for f in diffs}
            if pid in mismatched:
                detail["_context_mismatch"] = mismatched[pid]
            if any(schema["fields"][f]["type"] != "list" for f in diffs):
                status = "pending"
            elif diffs:
                status = "tools_only"
            else:
                status = "agreed"
            if status == "pending":
                self.repo.eval_upsert_reference(s["id"], pid, now, status="pending", labels=None, is_positive=None, basis=None,
                                                disagreements=detail)
            else:
                lab = dict(have[primary]["labels"])
                if "tools" in schema["fields"] and status == "tools_only":
                    seen, union = set(), []
                    for v in have.values():
                        for x in (v["labels"].get("tools") or []):
                            k = M.norm_tool(x, aliases)
                            if k and k not in seen:
                                seen.add(k)
                                union.append(x)
                    lab["tools"] = union
                self.repo.eval_upsert_reference(s["id"], pid, now, status=status, labels=lab, is_positive=int(bool(have[primary]["is_positive"])),
                                                basis="model_consensus", disagreements=detail or None)
            counts[status] += 1
        # random audit subset of the agreed items, stable across calls (hash order); earlier picks are kept
        ref = self.repo.eval_reference(s["id"])
        agreed = sorted((p for p, r in ref.items() if r["status"] in ("agreed", "tools_only")), key=lambda p: _h(f"{s['seed']}:audit:{p}"))
        already = [p for p in agreed if ref[p]["audit_selected"]]
        for p in [p for p in agreed if p not in already][: max(0, audit_size - len(already))]:
            self.repo.eval_upsert_reference(s["id"], p, now, audit_selected=1)
        return {"set": s["name"], "inputs": [r["label"] for r in runs], "reviewer_runs": reviewers, "counts": counts,
                "audit_selected": min(audit_size, len(agreed)) if agreed else 0,
                "context_mismatch": {"items": sorted(mismatched), "detail": mismatched,
                                     "meaning": "reviewers saw different rendered context for these items; their labels are not comparable"
                                     if mismatched else "none: all reviewer labels were made on identical frozen context"},
                "next": "eval_review_queue to see what needs a human decision; nothing is resolved automatically"}

    def eval_review_queue(self, set_name: str, split: str = "dev", which: str = "all", limit: int = 8, offset: int = 0) -> dict[str, Any]:
        """Items that need the human: disagreements ('pending') and the random audit subset of agreed items. Shows the
        post, what each run said and why, and which fields differ."""
        s, err = self._eval_set(set_name)
        if err:
            return err
        if split not in ("dev", "test", "all"):
            return {"error": "split must be dev | test | all"}
        if which not in ("pending", "audit", "all"):
            return {"error": "which must be pending | audit | all"}
        ref = self.repo.eval_reference(s["id"])
        runs = self._eval_inputs(s["id"])
        run_labels = {r["label"]: self.repo.eval_run_labels(r["id"]) for r in runs}
        want = []
        for it in self.repo.eval_items(s["id"], split):
            r = ref.get(it["post_id"])
            if not r:
                continue
            is_pending = r["status"] == "pending"
            is_audit = bool(r["audit_selected"]) and r["status"] in ("agreed", "tools_only")
            if (which in ("pending", "all") and is_pending) or (which in ("audit", "all") and is_audit):
                want.append((it, r, "disagreement" if is_pending else "audit of agreed item"))
        want.sort(key=lambda x: (x[2] != "disagreement", _h(f"{s['seed']}:q:{x[0]['post_id']}")))
        page = want[offset: offset + max(1, min(limit, 15))]
        if any(it["split"] == "test" for it, _, _ in page):
            self.repo.eval_log_holdout(s["id"], None, "adjudicate_view", f"{sum(1 for it, _, _ in page if it['split'] == 'test')} holdout item(s) shown", self._now())
        out_items = []
        for it, r, why in page:
            rendered, _ = self._eval_render(it["snapshot"], "full")
            out_items.append({
                "post_id": it["post_id"], "split": it["split"], "why": why, "post": rendered,
                "runs": {lb: {"labels": run_labels[lb][it["post_id"]]["labels"], "rationale": run_labels[lb][it["post_id"]]["rationale"],
                              "context_shown": run_labels[lb][it["post_id"]]["context"].get("profile", "unknown")}
                         for lb in run_labels if it["post_id"] in run_labels[lb]},
                "differing_fields": r["disagreements"] if r["status"] == "pending" else None,
                "provisional_reference": r["labels"] if r["status"] != "pending" else None})
        out = {"set": s["name"], "split": split, "total_waiting": len(want), "shown": len(out_items), "items": out_items,
               "how_to_answer": ("eval_adjudicate(decisions=[{post_id, take: <run label>|'consensus', override: {field: value}, "
                                 "off_topic: true|false, note}, ...]). take copies that run's labels; override changes single fields; "
                                 "labels: {...} gives a complete label set; exclude: true with a note drops an unlabelable post.")}
        if split in ("test", "all"):
            out["warning"] = "these include holdout items. " + HOLDOUT_NOTE
        return out

    def eval_adjudicate(self, set_name: str, decisions: list[dict[str, Any]], by: str = "human") -> dict[str, Any]:
        """Record human decisions. Only a human decision creates basis=human reference labels. Labels are validated
        against the set's taxonomy. Locked sets are immutable."""
        s, err = self._eval_set(set_name)
        if err:
            return err
        if s["locked_at"]:
            return {"error": "set is locked; build a new set to revise the reference"}
        t = self.repo.eval_taxonomy_by_id(s["taxonomy_id"])
        schema, pos_field = t["schema"], t["schema"].get("positive_field")
        runs = {r["label"]: self.repo.eval_run_labels(r["id"]) for r in self._eval_inputs(s["id"])}
        items = {i["post_id"]: i["split"] for i in self.repo.eval_items(s["id"], with_snapshot=False)}
        ref = self.repo.eval_reference(s["id"])
        saved, rejected = 0, []
        for d in decisions:
            pid = str(d.get("post_id") or "")
            if pid not in items or pid not in ref:
                rejected.append({"post_id": pid, "problems": ["not in this set, or eval_compare has not been run"]})
                continue
            note = (d.get("note") or "").strip() or None
            if d.get("exclude"):
                if not note:
                    rejected.append({"post_id": pid, "problems": ["excluding an item needs a note saying why"]})
                    continue
                self.repo.eval_upsert_reference(s["id"], pid, self._now(), status="excluded", labels=None, is_positive=None, basis=None,
                                                reviewer_note=note, adjudicated_by=by, adjudicated_at=self._now())
                saved += 1
                continue
            cur = ref[pid]
            take = d.get("take")
            if d.get("labels") is not None:
                labels = dict(d["labels"])
            elif take == "consensus":
                if cur["status"] not in ("agreed", "tools_only") or not cur["labels"]:
                    rejected.append({"post_id": pid, "problems": ["no consensus exists for this item: take a run label or give labels"]})
                    continue
                labels = dict(cur["labels"])
            elif take in runs and pid in runs[take]:
                labels = dict(runs[take][pid]["labels"])
            else:
                rejected.append({"post_id": pid, "problems": [f"take must be 'consensus' or one of {sorted(runs)}, or give labels"]})
                continue
            labels.update(d.get("override") or {})
            problems = classify.validate_labels(schema, labels)
            if problems:
                rejected.append({"post_id": pid, "problems": problems})
                continue
            changed = None
            if cur["labels"] and cur["status"] in ("agreed", "tools_only"):
                changed = sorted(k for k in set(labels) | set(cur["labels"]) if k not in ("confidence", "challenge") and labels.get(k) != cur["labels"].get(k)
                                 and not (k == "tools" and M.tool_set(labels.get(k)) == M.tool_set(cur["labels"].get(k))))
            dis = dict(cur["disagreements"] or {})
            if changed is not None:
                dis["_changed_from_consensus"] = changed
            self.repo.eval_upsert_reference(
                s["id"], pid, self._now(), status="adjudicated", labels=labels, is_positive=int(bool(labels.get(pos_field))) if pos_field else None,
                basis="human", disagreements=dis or None, off_topic=None if d.get("off_topic") is None else int(bool(d["off_topic"])),
                reviewer_note=note, adjudicated_by=by, adjudicated_at=self._now())
            if items[pid] == "test":
                self.repo.eval_log_holdout(s["id"], None, "adjudicate", f"holdout item {pid}", self._now())
            saved += 1
        return {"adjudicated": saved, "rejected": rejected, "status": self._eval_ref_counts(s["id"])}

    def eval_lock(self, set_name: str, exclude_pending: bool = False) -> dict[str, Any]:
        """Freeze the reference. Refuses while disagreements are unresolved, unless exclude_pending=true, which marks
        them 'excluded' explicitly (they are then reported, never silently dropped)."""
        s, err = self._eval_set(set_name)
        if err:
            return err
        if s["locked_at"]:
            return {"error": "already locked", "locked_at": iso(s["locked_at"])}
        ref = self.repo.eval_reference(s["id"])
        items = [i["post_id"] for i in self.repo.eval_items(s["id"], with_snapshot=False)]
        if any(p not in ref for p in items):
            return {"error": "eval_compare has not covered every item yet"}
        open_ = [p for p in items if ref[p]["status"] in ("pending", "incomplete")]
        if open_ and not exclude_pending:
            return {"error": f"{len(open_)} item(s) are still unresolved", "unresolved": open_[:20],
                    "hint": "adjudicate them, or pass exclude_pending=true to exclude them explicitly"}
        for p in open_:
            self.repo.eval_upsert_reference(s["id"], p, self._now(), status="excluded", labels=None, is_positive=None, basis=None,
                                            reviewer_note="unresolved at lock", adjudicated_by="system", adjudicated_at=self._now())
        self.repo.eval_lock_set(s["id"], self._now())
        return {"set": s["name"], "locked": True, "excluded_unresolved": len(open_), "status": self._eval_ref_counts(s["id"]),
                "note": "reference frozen. Candidate runs can now be scored on dev freely and on test with confirm_holdout=true. " + HOLDOUT_NOTE}

    def _eval_ref_counts(self, set_id: int) -> dict[str, Any]:
        ref = self.repo.eval_reference(set_id)
        items = {i["post_id"]: i["split"] for i in self.repo.eval_items(set_id, with_snapshot=False)}
        out: dict[str, Any] = {}
        for sp in ("dev", "test"):
            c: dict[str, int] = {}
            for p, split in items.items():
                if split == sp:
                    st = ref[p]["status"] if p in ref else "not_compared"
                    c[st] = c.get(st, 0) + 1
            out[sp] = c
        return out

    # ================================================================================================ score ==
    def eval_score(self, set_name: str, run: str, split: str = "dev", confirm_holdout: bool = False, details: bool = True,
                   note: str | None = None) -> dict[str, Any]:
        """Score a run against the reference, twice: on human-adjudicated items only (ground truth) and on all items with
        any reference (human + provisional model consensus). Every rate shows numerator/denominator and a 95% interval."""
        s, err = self._eval_set(set_name)
        if err:
            return err
        r = self.repo.eval_get_run(s["id"], run)
        if not r:
            return {"error": f"no run {run!r}"}
        if split not in ("dev", "test", "all"):
            return {"error": "split must be dev | test | all"}
        redacted = split in ("test", "all")
        if redacted:
            if not s["locked_at"]:
                return {"error": "the holdout can only be scored once the set is locked (eval_lock)"}
            if not confirm_holdout:
                return {"error": "holdout scoring needs confirm_holdout=true. " + HOLDOUT_NOTE}
            self.repo.eval_log_holdout(s["id"], run, "score", note, self._now())
        ref_t = self.repo.eval_taxonomy_by_id(s["taxonomy_id"])
        run_t = self.repo.eval_taxonomy_by_id(r["taxonomy_id"])
        aliases = self._eval_aliases(s)
        ref = self.repo.eval_reference(s["id"])
        lab = self.repo.eval_run_labels(r["id"])
        items = [i["post_id"] for i in self.repo.eval_items(s["id"], split, with_snapshot=False)]
        ref_pos_f, run_pos_f = ref_t["schema"].get("positive_field"), run_t["schema"].get("positive_field")

        def pair(p: str) -> dict[str, Any]:
            rr, rl = ref[p], lab[p]
            run_labels = dict(rl["labels"])
            return {"post_id": p, "ref": rr["labels"] or {}, "ref_pos": bool(rr["is_positive"]), "off_topic": bool(rr["off_topic"]),
                    "run": run_labels, "run_pos": bool(rl["is_positive"])}

        usable = [p for p in items if p in ref and ref[p]["labels"] is not None and ref[p]["status"] in ("agreed", "tools_only", "adjudicated")]
        scored = [p for p in usable if p in lab]
        human = [p for p in scored if ref[p]["basis"] == "human"]
        cov = {"items_in_split": len(items), "run_labelled": sum(1 for p in items if p in lab),
               "reference_available": len(usable), "reference_human": sum(1 for p in usable if ref[p]["basis"] == "human"),
               "reference_model_consensus": sum(1 for p in usable if ref[p]["basis"] == "model_consensus"),
               "reference_pending": sum(1 for p in items if p in ref and ref[p]["status"] == "pending"),
               "reference_excluded": sum(1 for p in items if p in ref and ref[p]["status"] == "excluded"),
               "scored_both_blocks": len(scored)}
        blocks = {}
        for name, ids in (("human_adjudicated_reference", human), ("all_available_reference", scored)):
            blocks[name] = M.score(ref_t["schema"], run_t["schema"], [pair(p) for p in ids], aliases, include_items=details and not redacted)
        out = {"set": s["name"], "run": run, "run_kind": r["kind"], "split": split, "reference_taxonomy_id": s["taxonomy_id"],
               "run_taxonomy_id": r["taxonomy_id"], "coverage": cov, **blocks, "caveat": CAVEAT}
        if r["kind"] == "baseline":
            out["baseline_note"] = "baseline = existing production predictions made from short previews; it is the thing to beat, not ground truth"
        if redacted:
            out["holdout"] = "aggregates only: per-item disagreements are withheld. " + HOLDOUT_NOTE
        if ref_pos_f != run_pos_f:
            out["warning"] = f"positive field differs ({ref_pos_f} vs {run_pos_f}); only shared fields are comparable"
        return out

    # ============================================================================================== status ==
    def eval_status(self, set_name: str | None = None) -> dict[str, Any]:
        if set_name is None:
            return {"sets": [{**x, "locked_at": iso(x["locked_at"]) if x["locked_at"] else None, "created_at": iso(x["created_at"])}
                             for x in self.repo.eval_list_sets()]}
        s, err = self._eval_set(set_name)
        if err:
            return err
        ref = self.repo.eval_reference(s["id"])
        runs = self.repo.eval_list_runs(s["id"])
        audit = [p for p, r in ref.items() if r["audit_selected"]]
        audited = [p for p in audit if ref[p]["status"] == "adjudicated"]
        changed = [p for p in audited if (ref[p]["disagreements"] or {}).get("_changed_from_consensus")]
        types: dict[str, dict[str, int]] = {}
        t = self.repo.eval_taxonomy_by_id(s["taxonomy_id"])
        for p, r in ref.items():
            if r["labels"] and r["is_positive"]:
                for f in ("signal_type",):
                    if f in t["schema"]["fields"]:
                        types.setdefault(r["basis"] or "none", {})
                        v = r["labels"].get(f, "-")
                        types[r["basis"] or "none"][v] = types[r["basis"] or "none"].get(v, 0) + 1
        log = self.repo.eval_holdout_log(s["id"])
        spec = s["spec"]
        all_items = self.repo.eval_items(s["id"])
        by_status: dict[str, int] = {}
        usable_by_split = {"dev": 0, "test": 0}
        for it in all_items:
            ctx = it["snapshot"].get("comments_context") or {}
            by_status[ctx.get("retrieval", "no_provenance")] = by_status.get(ctx.get("retrieval", "no_provenance"), 0) + 1
            if (it["snapshot"].get("comments_stored") or 0) > 0:
                usable_by_split[it["split"]] += 1
        fp = _h(json.dumps(sorted((it["post_id"], self._eval_render(it["snapshot"], "full")[1]["rendered_sha256"]) for it in all_items)))
        comments_now = {
            "note": "current frozen snapshots; 'stored_comments_at_build' under selection is the historical build-time record and is never rewritten",
            "posts_with_usable_comments": {"all": sum(usable_by_split.values()), **usable_by_split, "of": len(all_items)},
            "by_retrieval_status": by_status,
            "reporting_5plus_without_usable_comments": sorted(it["post_id"] for it in all_items
                                                              if (it["snapshot"]["num_comments"] or 0) >= 5 and not it["snapshot"].get("comments_stored")),
            "context_fingerprint_full": fp,
            "fingerprint_meaning": "hash of every item's rendered 'full' context: equal fingerprints mean identical frozen context for every reviewer"}
        return {
            "set": s["name"], "id": s["id"], "locked_at": iso(s["locked_at"]) if s["locked_at"] else None, "seed": s["seed"],
            "taxonomy_id": s["taxonomy_id"], "size": spec["size"], "dev": spec["dev_size"], "test": spec["test_size"],
            "selection": {"sources": spec["achieved"]["source"], "date_bands": spec["achieved"]["date"], "engagement": spec["achieved"]["eng"],
                          "body_length": spec["achieved"]["body"], "content_hint": spec["achieved"]["hint"],
                          "stored_comments_at_build": spec["achieved"]["comments"],
                          "existing_production_labels_included": spec["existing_included"],
                          "unmet_targets": spec["unmet_targets"], "split_by_source": spec["split_by_source"]},
            "comments_now": comments_now,
            "runs": runs, "reference_status": self._eval_ref_counts(s["id"]),
            "reference_signal_types": {"by_basis": types, "note": "type coverage of reference positives (needs signal_type in the taxonomy); "
                                                                  "report 'not measurable' for types with too few items"},
            "audit_of_model_consensus": {"selected": len(audit), "adjudicated": len(audited), "human_changed_the_labels": len(changed),
                                         "reading": "how often the model consensus survived a human check; small n"},
            "holdout": {"locked": bool(s["locked_at"]), "times_accessed": len(log), "scored": sum(1 for x in log if x["action"] == "score"),
                        "log": [{**x, "created_at": iso(x["created_at"])} for x in log[-10:]]},
        }
