# Build notes (phases 0-3.5) — 2026-12-19

Status: phases 0-3.5 of [PLAN.md](PLAN.md) implemented and tested (58 offline tests). Phase 4 (bulk dump importer)
and phases 5-6 (AppToken, browser, proxies) are NOT built.

## What exists
| Area | Files |
|---|---|
| Config, time parsing | `config.py`, `timeutil.py` |
| Core: wall detector, pacer, breaker, router | `core/detect.py`, `core/limiter.py`, `core/breaker.py`, `core/router.py`, `core/models.py` |
| Sources | `sources/arctic.py`, `sources/pullpush.py`, `sources/base.py` |
| Store | `store/migrations/001_init.sql`, `store/db.py`, `store/repo.py` (all SQL), `store/fts.py` (all FTS5 code) |
| Service | `service.py` (local-first search, comments on demand, subreddit vetting, projects) |
| Front doors | `cli.py`, `mcp_server.py` (12 tools), `dashboard/metadata.yml` (Datasette) |
| Tests | 33 offline tests with recorded real responses (`tests/fixtures/`), 1 opt-in live test |

## Design points that differ from / refine the plan
- **Coverage table** (`coverage`) records which (scope, time-window) ranges are stored; a window is trusted if fetched
  recently or fetched >= 3 days after it ended. Repeat searches make zero requests.
- **PullPush is gated**: it may only answer for windows ending > 30 days ago (it was ~67 days stale in our test);
  otherwise it would look "complete" while being stale.
- **Archive text-query rejection** (`422 Timeout`, typical for very active subreddits like r/python) is detected as
  `query_rejected` (short 3 s pacing penalty, no breaker hit); the service then fetches the window without the query and
  uses the local FTS index.
- **Pacing vs breaker**: rate limits / slow-downs only pace; blocks (403 page, captcha) trip the breaker after 2; 5xx after 3.
  Breaker state is persisted in `source_health`, shared by CLI/MCP/dashboard processes.
- **Read-only SQL** (`query_local`): read-only connection + `query_only` + authorizer (SELECT/READ/FUNCTION only,
  plus the harmless `PRAGMA data_version` FTS5 needs) + 5 s progress-handler timeout + row cap. Tested against DROP,
  DELETE, ATTACH, PRAGMA writable_schema, load_extension, multi-statement, CTE-DELETE.
- **Upsert protection**: once a post is seen as removed, we keep the last real text and set `is_removed=1`.

## Gotchas found while building
- `mcp` 2.x renamed FastMCP to `MCPServer` (`from mcp.server.mcpserver import MCPServer`). Pin or adapt if the SDK changes again.
- Arctic Shift sends `x-ratelimit-reset` but no `-remaining`; BAScraper asserts on `-remaining` and crashes. We never assert on it.
- Archive `num_comments`/`score` are snapshots; the comment tree for a 46-comment post returned 37 comments (completeness 0.8).
- Datasette names a database after its file stem; `harvest dashboard` re-keys the metadata to match.
- BSD sed (macOS) needs `-i ''`; use python for scripted edits.

## Verified live (2026-12-19)
- Search r/SideProject 2026-11-01..08 sorted by comments: 200 posts in 2 requests, partial status + continuation note.
- Repeat search: continued the uncovered window; fully covered windows make 0 requests.
- Comments for post `1xktedk`: 37 stored via `/comments/tree`, 2nd call served from cache.
- Local FTS ('invoice'), read-only SQL, Datasette canned queries, MCP stdio client (12 tools listed, DROP rejected).

## Not verified / known gaps
- Behaviour under a real Arctic Shift outage (covered only by mocked tests).
- Very large comment trees (> 2000 comments, `more` stubs) beyond the unit fixture.
- Registering the MCP server in the user's Claude config is left to the user (command in README).


---

# Phase 3.5 (added same day): classification, sync, ideas

