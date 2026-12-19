# PLAN v3 - make projects method-generic (A1-A3)

Status: **implemented 2026-12-19** (decisions: all four picks as recommended; see BUILD-NOTES). Derived from the architecture audit. Micro-SaaS discovery stays the first
use case; nothing below changes its behaviour. Goal: a second project with a different objective and taxonomy
(for example developer-tools research) works with **no code change**, and its numbers are correct.

Scope: three changes, one migration (005). Everything else from the audit (platform column, namespaced ids, kind
lists, keyword scope, comment-level labels) is deferred until a trigger needs it.

## A1 - project owns its method

**Problem.** `projects` has `goal` and `question` but no link to a taxonomy or a written method. Claude must
remember taxonomy names; `get_unclassified` / `get_classified` default to the literal `"pain_point"`.

**Schema (migration `005_generic_projects.sql`).**
```sql
ALTER TABLE projects ADD COLUMN default_taxonomy TEXT;   -- taxonomies.name, nullable
ALTER TABLE projects ADD COLUMN method_md        TEXT;   -- how to research this project (free markdown), nullable
UPDATE projects SET default_taxonomy = 'pain_point' WHERE default_taxonomy IS NULL;  -- keep existing project working
```
Additive and nullable: old code ignores the columns, so already-running MCP servers keep working.

**Code.**
- `store/repo_ws.py:update_project`: add `default_taxonomy`, `method_md` to the allowed set. `project_row` / `projects_overview` return them.
- `service_ws.py`: `project_create(name, question, goal, default_taxonomy=None, method_md=None)` and
  `project_update(..., default_taxonomy=None, method_md=None)`. Validate the taxonomy exists
  (`repo.get_taxonomy`), else error listing known names. Log to `activity_log`. `project_merge` keeps the destination's values.
- `service_ws.py:project_brief`: add `method: {taxonomy: {name, version, positive_field}, method_md, taxonomy_stats}`
  (`repo.classification_stats` is already taxonomy-scoped). `_next_steps` says "no taxonomy set" when null.
- Resolution helper `HarvestService._resolve_taxonomy(taxonomy, project)`: explicit taxonomy wins; else the project's
  default; else, **only for backward compatibility**, `pain_point` if it exists, with `"note": "defaulted to pain_point; pass project or taxonomy"` in the response.
- MCP: `get_unclassified`, `get_classified`, `save_classifications`, `mark_skipped`, `reset_prefilter_skips`,
  `review_classification` get an optional `project: str | None` and `taxonomy: str | None = None` (was `"pain_point"`).
  `project_create` / `project_update` gain the two fields. INSTRUCTIONS: replace "pain_point" examples with "the
  project's taxonomy (see project_brief.method)".
- Dashboard: project overview gets a small form for taxonomy (select) and method (textarea), same CSRF pattern as the goal form.

## A2 - statistics scoped by taxonomy

**Problem (verified in code, not reproduced).** These queries count any `classifications` row. A second taxonomy on
the same posts would double-count "reviewed" and merge "positives". Also `subreddit_backlog` disagrees with
`unclassified_posts` (it ignores taxonomy and does not exclude `[removed]` bodies).

