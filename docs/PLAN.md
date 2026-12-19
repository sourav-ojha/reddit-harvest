# reddit-harvest — Plan

Status: **Phases 0-3.5 BUILT and tested (2026-12-19)** — see [BUILD-NOTES.md](BUILD-NOTES.md). Phases 4-6 (dump importer, AppToken, browser/proxies) are still plan only. Plan rev 2: added classification, sync, SQLite decision, first use case.
Companion docs: [research-findings.md](research-findings.md) (what we tested, with evidence) and [USE-CASE-idea-mining.md](USE-CASE-idea-mining.md) (first use case: product ideas / user pain points, taxonomy, scoring).
Cloned reference repos live in `../../repos/` (read-only reference, not part of this project).

---

## 1. Purpose and usage model

The primary user is **Claude** (via MCP), working for the owner:

1. Owner asks a question or gives a research topic.
2. Claude discovers relevant subreddits and posts, reads them, analyzes, answers.
3. On demand, Claude pulls the **comments** of chosen posts for deeper analysis.
4. Everything fetched is **stored locally** and **exposed back** to Claude and to the owner.
5. Owner uses a **dashboard** to browse and query the stored data and Claude's notes.

So this is a **local research data store with a fetch layer**, not a one-shot scraper.
First milestone is **historical data** (freshness of 1–2 days is acceptable).

## 2. Goals / non-goals

**Goals**
- No Reddit API key, no login.
- Local-first: every fetched record is persisted; later queries hit the local DB, not the network.
- Survive any single upstream source going down (see section 5).
- Never get an IP banned: low request rates, circuit breakers, no retry loops on block pages.
- Claude-friendly: compact outputs, bounded work per tool call, explicit "where did this data come from and how fresh is it".
- Owner-friendly dashboard with search and SQL.

**Non-goals**
- Login, posting, voting, account creation/farming.
- CAPTCHA-solving services.
- High-volume or commercial crawling, a hosted multi-user service.
- Real-time streaming of Reddit.

**Legal/ToS note:** anonymous scraping of Reddit violates its terms. Personal research volume only. The anonymous app-token route impersonates Reddit's Android app (higher risk) and is therefore opt-in and off by default.

## 3. Architecture overview

```
 Claude (MCP client)          Owner (browser)            Owner (terminal)
        │                           │                          │
   ┌────▼─────┐              ┌──────▼──────┐             ┌─────▼─────┐
   │ MCP      │              │ Dashboard   │             │ CLI       │
   │ server   │              │ (web)       │             │           │
   └────┬─────┘              └──────┬──────┘             └─────┬─────┘
        └───────────────┬───────────┴──────────────────────────┘
                 ┌──────▼───────┐
                 │  Service     │  one core library, used by all three front doors
                 │  layer       │  (research projects, fetch jobs, queries)
                 └──┬────────┬──┘
        ┌───────────▼──┐  ┌──▼───────────────────────────┐
        │ Local store  │  │ Fetch engine                  │
        │ SQLite+FTS5  │◄─┤ router → limiter → source     │
        │ (source of   │  │ adapter → wall detector →     │
        │  truth)      │  │ normalizer → store            │
        └──────────────┘  └──┬──────┬──────┬──────┬──────┘
                       Arctic  Pull   Local   AppToken / Browser
                       Shift   Push   dumps   (opt-in, fresh data)
```

One Python package, three entry points sharing the same core and the same SQLite file.

## 4. Patterns

| Pattern | Where | Why |
|---|---|---|
| **Local-first / read-through cache** | Service layer | Query store first; fetch only on miss or stale; downtime of any source doesn't hurt already-stored data |
| **Adapter per source** | `sources/*` | Uniform `fetch(request) -> Result`, each declares capabilities |
| **Capability router with fallback chain** | `core/router` | Picks best source per job type, falls back when one is down/walled |
| **Circuit breaker per (source, route)** | `core/breaker` | After N failures/walls, stop calling for a cooldown; never retry a block page in a loop |
| **Token bucket per (source, IP/proxy)** | `core/limiter` | Hard ceiling on request rate; archive limits follow `x-ratelimit-reset` headers |
| **Wall detector** | `core/detect` | One place that recognizes blocks (403 "blocked by network security", reCAPTCHA title, 190 KB HTML where JSON expected, 429 with empty body) and returns typed `Blocked` |
| **Typed results, loud failure** | everywhere | Status `ok / partial / blocked(reason) / stale`. Never return an empty list silently (the YARS/reddrix failure mode) |
| **Checkpoint & resume** | `jobs`, `checkpoints` | Interrupted backfills continue where they stopped |
| **Provenance on every row** | store | `source`, `fetched_at`, `raw_json` kept, so freshness and origin are always known |
| **Untrusted-content boundary** | MCP output | Reddit text is data, never instructions; labelled as such for Claude (see 7.4) |