## What exists
| Area | Files |
|---|---|
| Schema | `store/migrations/002_phase35.sql` (taxonomies, classifications, requests, watches, sync_runs, ideas, idea_evidence) |
| SQL | `store/repo_p35.py` (mixed into `Repo`) |
| Logic | `classify.py` (schema validation, default `pain_point` taxonomy + rubric, signal phrases, default score), `service_p35.py` (classification, request queue, watches/sync/lock/worker handler, ideas) |
| Front doors | 18 more MCP tools (30 total), CLI: `watch add/list/remove`, `sync`, `worker`, `ideas`, `classified`; dashboard: 21 new queries incl. 7 writable |
| Ops | `ops/com.reddit-harvest.worker.plist.example` (not installed) |

## Design points
- **Claude is the classifier**: `get_unclassified` returns a small batch + rubric + label schema; `save_classifications`
  validates every item against the taxonomy schema (types, enums, ranges, required-if-positive, unknown fields) and rejects bad
  ones with reasons, so malformed labels never reach the DB. Human-reviewed (confirmed/overridden) labels are never overwritten.
- **Taxonomy versioning**: labels are keyed to a taxonomy *version*; defining a changed rubric/schema creates version N+1 and
  all items become unclassified for it. Identical redefinition is a no-op.
- **Pre-filter (no LLM)**: `prefilter='signals'` (default) keeps only posts with ~35 problem/tool-seeking phrases;
  `signals_or_engaged` adds posts with score>=5 and comments>=5; `none` returns everything. `skip_noise` (default on) drops
  solicitation titles ("what should I build?") and self-promo. Removed/deleted posts are never returned or counted.
  `auto_skip=true` records filtered-out posts as pre-filter skips (`classified_by='prefilter'`, `is_positive`/`score` NULL, never
  counted as negatives; `reset_prefilter_skips` undoes them) so they are not rescanned; `mark_skipped` records Claude's own rejects as
  real negatives. The rubric+schema is sent once per server session. A scan is capped at 3000 rows.
- **Request queue** (`requests`): dashboard and Claude both enqueue; `harvest worker`/`sync` handle `sync` and `fetch_comments`;
  `classify` requests wait for Claude (`get_pending_requests` -> work -> `complete_request`). No API key anywhere.
- **Sync = incremental via coverage**: a watch calls the same local-first `search_posts` over `[backfill_after, now]`, so only
  uncovered/stale windows are fetched and unfinished backfill resumes automatically. Recent ~3 days are refetched each run
  (archive lag) which also refreshes scores and removals. Partial/failed runs retry in 10 min; successful ones follow the schedule.
- **Sync lock**: `fcntl.flock` on `<db>.sync.lock`; concurrent runs return `busy`.
- **Idea score**: `total = demand^0.6 * (0.55*feasibility + 0.45*maintenance)^0.4` (maintenance A100 B85 C45 D15), computed when both
  scores exist. Demand gates the score (a weighted sum let easy-but-unwanted ideas outrank wanted ones in run 1). `harvest ideas-rescore`
  recomputes stored totals after a formula change.
  `idea_get` returns a demand hint (evidence posts, distinct subreddits, total comments/score) to ground Claude's demand score.
- **Dashboard writes** use Datasette writable canned queries (localhost, no auth). They insert into `requests` or update small
  status columns; nothing in the UI calls an LLM.

## Verified live (smoke DB with 800 real SideProject posts)
- `get_unclassified` scanned 49 posts to return 3 signal-matching ones; save/validate/stats correct; ideas board, A/B filter,
  pain-point, domain, inbox, watch and request views return rows; all four POST actions (queue classify, sync now, enable watch,
  idea status) changed the DB; worker handled the `sync` request and left `classify` pending.

## Run-1 follow-up fixes (2026-12-19)
Fixes for the problems the first idea-mining run reported:
- **Pacer**: a call refused by our own pacer sends no request, so it no longer counts toward `requests_made`; the message and
  `retry_after_s` (attempt + provenance) say how long to wait. Tool docs tell Claude to call network tools sequentially.
