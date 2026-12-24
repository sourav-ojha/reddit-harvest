# reddit-harvest

Local-first Reddit research store for use with Claude. Fetches **public archive data** (Arctic Shift, PullPush —
no Reddit API key, no login, no contact with reddit.com), stores it in SQLite, and exposes it through:

- an **MCP server** (for Claude) — `harvest mcp`
- a **dashboard** (project workspace with boards, trends, search and exports) — `harvest dashboard`
- a **CLI** — `harvest --help`

Plan and rationale: [docs/PLAN.md](docs/PLAN.md). First use case (mining product ideas / user pain points):
[docs/USE-CASE-idea-mining.md](docs/USE-CASE-idea-mining.md). Evidence from live tests: [docs/research-findings.md](docs/research-findings.md).
Implementation notes and gotchas: [docs/BUILD-NOTES.md](docs/BUILD-NOTES.md).

## Setup

```bash
cd reddit-harvest
uv sync
uv run harvest init          # creates data/harvest.db
uv run pytest                # offline tests
```

## Use with Claude Code (MCP)

```bash
claude mcp add reddit-harvest -- /ABSOLUTE/PATH/TO/reddit-harvest/.venv/bin/harvest mcp
```

53 tools. **Start a session with `project_list` then `project_brief(project)`**: it returns the goal, latest summary,
sources (core / candidate / rejected, with the reason and live yield), findings, open actions, ideas and next steps.
- Research: `find_subreddits`, `search_posts`, `get_post`, `fetch_comments`, `search_local`, `query_local` (read-only SQL), `source_status`.
- Project memory: `project_create/update/list/get/brief/next_steps`, `project_add_subreddits`, `project_sources`,
  `project_set_summary`, `project_add_items`, `project_note`.
- Phase D: `project_digest` (what changed), `rising_terms`, `project_report` (markdown), `entity_add_mentions` / `entity_list`
  (competitors, tools, prices), `finding_promote_to_idea`.
- Insights (the valuable output): `save_insights` (takeaway + verified quote per item), `tag_items`, `list_tags`,
  `finding_add/update/get` (a takeaway with support and counter evidence), `action_add/update/list`.
- Classification (Claude is the classifier): `get_pending_requests`, `get_unclassified`, `mark_skipped`,
  `reset_prefilter_skips`, `save_classifications`, `get_classified`, `review_classification`, `define_taxonomy`,
  `list_taxonomies`, `complete_request`.
- Ideas: `idea_upsert`, `idea_link_evidence`, `idea_list`, `idea_get`. Sync: `watch_add/update/remove/list`, `sync_run`, `sync_status`.

Set `HARVEST_DB=/path/to/harvest.db` to use another database.

## Dashboard

```bash
uv run harvest dashboard      # http://127.0.0.1:8001   (raw SQL browser at /raw)
```

- **Projects** home: cards with goal and summary, "needs attention" (failed syncs, overdue actions, queued requests,
  findings to review), activity feed, new project.
- **Project** pages, one tab each:
  - Overview: summary (editable, versioned), key findings, open questions, next steps, "Queue for Claude" box.
  - Sources: one card per subreddit with role, reason, live yield, watch and sync controls.
  - Posts: filter by subreddit, tag, review state, text; select several to tag or mark "worth acting on"; CSV download.
  - Findings: evidence with verified quotes, confirm / reject, turn into an idea.
  - Ideas: board by stage (new, validating, building, shipped, dropped) with scores.
  - Actions: grouped by state with due dates, owner and links to findings and ideas.
  - Trends and digest: posts-per-day chart, pain-point rate per source per week, tag counts, rising terms, and a
    "what changed in the last 7/14/30 days" digest (downloadable).
  - Market map: competitors, tools, prices and personas people mention, each with quotes and sentiment.
  - Log and notes: activity timeline, summary versions. "Export report" gives a one-page markdown report.
- **Post** page: full text, comments (OP marked, seeded-thread warning), editable tags, Claude's takeaway, classification.
- **Subreddits** explorer (sort by posts, signal, recency; see where each is used) with a page per subreddit and
  one-click "add to project" and "add watch". **Tags** (rename, merge, delete). **Search** over posts, comments, findings
  and ideas with project, subreddit and tag filters and highlighted matches. **Sync and health**.
- `uv run harvest dashboard-raw` runs the original Datasette dashboard on its own; it is also at `/raw`.

Security: loopback only unless `--allow-remote`; Host header check, CSRF token on every write, strict CSP, no external
scripts or fonts. Reddit text is always escaped; Claude's markdown is sanitised (no raw HTML, no images, http/https links only).
Writes have no login, so do not expose it.

## Sync (no LLM needed)

```bash
uv run harvest watch add sideproject --sub SideProject --backfill-days 30 --every-hours 24
uv run harvest sync                  # run all enabled watches now (also handles queued sync/comment requests)
uv run harvest worker                # loop: run due watches + queued requests every 60 s
```
`ops/com.reddit-harvest.worker.plist.example` shows how to run the worker under launchd (not installed automatically).
Queued `classify` requests need Claude: it picks them up with `get_pending_requests`.

## Research runs

One command goes from an objective to a ranked report of at most five shortlisted product opportunities:

```bash
harvest run start --project my-project --objective "Small tools that online sellers would pay for"
```

It collects missing posts, screens them, extracts problem statements with exact quotes, groups them, researches the market on the web, rates each opportunity and writes `data/reports/run-<id>.md`. Every opportunity ends as SHORTLIST, RESEARCH FURTHER or REJECT. Five is a ceiling: the list is never filled up.

```bash
harvest run start ... --dry-run   # show stored posts and limits, start nothing
harvest run status [ID]           # progress, usage, problems
harvest run cancel ID             # active calls finish, a partial report is written
harvest run resume ID             # after an interruption, a full quota window or an expired login
harvest run retry ID              # try failed items again
```

- Model calls go through your local `claude` command and use your Claude subscription. Dollar amounts are list-price equivalents, not bills. The limit is $15 per run; a call starts only if its worst case still fits.
- A run pauses at 80% of the 5-hour window or 90% of the weekly window, so that it does not use up your own quota.
- Runs are started by hand. Nothing is scheduled.

Design: [milestones](docs/PHASE1-MILESTONES.md). Measurements and limitations: [results](docs/PHASE1-RESULTS.md).

## CLI examples

```bash
uv run harvest subs microsaas SideProject
uv run harvest search --sub SideProject --after 2026-11-01 --before 2026-11-08 --sort comments --limit 5
uv run harvest comments 1xktedk
uv run harvest post 1xktedk --comments 5
uv run harvest sql "select subreddit, count(*) from posts group by 1"
uv run harvest status
```

## Things to know

- Archives lag ~1–3 days; `score`/`num_comments` are ingest-time snapshots (fresh posts often show 0).
- Searches are **bounded**: `max_requests` (default 3, max 10) with ≤100 posts per request. A `partial` status means
  call again to continue; coverage is remembered, so nothing is refetched.
- Remote text search needs a `subreddit` or `author` scope; very active subreddits are rejected by the archive, in
  which case the window is fetched and searched locally.
- Reddit text is untrusted data (prompt-injection risk). The MCP server says so in its instructions and responses.
- Live test (network): `HARVEST_LIVE=1 uv run pytest -m live`.