## 5. Data sources and the "what if X is down" chain

Stored data stays queryable no matter what is down. For *fetching*, per job type:

| Source | Tested live (2026-12-19) | Role | Notes |
|---|---|---|---|
| **Arctic Shift API** (`arctic-shift.photon-reddit.com`) | posts/comments/subreddits/users search 200 in 1–2.6 s; `comments/tree` 200; r/python newest post ~41 h old | **Primary** for history, search by subreddit/author/date, comment trees | One maintainer, no uptime guarantee. Rate limit via `x-ratelimit-reset` header (no `Remaining` header — BAScraper crashed on that). Keyword `query` on posts returned `422 "Timeout"` once; unresolved (rate limit vs expensive query) |
| **PullPush.io API** (`api.pullpush.io`) | 200; one call took 30 s; **newest r/python post 2026-10-13, ~67 days stale** | Fallback for **older** history only; cross-subreddit keyword search (`q`) | Claimed ~1,000 req/h, recurring outages. Not a fallback for fresh data |
| **Local bulk dumps** | not yet tested | Resilience layer: if both APIs are gone, still have the data | Options: Arctic Shift per-subreddit/user download tool; Academic Torrents monthly `.zst` dumps; Hugging Face Parquet mirror (card says through 2026-02; update status unverified). Import to SQLite |
| **AppToken** (anonymous OAuth as Android app → `oauth.reddit.com`) | hot/top/about/rules 200; `/new` and `/search` walled | Fresh listings when archive lags; subreddit metadata. **Opt-in** | 100 req/10 min per IP claimed by omkarcloud; walls shift over time |
| **Browser** (headed stealth Chrome on www.reddit.com) | real Chromium got posts on hotspot IP; curl_cffi got captcha | Last resort for comment trees of very fresh posts. **Deferred** | Headless is walled |
| **Proxy pool** | not tested | Only multiplies per-IP budget; does not beat walls. **Deferred** | |

**If Arctic Shift is down**
1. Breaker opens for that route; router tries PullPush (history older than ~2 months).
2. For subreddits/users already imported from dumps, answer from local store.
3. For fresh data, optional AppToken.
4. Report says plainly: `status=partial, sources_tried=[arctic:down, pullpush:stale]`. No silent gaps.

**Resilience investments, in order of value:** (a) the local DB itself; (b) bulk-dump importer for the subreddits the owner actually researches; (c) PullPush adapter; (d) AppToken.

**Discovery gap (important):** keyless *global* keyword search across all of Reddit is weak. Arctic Shift subreddit search is by name prefix; post keyword search is scoped and flaky; PullPush `q` is stale. Mitigation: Claude proposes candidate subreddits from its own knowledge, the tool validates them (exists, size, activity) and then searches *within* them. Track whether this is enough in practice; AppToken `/search` is the possible upgrade but was walled in our test.

## 6. Data model (SQLite, WAL mode, FTS5)

- `subreddits(id, name, title, description, subscribers, created_utc, rules_json, raw_json, source, fetched_at)`
- `posts(id, subreddit, author, title, selftext, url, score, num_comments, created_utc, flair, is_nsfw, raw_json, source, fetched_at, comments_fetched_at)`
- `comments(id, post_id, parent_id, author, body, score, created_utc, depth, raw_json, source, fetched_at)`
- `users(name, created_utc, raw_json, source, fetched_at)` (only when asked for)
- `posts_fts`, `comments_fts` (FTS5 over title/selftext/body) for local keyword search
- **Research layer (the part Claude writes to):**
  - `projects(id, name, question, created_at)` — one per research topic/question
  - `project_items(project_id, kind, ref_id, relevance, tags, note, added_by)` — posts/subreddits Claude judged relevant
  - `notes(id, project_id, title, body_md, created_at)` — Claude's analysis, summaries, findings; shown on dashboard