- **`find_subreddits`**: known subs cost 0 requests; activity is read from fresh local posts (<3d); `max_requests` (default 12) caps
  the rest and unchecked names are listed. Result has `requests_made` and per-sub `activity_from`.
- **Classification**: see pre-filter above; new optional fields `existing_free_solution`, `is_solicitation`, `is_self_promo`
  (added to `pain_point` v1 in place, no version bump, existing labels stay valid; they lower the default score).
- **Evidence**: comment evidence is joined through its post, so `subreddit`, `post_id` and a comment permalink are filled.
- **Partial notes** now say which window is still uncovered.
- Not done: a cluster view in the dashboard, batched subreddit existence checks (the archive has no multi-name endpoint),
  and a per-call `search_posts` that walks back to `after` without a request budget (kept deliberately: budget protects the archive).

## Run-2 follow-up fixes (2026-12-19)
Run 2 (34 requests, 961 posts classified in total) showed the pre-filter had poor recall and `auto_skip` hid real signal:
- Pre-filter rejects are stored as **skipped, not looked at** (NULL `is_positive`/`score`), not as negatives. Stats now report
  `prefilter_skipped` and `labelled_negatives` separately. Old rows were normalised automatically at startup.
- Threads with >= 15 comments are **never auto-skipped** (`held_back_busy_threads`, plus a tip to use `signals_or_engaged`).
- Weak emotive phrases (tedious, frustrating, struggling with, ...) now need two hits to pass `signals`; one tool-seeking phrase suffices.
- More solicitation title patterns ("what annoying task would you pay to never do again?", "what's your biggest ...").
- New tool `reset_prefilter_skips(taxonomy, subreddit?, min_comments?)`. On the real DB 223 busy threads were reset to unclassified.
- `query_local` output is capped (~40k chars, `truncated` + `note`); post evidence now also returns `post_id`.
- Still open: a seeded-thread detector (OP dominating replies), cheaper existence checks for unknown subs (archive has no multi-name
  endpoint), pacer refusal path not yet exercised in a real run.

## Security review follow-ups (2026-12-19)
- **Permalinks are validated** (`normalize.safe_permalink`): only `/r/<sub>/comments/<id>/...` is stored, anything else becomes NULL,
  and every URL is built with `reddit_url()`. Archive data is third-party input; a value like `@evil.example/x` could otherwise
  turn `https://www.reddit.com` + permalink into a link to another host. All 3500 stored posts already matched.
- **Dashboard writes have no login** (Datasette writable queries, localhost design). `harvest dashboard` now refuses any non-loopback
  `--host` unless `--allow-remote` is passed. Datasette's built-in CSRF protection still applies. Not done: requiring
  `--root`/`allow: {id: root}` on every write query (adds a login link each start); add it if you ever expose the dashboard
  beyond this machine or share the computer with other users.

## v2 phases A and B: research workspace and dashboard (2026-12-19)
Plan: [PLAN-v2-research-workspace.md](PLAN-v2-research-workspace.md).
- **Migration 003** (additive): `projects` gains goal/status/summary/updated; new `project_subreddits` (role + why), `tags` +
  `item_tags`, `item_insights`, `findings` + `finding_evidence`, `action_items`, `project_summaries`, `activity_log`;
  `ideas.project_id`. Existing subreddit project_items become candidate sources. Deviation from the plan: per-item takeaways
  live in their own table (`item_insights`) rather than as an `insight_v1` classification.
- **Evidence is checked**: findings and insights may only cite items stored locally, and quotes are matched against the stored text
  (`quote_verified`), so a hallucinated citation or quote is flagged instead of saved silently.
- **15 new MCP tools** (47 total), `project_brief` being the resume call. `project_merge` exists in the service only (used once
  to fold the three run projects into `micro-app-ideas`; not exposed to Claude).
