# reddit-harvest

Local-first Reddit research store for use with Claude. Fetches **public archive data** (Arctic Shift, PullPush —
no Reddit API key, no login, no contact with reddit.com), stores it in SQLite, and exposes it through:

- an **MCP server** (for Claude) — `harvest mcp`
- a **dashboard** (Datasette, read-only) — `harvest dashboard`
- a **CLI** — `harvest --help`

Plan and rationale: [docs/PLAN.md](docs/PLAN.md). First use case (mining product ideas / user pain points):
[docs/USE-CASE-idea-mining.md](docs/USE-CASE-idea-mining.md). Evidence from live tests: [docs/research-findings.md](docs/research-findings.md).
Implementation notes and gotchas: [docs/BUILD-NOTES.md](docs/BUILD-NOTES.md).

## Setup

```bash
cd reddit-harvest
uv sync
uv run harvest init          # creates data/harvest.db
uv run pytest                # 58 offline tests
```

## Use with Claude Code (MCP)

```bash
claude mcp add reddit-harvest -- /ABSOLUTE/PATH/TO/reddit-harvest/.venv/bin/harvest mcp
```

32 tools. Research: `find_subreddits`, `search_posts`, `get_post`, `fetch_comments`, `search_local`, `query_local`
(read-only SQL), `project_*`, `source_status`. Classification (Claude is the classifier): `get_pending_requests`,
`get_unclassified`, `mark_skipped`, `reset_prefilter_skips`, `save_classifications`, `get_classified`, `review_classification`, `define_taxonomy`, `list_taxonomies`,
`complete_request`. Ideas: `idea_upsert`, `idea_link_evidence`, `idea_list`, `idea_get`. Sync: `watch_add/update/remove/list`,
`sync_run`, `sync_status`. Set `HARVEST_DB=/path/to/harvest.db` to use another database.

## Dashboard

```bash
uv run harvest dashboard      # http://127.0.0.1:8001
```

Read views: recent posts, full-text search, posts with stored comments, projects/notes, **Ideas board** (ranked, plus
zero-maintenance A/B only), idea evidence, **classified pain points** (all / A-B only / by domain), inbox of unclassified
posts, watches, sync runs, request queue, fetch log (errors first), stored windows.
Write actions (Datasette writable queries, localhost only): queue a classification request for Claude, queue sync /
fetch-comments, enable/disable/add a watch, review a label (confirm / reject), set idea status.

## Sync (no LLM needed)

```bash
uv run harvest watch add sideproject --sub SideProject --backfill-days 30 --every-hours 24
uv run harvest sync                  # run all enabled watches now (also handles queued sync/comment requests)
uv run harvest worker                # loop: run due watches + queued requests every 60 s
```
`ops/com.reddit-harvest.worker.plist.example` shows how to run the worker under launchd (not installed automatically).
Queued `classify` requests need Claude: it picks them up with `get_pending_requests`.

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