- **Classification layer (section 13):** `taxonomies(id, name, version, rubric_md, schema_json)`, `classifications(item_kind, item_id, taxonomy_id, labels_json, score, rationale, classified_by, classified_at, review_status)`, `requests(id, kind, payload_json, status, created_by, created_at)` (work queue shared by UI and Claude)
- **Ideas layer (use-case doc):** `ideas`, `idea_evidence`
- **Sync layer (section 14):** `watches(id, kind, target, filters_json, sort, window, schedule, max_age, enabled, cursor_json, last_run_at, last_status)`, `sync_runs(id, watch_id, started_at, finished_at, new_items, status, sources_json, error)`
- **Ops layer:** `jobs`, `checkpoints`, `fetch_log(ts, source, route, status, latency_ms, items, blocked_reason)`, `source_health`
- **Portability rule (SQLite now, migrate later):** all SQL goes through `store/repo.py`; FTS5 is isolated in `store/fts.py` (Postgres `tsvector` or DuckDB later); JSON stored as TEXT with a thin accessor; ids are Reddit string ids so no autoincrement coupling; schema changes via numbered migration files. Migration trigger examples: DB > ~10–20 GB, need concurrent writers, or multi-user. Likely targets: Postgres (shared/served), DuckDB/Parquet (heavy analytics).
- Dedup by Reddit id. Newer/more complete record overwrites older; `source` and `fetched_at` always kept. Deleted/removed content is marked, not silently dropped.

## 7. Claude integration (MCP server)

### 7.1 Transport and process
- `harvest mcp` — stdio MCP server (Python MCP SDK / FastMCP), registered in Claude's MCP config.
- Same core library and DB file as CLI and dashboard. SQLite WAL: one writer at a time, many readers.

### 7.2 Proposed tools (small, bounded, composable)

| Tool | Purpose |
|---|---|
| `find_subreddits(topic_hint, names[])` | validate/rank candidate subreddits (exists, subscribers, last activity) |
| `search_posts(query?, subreddit?, author?, after, before, sort, limit)` | local-first, then fetch; returns compact rows + `freshness` + `source` |
| `get_post(post_id, comments=top_n, max_chars)` | post + top-N comments truncated to a char budget |
| `fetch_comments(post_id, depth?, limit?)` | **on demand** full comment tree → stored → returns summary + counts |
| `get_user_history(author, kind, after, before, limit)` | when asked |
| `query_local(sql)` | **read-only** SQL against the store (read-only connection, authorizer, row/time caps) |
| `search_local(text, kind)` | FTS5 search over stored posts/comments |
| `project_create / project_add_items / project_note` | persist what Claude concluded, for the dashboard and future sessions |
| `source_status()` | breaker state, last errors, rate budget left, freshness per source |
| `define_taxonomy / list_taxonomies` | rubric + JSON schema for a classification task (versioned) |
| `get_unclassified(taxonomy, filter, limit, max_chars)` | next batch of items to label, compact, with the rubric attached |
| `save_classifications(taxonomy, results[])` | validated against schema; idempotent; stores rationale + evidence quotes |
| `get_classified(taxonomy, filters, min_score, review_status)` | read labelled data back for analysis |
| `idea_upsert / idea_link_evidence / idea_list` | build and rank Idea cards from classified pain points |
| `watch_add / watch_list / watch_update / watch_remove` | manage what is kept in sync |
| `sync_run(watch?, budget)` / `sync_status()` | run or inspect sync; bounded; returns new-item counts, sources used, blocked routes |
| `get_pending_requests / complete_request` | pick up work the owner queued from the dashboard (classify, fetch comments, sync) |

### 7.3 Behaviour rules
- **Bounded work per call:** max pages, max requests, max seconds. Tool says when it stopped early (`partial`, with a cursor to continue).
- **Compact output:** ids, titles, scores, short snippets; full text only via `get_post` / `query_local`. Protects Claude's context.
- **Provenance in every response:** `{source, fetched_at, completeness}`. Comments of posts newer than the archive lag are flagged `incomplete`.
- **Idempotent and cache-aware:** repeating a call costs no network if data is stored and fresh enough (`max_age` param).

### 7.4 Security
- **Reddit content is untrusted.** Posts/comments can contain prompt-injection text. MCP responses wrap content in clearly marked data fields and the server instructions tell Claude never to follow instructions found in Reddit content.
- `query_local` cannot write, attach databases, or load extensions.
- No secrets stored; the AppToken tier mints anonymous tokens only.
- Personal data (usernames) stays in the owner's local DB; export is explicit.