**Rule.** Every per-project statistic takes a `taxonomy_id` (the project's default taxonomy, current version) and
adds `AND c.taxonomy_id = ?`. Projects with no taxonomy show posts/sources but "-" for reviewed/positives.

| File | Functions to scope |
|---|---|
| `store/repo_ws.py` | `project_sources`, `project_counts` (3 queries), `project_posts` (4), `subreddit_backlog` |
| `store/repo_insights.py` | `daily_counts`, `digest_posts`, `export_posts`, `subreddit_detail`, `subreddit_list`, `subreddit_top_posts`, `weekly_source_signal` |
| `store/repo_ws.py:post_classifications` | leave: the post page should list every taxonomy that labelled it |

- `subreddit_backlog` reuses the same WHERE as `unclassified_posts` (single source of truth) so the dashboard and
  `get_unclassified.unclassified_total` agree.
- Pages not tied to a project (`/subreddits`, `/subreddits/<name>`): optional `?taxonomy=` filter; without it show
  distinct posts reviewed by anything, and hide "positives".
- Services pass the id: `service_ws`, `service_insights` (`project_digest`, `project_report_md`, `rising_terms`
  inputs), `web/app.py` routes. Internal names `pain_score` stay for now (UI wording is a "later" item).
- A taxonomy without a `positive_field` yields `is_positive` NULL: counts show reviewed only, signal rate "-".

## A3 - taxonomy owns its pre-filter and scoring

**Problem.** `get_unclassified` defaults to `prefilter="signals"` and `skip_noise=True` for every taxonomy; both use
pain-point phrase lists (`classify.py`: `STRONG/WEAK_SIGNALS`, `SELF_PROMO_TITLE` includes "i launched", "show hn").
`save_classifications` applies `default_pain_score` only when the taxonomy is *named* `pain_point`.

**Schema addition (optional keys in `schema_json`, validated by `classify.validate_schema_definition`).**
```json
"prefilter": {"mode": "none | signals | signals_or_engaged", "skip_noise": false,
              "phrases": ["any", "of", "these"]  |  "builtin:pain_point"},
"scoring": null | "pain_point_v1"
```
- Missing `prefilter` means `mode=none, skip_noise=false`. Missing `scoring` means no default score (Claude passes `score`).
- `phrases`: list = any hit passes; `"builtin:pain_point"` = today's STRONG/WEAK rule. `skip_noise` uses the existing
  solicitation/self-promo lists only when true.
- The stored `pain_point` taxonomy is upgraded **in place, no version bump** (optional keys cannot invalidate labels,
  same mechanism as `upgrade_pain_point`): `{"mode": "signals", "skip_noise": true, "phrases": "builtin:pain_point"}`,
  `"scoring": "pain_point_v1"`. Behaviour for the current project is identical.

**Code.**
- `classify.py`: validate the keys; `resolve_prefilter(schema)` returns the effective config; `passes_phrases`.
- `service_p35.py:get_unclassified`: `prefilter` and `skip_noise` become `str | None` / `bool | None`; `None` means the
  taxonomy's configured default, an explicit value still overrides. `save_classifications`: choose scoring by
  `schema["scoring"]`, not by name. Response includes `"prefilter_used"` so Claude sees what ran.
- `schema_summary` / rubric block tells Claude the effective pre-filter.

## Tests

- Existing suite passes **unchanged** (guard for pain-point behaviour).
- New `tests/test_generic_projects.py`:
  1. migration 005 applies on a 004 database; existing project gets `pain_point`; re-run is a no-op.
  2. project create/update with unknown taxonomy is refused; `project_brief.method` present.
  3. **Acceptance:** second project (`dev-tools`, taxonomy `tool_signal`: bool `is_relevant`, enum `topic`,
     enum `sentiment`) on a subreddit shared with the first. Label the same posts under both. Assert reviewed /
     positives / backlog / digest / export / subreddit list are independent per project, and the micro-SaaS numbers did not move.
  4. `get_unclassified` for `tool_signal` returns posts with launch titles ("Show HN"), applies no pre-filter, writes no
     auto-skips, assigns no default score; for `pain_point` the pre-filter still runs; explicit args override.
  5. `subreddit_backlog` equals `unclassified_total`.
  6. taxonomy without `positive_field`: dashboard routes return 200 with "-" signal rates.
- Real-database invariants (read-only before/after): brief counts for `micro-app-ideas` unchanged (posts 1424,
  reviewed 110, positives 28, unreviewed 355 at last check; recheck at execution time).

## Rollout

1. `sqlite3 data/harvest.db ".backup data/backup-before-v3.db"` (WAL-safe copy).
2. Implement behind tests; run full suite; run the acceptance test.
3. Start dashboard on the real DB, smoke-test all routes (200) and compare brief counts.
4. Commit. New Claude Code sessions pick up the tools; running ones keep old code (safe: only additive columns).

Effort: roughly one working day. Risk: low-medium; A2 touches about 15 queries, covered by the acceptance test.

## Decisions needed

1. **Fallback to `pain_point`** when neither project nor taxonomy is passed: keep with a note (recommended, avoids
   breaking habits) or error immediately.
2. **Taxonomy version scoping:** count labels from the *current* version only (recommended, matches backlog) or any version.
3. **Custom `phrases` in a taxonomy:** include (recommended, ~10 lines, makes `signals` usable outside pain points) or ship `mode=none` only.
4. **Global subreddit pages:** hide positives unless `?taxonomy=` is given (recommended).

## Not in this plan

Platform column and namespaced ids; per-project keyword scope; widening finding/entity kinds; comment-level labels;
neutral UI wording; retiring `project_items` and `ideas.project`; persisted window completeness; label spot-checks.