- **Backfill** (one-off, run against the real database after a backup): the three run projects became `micro-app-ideas` with 17
  sources (1 core, 3 candidate, 13 rejected, each with a reason), 6 findings with evidence, 7 actions and summary v1. Roles are
  my reading of the run notes; change them on the Sources tab if you disagree.
- **Dashboard** is now Starlette + Jinja2 (no JavaScript framework, no CDN, no downloads) with Datasette mounted at `/raw`.
  Security: Host check, CSRF cookie + form token + Origin check, strict CSP, escaped Reddit text, sanitised markdown, safe
  redirect targets. Tests cover every route, the CSRF/Host/Origin refusals and the write actions.
- Bugs found by tests while building: invalid due dates raised instead of returning an error; ideas created with a project
  name had no `project_id` (so merges missed them); the markdown link renderer had the wrong signature, which would have crashed
  any page whose summary contained a normal link.

## v2 phases C and D: boards, search, trends, market map, export (2026-12-19)
- **UX pass after feedback** (info not displayed well, small inputs, unreadable content): new stylesheet with one control size
  and a real layout grid; sources are cards (role, reason and stats readable, reason is a textarea), long lists are rows not
  8-column tables, tabs, filters bars, comfortable reading widths. Verified in the browser at desktop width.
- **Migration 004**: `entities` and `entity_mentions` (tool, competitor, price, persona, term). Mentions must cite stored items;
  quotes are verified like finding evidence.
- **6 new MCP tools** (53 total): `project_digest`, `rising_terms`, `project_report`, `entity_add_mentions`, `entity_list`,
  `finding_promote_to_idea`. The service also gained tag rename/merge/delete and a "worth acting on" toggle.
- **Rising terms are deliberately conservative**: only sources with at least 20 stored posts in both the recent and the baseline
  window are compared (others are listed as excluded), otherwise a source whose history starts yesterday makes every common
  word look like it is surging. Single words need more occurrences than phrases. On small data the result is still noisy, so
  the UI calls them leads, not conclusions. Windows end at the newest stored post because the archive lags.
- **Charts are server-rendered SVG** (no JavaScript, no CDN), which keeps the strict CSP.
- **Exports**: markdown report and digest, CSV of posts. CSV cells starting with `=`, `+`, `-`, `@` are prefixed with `'` so a
  spreadsheet cannot run them as formulas. Reports contain no usernames.
- **Security follow-up**: the `/raw` Datasette mount used to skip all security headers; it now gets `X-Frame-Options: DENY` and
  `frame-ancestors 'none'` (only the strict CSP stays off, because Datasette uses inline scripts). Test added.
- Seeded-thread signal: the post page warns when the original poster wrote 30% or more of at least 8 stored comments.
- Still not built: seeded-thread detection inside `get_unclassified`, recall audit of auto-skipped posts, label spot-check
  queue, clustering of similar pain points, comment-level insights, scheduled playbooks, non-Reddit sources.

## v3: projects own their method (A1-A3, 2026-12-19)
Implements `docs/PLAN-v3-generic-projects.md` (decisions: compat fallback with note; current taxonomy version only; custom phrases
allowed; global pages hide positives unless a taxonomy is chosen).
- **Migration 005**: `projects.default_taxonomy` and `projects.method_md` (nullable, additive). Existing projects were backfilled
  with `pain_point`; a bare `project_create` also defaults to it and says so in the reply.
- **Taxonomy resolution** (`Phase35Service._resolve_tax`): explicit `taxonomy` > `project`'s default > `pain_point` with a
  `taxonomy_note`. The classification MCP tools take `project=`; `mark_skipped`, `save_classifications` and
  `review_classification` now put `taxonomy`/`project` after their required arguments (call them by name).