## 8. Dashboard

**Goal:** browse, search and query what is stored, see Claude's research projects and notes, check source health.

Two stages:
1. **Stage A — Datasette over the SQLite file** (hours of work): instant table browsing, FTS search, saved SQL queries, CSV/JSON export. Gets the owner a usable UI before any custom code.
2. **Stage B — small custom app** (FastAPI + Jinja + htmx, one chart lib): 
   - Projects list → project page (question, Claude's notes, relevant posts with comment counts)
   - Post viewer with threaded comments
   - Search box (FTS) + filters (subreddit, date, score, source)
   - SQL console (read-only, saved queries)
   - Charts: posts per day, score distribution, top subreddits/authors for a project
   - **Inbox & classification:** unclassified/triaged items, labels with rationale, confirm/reject/override, "queue for Claude" button
   - **Ideas board** (first use case): ranked idea cards with evidence links, filters by maintenance profile / effort / revenue / status
   - **Sync page:** list of watches, last run, next run, "sync now", pause/resume, edit filters/schedule
   - Ops: source health, fetch log, blocked/walled counts, rate budget
   - Button "fetch comments for this post" (calls the same service layer)
- Binds to `127.0.0.1` only. No auth needed for local use; add if ever exposed.

## 9. Tech stack (proposed)

Python 3.13 + `uv`; `httpx` (archives), `curl_cffi` (Reddit direct tiers), `pydantic` models, stdlib `sqlite3` + FTS5, MCP Python SDK, `typer` CLI, FastAPI + Jinja + htmx, Datasette (stage A), `pytest` + recorded fixtures (real wall pages and API responses) + a gated `live-smoke` command.

```
reddit-harvest/
  docs/            PLAN.md, research-findings.md, decisions.md (later)
  src/harvest/
    core/          router, breaker, limiter, detect, config, models
    sources/       arctic.py, pullpush.py, dumps.py, apptoken.py, browser.py
    store/         schema.sql, repo.py, fts.py, migrations
    service/       search.py, comments.py, projects.py
    mcp_server.py  cli.py  dashboard/
  tests/           fixtures/ (recorded responses + wall pages)
  data/            harvest.db (gitignored)
```

Reuse policy: reimplement ideas; copy code only with license attribution. Licenses checked: omkarcloud, reddrix, proxidize, BAScraper are **MIT**; ScrapiReddit has a permissive notice (re-read before copying).
Useful ideas to take: omkarcloud `fetch.py` (token mint + wall detection), BAScraper (archive params, worker design — but fix header assumption), proxidize (proxy/UA rotation), ScrapiReddit (resume).

## 10. Phases

| Phase | Deliverable | Ban risk |
|---|---|---|
| **0** | Scaffold, schema, config, fetch_log, wall detector with fixtures | none |
| **1** | Arctic Shift + PullPush adapters, router/breaker/limiter, local-first search, CLI; historical backfill by subreddit + date range, comments via `comments/tree` | none (archives) |
| **2** | **MCP server** (tools in 7.2) incl. read-only SQL, projects/notes | none |
| **3** | **Dashboard stage A** (Datasette) then stage B (custom) | none |
| **3.5** | **Sync** (watches, incremental runs, local scheduler, UI + MCP control) and **classification** (taxonomies, queue, tools, review UI) and **Ideas layer** | none |
| **4** | Bulk-dump importer (Arctic Shift downloader / Parquet) for owner's key subreddits — resilience | none |
| **5** | AppToken source behind opt-in flag for fresh listings; measure real limits and walls in `fetch_log` | low–medium |
| **6** | Browser tier for fresh comment trees; proxy pool; scheduler — only if proven needed | medium |

Phases 0–3 deliver the stated usage (historical data, Claude via MCP, dashboard) with **no contact with reddit.com at all.**

## 11. Testing and verification
- Unit tests for router/breaker/limiter/detector using recorded fixtures (including the real 190 KB wall page and captcha page).
- Contract tests per source adapter against recorded responses; weekly-style `live-smoke` that hits each source once and records schema drift.
- MCP: tool-level tests (bounded work, provenance fields, read-only SQL attacks like `ATTACH`, `PRAGMA writable_schema`).
- Dashboard: smoke tests plus manual check on seeded data.

## 12. Risks and open items

- Arctic Shift single maintainer / no SLA → mitigated by local store, PullPush, dump importer.
- PullPush ~67 days stale in our test → treat as old-history fallback only.
- Keyless topic discovery is weak (section 5) → validate in phase 1 with real research questions before investing more.
- Archive freshness varies by source (41 h observed on r/python; other sources claim seconds or weeks); measure continuously via `source_health`.
- Arctic Shift keyword `query` 422 timeout: reproduce and characterize (rate limit vs query cost).
- Reddit removes/deletes content; archives may still hold it. Decide policy (keep, flag, or purge on request).
- AppToken route can vanish any day; it is optional by design.
- All rate numbers from vendors/author docs are unverified until measured by our own `fetch_log`.

## 13. Data classification (on demand, by Claude)

- **Claude is the classifier; the app holds no LLM key.** The app provides items, a versioned taxonomy (rubric + JSON schema), a results table, and a request queue.
- **Flow:** (1) pre-filter in code (no LLM) → (2) Claude calls `get_unclassified` for a batch → labels it → `save_classifications` (schema-validated, idempotent) → (3) optional deep pass on top items with comments → (4) owner reviews/overrides in the dashboard (`review_status`: auto / confirmed / rejected; overrides win and become examples in the rubric).
- **Triggers:** Claude in a session, or the owner via a dashboard button that adds a row to `requests`; Claude picks it up with `get_pending_requests`. Later options (need a decision): dashboard calls the Anthropic API with a key (per-use cost), or launches a headless Claude Code run.
- **Versioning:** results are keyed by `(item, taxonomy, version)`; bumping the version re-queues items. Nothing is classified twice otherwise.
- **Cost control:** pre-filter, batch size limits, per-session item budget shown to the owner.
- First taxonomy: `pain_point_v1` (fields in [USE-CASE-idea-mining.md](USE-CASE-idea-mining.md)).

## 14. Data sync (managed by Claude and by UI)

**Concept:** a *watch* is a standing instruction: "keep r/X (sort/keywords/window) in the local store, no older than N hours/days". Sync runs the watches incrementally using cursors/`last-seen` ids.

- **Control surfaces (same service layer):** MCP tools (`watch_*`, `sync_run`, `sync_status`), dashboard Sync page, CLI (`harvest sync`).
- **Scheduler:** a plain local scheduler (launchd/cron calling `harvest sync --due`) — no LLM involved, so syncing works while Claude is not running. UI can enable/disable and edit schedules.
- **Behaviour:** respects the router/limiter/breaker; each run has a request/time budget; archive sources first (history, 1–2 day lag), optional AppToken for fresher posts when enabled; resumable via cursors; every run recorded in `sync_runs` and `fetch_log`.
- **Concurrency:** single sync worker lock (file lock) so UI, Claude and cron can't run two syncs at once; SQLite WAL for reads during writes.
- **Reporting:** `sync_status` shows per watch: last success, items added, data freshness, which source served it, and any `blocked/partial` state. Failures are visible, never silent.
- **Backfill vs. ongoing:** a watch has a one-time backfill range and an ongoing tail.

## 15. First use case (summary)

Mine Reddit for **problems people face** that a small piece of software could solve (micro-SaaS, micro-app, automation, extension), with a preference for **near-zero maintenance** (static/client-side only or local/GitHub-distributed, no server or DB) and optional revenue. Detail: [USE-CASE-idea-mining.md](USE-CASE-idea-mining.md).

## 16. Decisions needed from owner

1. ~~Store~~ **Decided:** SQLite + local files now; portability rules in section 6 keep a later migration cheap.
2. Dashboard: start with **Datasette (stage A)** and decide on custom stage B after using it? (Classification review, Ideas board and Sync pages need stage B.)
3. First use case is idea mining. Confirm the starting subreddit list in the use-case doc, and the `pain_point_v1` fields/weights (maintenance profile A/B bonus, revenue optional).
3b. UI-triggered classification: queue-for-Claude only (recommended), or also direct API / headless Claude Code later?
4. Keep AppToken tier in plan as opt-in phase 5, or drop it to avoid the app-impersonation risk?
5. Retention policy for deleted/removed content and for usernames.
6. OK to name the project `reddit-harvest`, located at `research/reddit-harvest/`?