- **Stats scoped by taxonomy** (current version id): project counts/sources/posts, backlog, trends, digest, CSV, subreddit
  explorer. `subreddit_backlog` uses the same rule as `unclassified_posts`, so the dashboard and `unclassified_total` agree
  (before, it also counted `[removed]` bodies). Global pages show distinct reviewed posts and hide positives unless `?taxonomy=`.
  A taxonomy with no `positive_field` shows reviewed counts and "-" signal.
- **Taxonomy owns pre-filter and scoring** via optional schema keys `prefilter {mode, skip_noise, phrases}` and `scoring`.
  No config = no pre-filter, no noise skipping, no default score. `pain_point` was upgraded in place (no version bump) to
  `signals` + `skip_noise` + `builtin:pain_point` + `pain_point_v1`, so its behaviour is unchanged. `get_unclassified` reports
  `prefilter_used`; explicit `prefilter`/`skip_noise` still override.
- **Dashboard**: the project header edit form sets taxonomy and method; subreddit pages have a "count labels from" selector.
- **Verified on the real database** (copy first, then live): micro-app-ideas brief counts identical before/after
  (1424 posts, 110 reviewed, 28 positives, 355 unreviewed). Acceptance test: a second project (`dev-tools`, taxonomy
  `tool_signal`) sharing a subreddit has independent stats and keeps "Show HN" posts. 16 new tests in `tests/test_generic_projects.py`.
- Not done (deferred by the plan): platform column and namespaced ids, widening finding/entity kinds, neutral UI wording
  ("pain points" labels and `pain_score` names remain), retiring `project_items`.

### v3 follow-up from the second-project acceptance test
- `get_unclassified(project=...)` without `subreddit` is now limited to the project's non-rejected sources (response has `scope`;
  `unclassified_total` follows it; a project with no sources returns an error). Before, it scanned every stored post.
- The digest's per-post `takeaway` now comes only from the project's own insights (plus global ones), not another project's.
- Still open (low): `project_brief.method.stats` is taxonomy-wide, not project-wide; the tag namespace is global when
  `tag_items` is called without a project.

### Research Quality v1, Phase 1: evaluation harness (C1)
Migration `006_eval_harness.sql` adds six `eval_*` tables (sets, items, runs, labels, reference, holdout log). Code:
`store/repo_eval.py`, `eval_select.py` (deterministic stratified selection), `eval_metrics.py`, `service_eval.py`; 11 MCP tools
`eval_*` and `harvest eval build|status|score`. Isolation is tested with a SQLite authorizer that fails any write outside
`eval_*` during the whole workflow. Nothing in sampling, context, taxonomies, project defaults or statistics changed.
See [EVAL-RUNBOOK.md](EVAL-RUNBOOK.md) and PLAN-research-quality-v1.md (C1).

### Autonomous research runs (plan v4, Phase 1)

- `engine/runner.py`: fixed order of stages, up to four model calls at once. Only the main thread writes to the database. A result, its derived rows and the item's `done` mark are committed together.
- `engine/llm.py`: provider interface and the headless Claude Code adapter. `engine/stages.py`: what each stage sends and how its answer is checked. `engine/outcome.py`: evidence counting, outcome rules and ranking, no model involved. `engine/report.py`: Markdown from stored rows.
- `store/migrations/007_engine.sql`: the run's own tables. A run writes to earlier tables only through normal collection (posts, comments and their fetch logs).
- Posts in an evaluation set are excluded from runs, so that prompts cannot be tuned on them by accident.
- `SharedPacer`: all processes now share one request queue per archive, stored in the database.
- Prompts carry a version (`engine/prompts.py`), stored with every call. Change the version with any wording.
- Claude Code checks its own cost limit only between turns, so one call can cost that limit plus one full turn. The runner reserves this worst case.

## Known gaps
- Classification of comments is supported by the schema (`item_kind='comment'`) but there is no comment batch tool yet.
- Dashboard has no drag-and-drop (idea stage is a dropdown) and no clustering view; charts are static SVG without zoom.
- Classification quality (Claude's labels) has not been evaluated; keep human review (`review_label`) on top picks.
