# Plan v4: Autonomous product opportunity research engine

Status: **design; Phase 0 tested on 2026-12-23, waiting for review; no application code**. Results and the proposed Phase 1: [PHASE0-RESULTS.md](PHASE0-RESULTS.md), which takes precedence where the two differ.

 Written 2026-12-23 against the working tree of that date, including the uncommitted Phase 1 evaluation harness.

How to read the claims in this document:

| Label | Meaning |
|---|---|
| **[Code]** | Verified in this repository's code |
| **[Data]** | Measured read-only in the live database on 2026-12-23 |
| **[Ext n]** | External source, numbered in section 13 |
| **[Rec]** | Recommendation of this plan |
| **[Assume]** | My assumption or estimate; to be tested, not relied on |

---

## 1. Executive summary

**Goal.** Configure a project, state an objective and a number N, start a run, and receive up to N well-evidenced product opportunities without supervising the stages.

**Where we are.** Collection, storage, project memory and an evaluation harness work. What is missing is the part that makes it autonomous: nothing in the app can call a model, and there is no notion of a run, a stage, a checkpoint or a budget. Today a person has to open a Claude session and drive every step.

**What to build.** A deterministic Python runner inside the existing app, keeping its state in the existing SQLite database. Code decides what happens next. The model is called only for bounded jobs with a fixed output schema: triage, extract, compare, research, evaluate, write. This is a workflow, not a free-roaming agent.

**Six design decisions that matter most**

1. **Code owns control flow; models own judgement.** No agent decides stages, budgets or stopping.
2. **Opportunities are separate from discussions.** One opportunity has many pieces of evidence. Strength is counted in distinct authors and threads, not posts.
3. **Gates before ranking, and bands instead of decimals.** An opportunity that fails a gate cannot be rescued by a high score, and N is a ceiling, never a quota.
4. **Models that read untrusted text get no tools.** Only the runner writes to the database.
5. **The system proposes changes to itself; only the owner promotes them**, after a test on frozen cases.
6. **No new framework, server, queue or vector database.**

**Three findings that should change your expectations**

- **Collection is down today, and the Reddit supply is at risk.** On 2026-12-23 all 8 logged Arctic Shift calls failed with HTTP 500, and two direct probes returned "Technical difficulties" [Data]. I cannot tell whether this is temporary. Reddit is reported to close its remaining public Data API access in March 2027 [Ext 1]. Arctic Shift, our only working source, is reported to have had an outage in October 2026 and gaps in comment coverage [Ext 2]. PullPush, our fallback, is reported to refuse automated agents [Ext 2], and all 4 of our logged requests to it timed out [Data]. A second, non-Reddit source is therefore in the core roadmap, not a nice-to-have. Phase 1 can still be built and tested on the 2,935 usable posts already stored.
- **Current ideas are thinly evidenced.** All 12 idea cards draw on a single subreddit each; 7 of 12 rest on a single thread and 5 of 12 on a single author [Data]. At most 2 of 12 would pass the evidence gate proposed here. A first run may honestly return fewer opportunities than you ask for.
- **There is no human feedback to learn from yet.** 0 of 1,492 classifications have been reviewed by a person [Data]. Self-improvement has to start with capturing your decisions.

**First useful milestone.** Phase 1 delivers an on-demand run that goes from objective to report without intervention and survives being killed. Scheduling, external research and learning follow in that order of dependency.

**Decisions needed from you** are in section 15.3. How the runner calls Claude (D1) and what counts as success (D7) are decided.

---

## 2. Current architecture and capability audit

### 2.1 What exists

A Python 3.12 application of about 7,800 lines with 155 tests, 64 MCP tools and 6 schema migrations [Code].

```
Arctic Shift / PullPush
        |
  sources -> core (router, pacer, breaker, block detection)
        |
  HarvestService (+ Phase35, Workspace, Insights, Eval mixins)
        |
  Repo -> SQLite (WAL, FTS5)
        |
  MCP server (Claude)   CLI (harvest ...)   Dashboard (Starlette)
```

Live data [Data]:

| Item | Value |
|---|---|
| Posts | 5,230 from 48 subreddits and 4,438 authors, 2026-11-21 to 2026-12-17 |
| Posts flagged removed | 2,295 (44%) |
| Usable posts | 2,935 |
| Posts with comments fetched | 50 (1%), giving 882 comments |
| Projects | 2: `micro-app-ideas`, `developer-tools-intelligence` |
| Classifications | 1,492, of which 1,275 were skipped by filter or in bulk and 217 judged by Claude |
| Ideas / findings | 12 / 13 |
| Evaluation set | 60 items, 40 development and 20 holdout, 32 human-adjudicated |

### 2.2 Components to keep unchanged

| Component | Why it is good enough |
|---|---|
| Source router with preference order and per-attempt logging (`core/router.py`) | Handles fallback and separates rate limiting from failure |
| Circuit breaker (`core/breaker.py`) | State is persisted, so all processes share it |
| Block-page and slow-down detection (`core/detect.py`) | Avoids storing error pages as data |
| Coverage windows (`repo.gaps`) | Records what was fetched and trusted; the basis for incremental collection |
| Idempotent upserts by post id (`repo.upsert_posts`) | Re-fetching is safe |
| Verbatim quote checking for findings (`service_ws._evidence_rows`) | Directly reusable as a hard check on model output |
| Label validation and protection of human-reviewed labels | Already enforces the right rule |
| Projects, sources with roles and reasons, summaries, activity log | The research memory a run needs to read and write |
| Evaluation harness | Blind runs, frozen snapshots, adjudication, honest denominators |

### 2.3 Where a person is needed today

1. Choosing subreddits and keywords. `find_subreddits` checks names and prefixes; it has no topical search.
2. Starting each collection, because one call is capped at 10 requests.
3. Every classification batch, comment fetch, insight, finding and idea.
4. Noticing that two posts describe the same problem.
5. All competitor and market research, whose results live only in Markdown files.
6. Deciding when there is enough evidence.
7. Restarting anything that stopped.

### 2.4 Weak points

**Reliability**

| Weakness | Evidence |
|---|---|
| Rate limiting is per process | The pacer is in memory (`core/limiter.py`). 13 `harvest mcp` processes were running during this audit. Each believes it alone is using Arctic Shift. |
| A crash strands queued work | A request is claimed as `in_progress` with no attempt count and no reset (`repo_p35.py:220`) |
| No automatic retry and no dead letter | A failed source call returns an error to the caller [Code] |
| Scheduling is essentially untested | 3 watches, 2 sync runs ever, both `partial`. All 3 watches have been overdue since 2026-12-19 [Data] |
| No working source at the time of writing | Arctic Shift: HTTP 500 on every call on 2026-12-23. PullPush: 4 of 4 calls timed out. The circuits are open, as designed [Data] |

**Data quality**

| Weakness | Evidence |
|---|---|
| Short history | 27 days in total, and under 4 days for several busy subreddits [Data] |
| Engagement is unreliable | Scores and comment counts are snapshots taken at ingestion, often 0 for fresh posts [Code] |
| Very few comments | 1% of posts have them, yet comments hold most workarounds and counter-evidence |
| Removed content is retained | 411 posts flagged removed still hold their text, because the upsert deliberately keeps earlier text [Code, Data] |

**Research quality**

| Weakness | Evidence |
|---|---|
| Ideas do not know how independent their evidence is | `demand_hint` counts posts and subreddits, not authors |
| Scores look more precise than they are | Demand and feasibility are free 0–100 numbers supplied by the model. An idea with 1 author scores 52.3, above one with 3 authors at 42.0 [Data] |
| Ideas cannot hold counter-evidence | `idea_evidence` has no stance; findings do |
| No clustering or duplicate detection | Ideas are created by hand through `idea_upsert` |
| Classification sees little | Title plus the first 800 characters; no comments, flair or domain |
| Labels are not reproducible | No prompt, model or context version is stored. `upgrade_pain_point` rewrites the rubric in place without a new version (`classify.py:86`) |

**Isolation.** Labels are shared between projects that use the same taxonomy. Watches have no project. `project_brief.method.stats` covers the whole taxonomy. The `query_local` SQL tool can read every table, including evaluation labels, so holdout protection is procedural rather than technical [Code].

### 2.5 Documentation versus implementation

The existing documents match the code in the areas checked. Three clarifications:

- The `requests` queue is described as a way to trigger work, but `classify` requests still wait for someone to open a Claude session.
- PLAN.md treats PullPush as a stale fallback. In practice it has never returned a result here.
- Of the Research Quality v1 changes, only C1 (evaluation) is built. C2–C10 remain proposals; this plan absorbs several of them (section 14.8).

---

## 3. Capability versus gap matrix

Status: **Ready** (reuse unmodified), **Partial** (extend), **Missing**.

| Capability | Status | Existing piece | Gap to close | Phase |
|---|---|---|---|---|
| Project isolation of goals, sources, findings | Partial | `projects`, `project_subreddits` | Isolated runs, signals, opportunities, feedback | 1 |
| Research configuration | Partial | `goal`, `method_md`, `default_taxonomy` | Versioned spec: N, budget, criteria, exclusions | 1 |
| Incremental collection | Ready | `search_posts`, `coverage` | Called by the runner in a loop | 1 |
| Deduplicated storage | Ready | Upserts | None | – |
| Source health | Ready | `source_health`, `fetch_log` | None in the code; no source is currently responding | – |
| Cross-process rate limit | Missing | In-memory pacer | Shared pacer state | 1 |
| Source and keyword discovery | Partial | `find_subreddits`, `rising_terms` | Model proposes, code verifies, yield decides | 2 |
| Triage | Partial | Taxonomies, `save_classifications` | A broad `product_signal` taxonomy and a headless caller | 1 |
| Structured signal extraction | Missing | – | `signals` table with verified quotes | 1 |
| Clustering into opportunities | Missing | FTS5 | Candidate search plus model comparison | 1 |
| Independence counting | Missing | Author and thread columns | Computed in code | 1 |
| External research | Missing | – | Research worker and stored sources | 2 |
| Evaluation gates and ranking | Partial | `idea_total` | Gates, bands, reasons | 1–2 |
| Standard report | Partial | `project_report` | Opportunity report template | 1 |
| Run state, checkpoint, resume | Missing | `sync_runs`, file lock pattern | `runs`, `work_items` | 1 |
| Retries, dead letter | Missing | Breaker | Attempt handling | 1 |
| Cost and token budget | Missing | Request budgets only | Per-call ledger and hard stops | 1 |
| Scheduling | Partial | `harvest worker`, watches | One `launchd` job | 3 |
| Notifications | Missing | – | Desktop notice and run page | 3 |
| Feedback capture | Partial | Idea and finding status | Reason codes, outcomes | 4 |
| Evaluation of labels | Ready | `eval_*` | New set for the broad rubric | 4 |
| Evaluation of clustering, ranking, reports | Missing | – | Small dedicated sets | 4 |
| Versioned prompts and rules | Missing | Taxonomy version | `config_versions` | 1 (record), 4 (promote) |
| Second source | Missing | `Source` interface | One adapter, namespaced ids | 5 |

---

## 4. Proposed end-to-end pipeline

### 4.1 Flow

```
 research spec (project, objective, N, budget)
        |
   1 PLAN ........ choose sources, windows, queries
        |
   2 COLLECT ..... fetch only missing windows          (no model)
        |
   3 TRIAGE ...... is there a product signal?          (model, batch of 20)
        |
   4 DEEPEN ...... fetch comments for promising posts  (no model)
        |
   5 EXTRACT ..... signals with exact quotes           (model, one thread)
        |
   6 CLUSTER ..... join or create an opportunity       (code finds, model compares)
        |
   7 GATE A ...... enough independent evidence?        (code)
        |  yes                    | no -> stays in the pool as "insufficient evidence"
   8 RESEARCH .... competitors, prices, gaps           (model with web tools)
        |
   9 EVALUATE .... bands with reasons, then a skeptic  (model, two calls)
        |
  10 GATE B ...... verdict and ranking                 (code)
        |
  11 REPORT ...... up to N, plus what was not included (model writes, code checks)
        |
   owner feedback
```

Stages 1–10 repeat in **rounds**. After each round the runner stops if any of these is true:

- N opportunities have qualified.
- A budget is exhausted.
- Two consecutive rounds produced no new qualifying opportunity ("dry").
- No unexplored source window remains.

The stop reason is printed in the report. This is what prevents padding: the runner never lowers a gate to reach N.

### 4.2 A. Research configuration

A versioned YAML spec per project, stored in the database and exportable as a file. Changing it creates a new version; past runs keep the version they used.

```yaml
objective: "Find small software products a solo developer can build and charge for"
audience: [freelancers, small online sellers]
include_categories: [web app, browser extension, automation, integration]
exclude: [crypto, gambling, medical advice, needs a sales team]
target_opportunities: 10          # a ceiling, not a quota
discovery:
  sources: project                # core and candidate sources of the project
  propose_new_sources: 3          # maximum per run
  window_days: 90
  explore_share: 0.10             # random posts that bypass phrase filters
depth: {comments_per_thread: 40, research_top: 15}
gates: default-v1                 # reference to a versioned rule set
constraints: {max_build_weeks: 6, max_monthly_running_cost_usd: 20}
budget: {usd: 25, model_calls: 400, source_requests: 250, hours: 6}
schedule: null                    # for example "sun 07:00"
```

Isolation: runs, signals, opportunities, evaluations and feedback all carry `project_id`. Raw posts and comments stay shared, because they are facts rather than conclusions.

### 4.3 B. Discovery and collection

Keep `search_posts` and its coverage logic. The runner turns a plan into small work items, one per source window, so each can be retried alone.

How a run finds **new** discussions instead of popular ones:

1. **Coverage first.** Fetch only windows not yet covered, newest gap first, then further back.
2. **Skip what was judged.** A post already triaged under the active version is not triaged again. A thread is reopened only if its stored comments changed.
3. **Stratify.** Choose posts across weeks and sources instead of taking the newest. Do not rank fresh posts by score, because the score is a snapshot.
4. **Explore.** Reserve 10% of triage for random posts that the phrase filter would reject. This also measures what the filter misses.
5. **Follow yield.** Allocate the next round by qualifying signals per 100 posts triaged, with a minimum share for new sources so an early winner does not take everything.
6. **Propose sources.** The model may suggest subreddits. Code verifies existence and activity, adds them as `candidate` with a reason, and respects earlier `rejected` decisions.

**Limitation.** Arctic Shift cannot search all of Reddit by topic. Text search needs a subreddit or author and is refused for very active subreddits [Code]. Discovery is therefore "choose communities, then read them", and the report must say which communities were read.

### 4.4 C. Extraction and classification

**Triage** uses the existing classification tables with a new, broader taxonomy, `product_signal` v1, created as a new row. It leaves `pain_point` and `devtool_signal` untouched. Labels: `signal_type`, `is_first_hand`, `promo_risk`, `worth_deepening`, `reason`. Allowed signal types: problem, unmet need, complaint, workaround, recommendation or comparison, switching, pricing or willingness to pay, launch, none, **unclear**.

**Extraction** reads one thread (post plus comments) and returns zero or more signals:

| Field | Note |
|---|---|
| `actor`, `job`, `obstacle` | The normalised problem: who, doing what, blocked by what |
| `keyphrases` | 3–5, including synonyms, used for matching |
| `current_workaround`, `tools_named` | |
| `wtp_level` | none / complains about price / states willingness / reports paying |
| `stance` | supports the problem, or argues against it |
| `source_item`, `quote` | Quote must match stored text exactly |
| `certainty` | clear / ambiguous |

Rules enforced by code: a quote that is not found verbatim rejects the signal; a launch post is evidence of supply, never of demand; an ambiguous signal is stored but does not count towards a gate.

**Clustering.** For each signal:

1. Code searches existing opportunities in the project with FTS5 over the normalised problem and keyphrases, and takes the top 5.
2. The model compares the signal with those 5 and answers `same`, `related`, `different` or `unsure`, with a reason.
3. `same` joins. `related` links without adding to the count. `different` and `unsure` create a separate opportunity; `unsure` is flagged.

A second pass at the end of each round compares opportunities with each other. Merges are recorded and reversible. When in doubt, keep items separate: a false merge invents demand, while a false split only understates it.

Using a model to add keyphrases and to judge pairs is a studied approach to clustering short text [Ext 3]. Embeddings are deferred until measured recall shows that FTS candidates miss true matches (section 10.4).

### 4.5 D. Enrichment and deeper research

Only opportunities that pass Gate A are researched, up to `research_top`.

**Inside our data:** search stored posts for more cases, fetch more comments, and explicitly search for counter-evidence such as "just use X".

**Outside:** a research worker receives a short neutral brief written by the runner, never raw Reddit text. It returns competitors, prices, visible gaps, free alternatives and platform risk. Each fact needs a URL, an access date and a short excerpt.

Every statement in an opportunity belongs to exactly one class:

| Class | Meaning | Required support |
|---|---|---|
| `source` | Someone said it in a stored discussion | Item id and verified quote |
| `external` | Found on the web | URL, date, excerpt |
| `inference` | The model concluded it | Ids of the statements it rests on |
| `assumption` | Not supported yet | How to test it |

Code rejects a report in which a `source` or `external` statement lacks its support. The word "validated" is not allowed for anything based only on discussions. Stated willingness to pay is weak evidence: one meta-analysis of 77 studies puts the average overstatement at about 21% [Ext 4], and a forum remark is less controlled than a study.

### 4.6 E. Evaluation and ranking

**Independence is computed by code, not by the model:**

- `authors`: distinct non-deleted authors with first-hand signals
- `threads`: distinct discussions
- `communities`: distinct subreddits or sources
- `weeks`: distinct calendar weeks

People agreeing inside one thread prompted each other, so `threads` matters more than `authors`.

**Gate A, enough evidence to research** [Assume: starting values]
At least 3 threads, 5 first-hand authors, and either 2 communities or 2 separate weeks.

**Gate B, qualified to be reported** (extended by the revenue gates in PHASE0-RESULTS.md, section 7)
Gate A, plus: at least 3 competitors or alternatives examined, or a documented search that found none; no strong free alternative that covers the need, unless a specific gap is quoted; within the project's constraints; no unresolved policy or legal blocker; and no fatal objection from the skeptic.

**Criteria.** Each is rated `strong`, `moderate`, `weak` or `unknown`, with a reason and statement ids:

severity · evidence quality · recurrence · audience reachability · competition · differentiation · willingness to pay · monetization · feasibility · running cost

**Evidence confidence** is rated separately as high, moderate, low or very low. It starts at moderate and is lowered for few threads, a single community, promotional sources, indirect statements or contradictions. The idea of separating certainty from attractiveness is borrowed from GRADE in medicine [Ext 5]; the rules here are ours. With discussion data only, `high` is not available.

**Skeptic.** A separate call, without the first evaluation's reasoning, tries to refute the opportunity. It is a check, not proof: models struggle to correct themselves without outside feedback [Ext 6] and tend to prefer their own writing [Ext 7].

**Ranking.** Verdict first, then evidence confidence, then the number of strong criteria minus the number of weak ones, then threads. No decimal score is shown.

| Verdict | Counts towards N |
|---|---|
| **Test next**: passes Gate B | Yes |
| **Promising**: passes Gate A, but research is incomplete or mixed | No, listed separately |
| **Insufficient evidence** | No, listed as a count with the closest misses |
| **Rejected**, with a reason code | No |

Rejected and insufficient opportunities stay in the pool. They return only if new evidence changes the reason, for example twice as many threads. This stops the same idea reappearing every week.

### 4.7 F. Opportunity report

One Markdown file per run in `data/reports/`, plus a dashboard page. Per opportunity:

1. Title and verdict
2. Problem statement
3. Target audience
4. Evidence: 3–5 quotes with links, and counts of threads, authors, communities and weeks
5. Counter-evidence
6. Existing alternatives and competitors, with links and prices
7. Market gap
8. Potential monetization
9. Suggested smallest product
10. Implementation complexity and running cost
11. Risks and assumptions, each with the cheapest test
12. Evidence confidence and what limits it
13. Recommendation

The run header states: requested N, delivered number, stop reason, communities read, date range, posts read, removed share, cost, failures, and what was not checked. Reports contain no usernames.

---

## 5. Component architecture and responsibilities

### 5.1 New modules

```
src/harvest/engine/
  runner.py        run loop, stages, rounds, budgets, resume
  stages.py        one function per stage: make items, apply results
  worker_llm.py    one interface, one implementation at first
  schemas.py       output schemas and validators
  gates.py         independence counts, gates, ranking (pure functions)
  report.py        template and statement checker
  prompts/*.md     versioned prompt files
store/repo_engine.py
store/migrations/007_engine.sql
```

### 5.2 Who may do what

| Component | Reads | Tools | Writes to database |
|---|---|---|---|
| Runner | Everything it needs | Source router | **Yes, the only writer** |
| Triage, extract, cluster workers | Untrusted posts | **None** | No |
| Research worker | A neutral brief, web pages | Web search and fetch only | No |
| Evaluate, skeptic, report workers | Structured statements | None | No |
| Owner | Reports | Dashboard, CLI | Feedback, promotion, adjudication |

Interactive Claude sessions keep the MCP tools. Add only four: `run_start`, `run_status`, `run_cancel`, `opportunity_list`. The runner calls Python directly and does not go through MCP.

### 5.3 Why each addition is necessary

| Addition | Why the existing piece is not enough | Added complexity | Alternative rejected |
|---|---|---|---|
| Runner | `harvest worker` handles only syncs and comment fetches, with no stages or resume | One process | Temporal needs a server. DBOS documents a Postgres system database [Ext 8]. An agent as orchestrator is harder to resume and to bound. |
| `runs`, `work_items` | `requests` has no attempts, outputs, run or dependencies | Two tables | Extending `requests` would mix owner requests with machine steps |
| LLM worker | The app cannot call a model | One adapter | A framework adds an abstraction we would have to debug |
| `signals`, `opportunities` | `classifications` holds one label set per post; `ideas` has no stance, membership or independence | Four tables | Overloading `ideas` would put machine candidates among your curated cards |
| `external_sources` | Findings accept only stored posts and comments | One table | Links in free text cannot be checked |
| `config_versions` | Taxonomies are versioned, prompts and gates are not | One table | Git alone does not say which version produced a row |

`ideas` stays as **your** shortlist. Accepting an opportunity creates an idea card, just as `finding_promote_to_idea` does today.

---

## 6. Data model and persistence

All changes are additive, in one migration (`007_engine.sql`). Existing rows are not rewritten. Outline, not final DDL:

```sql
research_specs(id, project_id, version, body_yaml, sha256, created_at, UNIQUE(project_id, version))

runs(id, project_id, spec_id, trigger, status, stop_reason, round, target_n,
     budget_json, versions_json, cancel_requested, heartbeat_at, started_at, finished_at, report_path)

work_items(id, run_id, stage, round, item_key, input_hash, status, attempts, not_before,
           output_json, error_class, error_text, created_at, finished_at,
           UNIQUE(run_id, stage, item_key))

llm_calls(id, work_item_id, worker, model, config_version_id, input_hash,
          tokens_in, tokens_cached, tokens_out, cost_usd_est, duration_ms, outcome, created_at)

signals(id, project_id, run_id, item_kind, item_id, post_id, author_key, type, stance, actor, job,
        obstacle, keyphrases_json, workaround, tools_json, wtp_level, quote, certainty,
        config_version_id, created_at, UNIQUE(project_id, item_kind, item_id, obstacle, config_version_id))

opportunities(id, project_id, title, problem, status, reason_code, merged_into, idea_id, created_run_id, updated_at)
opportunity_signals(opportunity_id, signal_id, relation, reason, PRIMARY KEY(opportunity_id, signal_id))
opportunity_evaluations(id, opportunity_id, run_id, bands_json, confidence, verdict, gate_json, skeptic_json)

external_sources(id, url, title, fetched_at, excerpt, content_sha256)
statements(id, opportunity_id, run_id, class, text, refs_json)

feedback(id, project_id, target_kind, target_id, decision, reason_code, note, by, created_at)
config_versions(id, kind, name, version, body, sha256, status, promoted_by, eval_json, created_at,
                UNIQUE(kind, name, version))
source_pacer(source PRIMARY KEY, next_slot_at, cooldown_until)
```

Plus one nullable column, `classifications.work_item_id`, so a triage label points to the call that made it.

Principles:

- **Raw data, conclusions and feedback stay in separate tables.** A bad run can be discarded without touching posts.
- **Every conclusion is traceable:** report → statement → signal → stored quote → post; and signal → work item → model call → prompt version.
- **`author_key`** is a salted hash, used only for counting.
- **One writer.** SQLite in WAL mode lets readers continue during a write but allows a single writer at a time [Ext 9]. Transactions stay short, and no transaction is held open during a model or network call.

**Growth** [Assume]: the database is 36 MB for about 5,000 posts, evaluation snapshots and indexes included. At 5,000 new posts a week that suggests under 2 GB a year, well within SQLite's range. PostgreSQL is not needed.

---

## 7. Execution and orchestration

### 7.1 The run loop

```
acquire file lock (one engine run at a time)
reset work items left "running" by a dead process
while not stopped:
    for stage in order:
        create this stage's items from the finished previous stage    # deterministic
        process pending items, up to `parallel` at once
    decide: next round or stop
write report, notify
```

A file lock already protects sync (`service_p35.py:353`). The operating system releases it when a process dies, so stale work can be reset at start without leases or heartbeat voting.

### 7.2 Work item lifecycle

`pending → running → done | retry (with not_before) | dead | skipped`

- `item_key` identifies the subject, for example a post id. `input_hash` covers the inputs and the configuration version.
- The output, its derived rows and the `done` status are committed in **one transaction**.
- A completed item never runs again in the same run. Across runs, a matching `input_hash` reuses the earlier output.
- A crash after a model answers but before the commit repeats that one call. This is at-least-once execution, and the cost is one call per active worker.

The pattern of recording each step's output and resuming at the first unrecorded step is the same one used by durable workflow engines [Ext 8]; here it takes one table.

### 7.3 Parallelism

- Source requests: always sequential.
- Model calls: 2–3 at a time, on independent items within a stage. Results are written by the main thread.
- Projects: one run at a time. More would only compete for the same source and quota.

Anthropic reports that multi-agent research used about 15 times the tokens of a chat and suits tasks with much parallel work [Ext 10]. We use parallel **calls**, not cooperating agents.

### 7.4 Calling Claude

The interface is `call(prompt_version, input, schema, tools, limits) -> output, usage`.

| | A. Headless Claude Code (`claude -p`) | B. Anthropic API | C. Managed Agents, scheduled | D. Scheduled Claude session over MCP |
|---|---|---|---|---|
| Billing | Draws on your plan's limits today [Ext 11] | Pay per token; some plans include monthly API credits [Ext 11] | Tokens plus session runtime | Plan |
| Structured output | `--json-schema` [Ext 12] | Native | Native | No enforced schema per step |
| Cost data | Estimated cost and usage in JSON output [Ext 12] | Exact usage | Usage | Weak |
| Isolation | Flags must switch off hooks, settings, MCP servers and tools | Clean by construction | Hosted sandbox | Full tool access: poor fit |
| New dependency | None | `anthropic` package and a credential | Beta service, data leaves the machine | None |
| Main risk | Terms or limits change; shares quota with your own work | Direct spend | Not local-first | Not resumable per item |

**Recommendation: start with A, behind an interface that makes B a one-file change.** A needs no key and no dependency. Move to B when quota interrupts runs, or if headless billing changes. Anthropic announced such a change for June 2026 and then paused it [Ext 11], so do not treat A as permanent. This is your decision (D1).

Candidate invocation, using flags confirmed in the installed version's help text but **not yet executed**:

```
claude -p --safe-mode --strict-mcp-config --tools "" --permission-prompts none \
  --system-prompt "<worker prompt>" --output-format json --json-schema '<schema>' \
  --no-session-persistence --max-budget-usd 0.50
```

Phase 0 must prove that this loads no hooks, project instructions, MCP servers or tools. `--bare` would be cleaner, but it does not use a subscription login [Ext 12]. The runner checks `is_error` and the presence of `structured_output`; a zero exit code alone is not success.

### 7.5 Scheduling

One `launchd` job using `StartCalendarInterval`, calling `harvest run --due`. Such a job runs on wake if the computer was asleep at the scheduled time, while cron jobs are skipped; neither runs if the computer was off [Ext 13]. The command also checks for overdue projects at every start, which covers the powered-off case. Wrap runs in `caffeinate -i` to prevent idle sleep.

A closed laptop still pauses a run. That is acceptable, because a run resumes.

---

## 8. Failure recovery and observability

### 8.1 Failure handling

| Failure | Response |
|---|---|
| Source rate limit or cooldown | Wait as instructed; does not count as an attempt |
| Source error or timeout | Retry after 1, 5 and 30 minutes, then dead |
| Source circuit open | Continue with stored data; pause the run if nothing is left to do |
| Invalid model output | One retry with the validation error, then dead |
| Quote not found | Drop the signal and count it; never repair the quote |
| Model refusal | Mark the item skipped with the reason |
| Plan quota reached | Pause the run as `waiting_quota` and resume later |
| Budget reached | Finish active calls, evaluate what exists, write a partial report |
| More than 20% of a stage dead (minimum 10 items) | Stop as `blocked` and notify: this is systematic, not bad luck |
| Process killed, sleep or reboot | Next start resumes from the last committed item |
| Database locked or disk full | Stop cleanly; do not retry in a loop |

Dead items stay visible. `harvest run retry <id>` requeues them after a fix.

### 8.2 Run states

`queued · running · waiting_source · waiting_quota · blocked · completed · cancelled · failed`

A completed run also has a stop reason: `target_reached`, `budget`, `dry` or `sources_exhausted`. Finishing with fewer than N is a normal completion.

Cancelling sets a flag that is checked between items. Finished work is kept.

### 8.3 What you can see

- `harvest run status`: stage, progress, spend, failures, reason for waiting.
- A dashboard run page with a funnel (collected → triaged → signals → opportunities → qualified), cost per stage, dead items and the report.
- A JSON-lines log per run in `data/logs/`, containing ids and errors but no post text.
- Every model call in `llm_calls`.

**Notifications** go out in only three cases: completed, blocked, or waiting longer than 24 hours. Use a macOS notification plus a dashboard banner. Nothing is sent to an outside service.

**Backups.** Before a scheduled run, use SQLite's backup API, check integrity, and keep the last 5. There are 12 manual backup files in `data/` today with no rotation; the runner must only delete backups it created itself.

---

## 9. Self-improvement architecture

### 9.1 Principle

Improvement here means **changing versioned text and rules on the basis of recorded evidence**. It is not model training, and nothing changes itself silently.

```
owner feedback and run statistics
   -> pattern report ("8 of 14 rejections: strong free alternative")
   -> proposed change: one diff, one hypothesis, one target metric
   -> test on frozen cases, old version against new
   -> owner approves or rejects
   -> new version active for future runs; previous version kept for rollback
```

### 9.2 Feedback to capture

One click plus an optional note, on each opportunity in the dashboard:

- **Decision:** accept, reject, later, already known
- **Reject reason:** not a real problem · weak evidence · strong free alternative · crowded market · no willingness to pay · hard to reach the audience · too complex · running cost · outside my interest · duplicate · unsupported claim
- **Corrections:** wrong label, wrong merge, missing evidence, unsupported statement
- **Outcome later:** tested, built, launched, revenue, dropped, with a date

`outside my interest` is a preference, not a quality error. It may change the project's spec but never the classifier.

### 9.3 Six separate loops

| Loop | Signal | What may change | Measure |
|---|---|---|---|
| Discovery | Yield per source; exploration sample | Sources, queries, allocation | Signals per 100 posts; share missed by the filter |
| Extraction | Label corrections | Triage and extraction prompts | Precision and recall on frozen items |
| Clustering | Merge and split corrections | Comparison prompt, candidate count | False merge rate; candidate recall |
| Evidence depth | "Weak evidence", "unsupported claim" | Comment depth, research prompt | Statement check failures; missed competitors |
| Ranking | Accept or reject, outcomes | Gate values, criteria text | Accepted share of delivered |
| Efficiency | Calls, retries, cost | Batch size, model, effort | Cost per qualified opportunity |

Each loop changes its own configuration. Two loops are never changed in the same test, or the cause cannot be identified.

### 9.4 Safeguards

1. Model labels are never stored as ground truth. Only human adjudication is.
2. The runner has no path to evaluation write functions or to `config_versions.status = 'active'`.
3. Promotion is a CLI or dashboard action that shows the diff and test result and asks for confirmation.
4. Every run records the versions it used, so old results remain explainable.
5. Rollback means activating the previous version.
6. Automatic prompt optimisation is excluded for now. A recent study found gains that did carry over to unseen topics, but only with detailed feedback per dimension, and it recommends separate topics per split and several seeds [Ext 14]. We have neither the volume nor the data yet.

**Honest limit.** All processes run under your user account on one machine. These controls prevent accidents and drift, not a determined bypass. `eval_adjudicate` accepts any caller's claim to be "human" [Code]; Phase 4 adds an interactive confirmation.

---

## 10. Evaluation and quality control

### 10.1 What the current harness does

Verified in `eval_metrics.py` and `service_eval.py`; no scoring has been run.

| Question | Answer |
|---|---|
| Blank reference field, per-field metrics | Skipped. The denominator counts only items where the reference defines the field. Correct. |
| Blank reference field, whole-item exactness (`all_fields_exact`) and disagreement lists | **Counted as a mismatch** when the run has a value. A blank human sentiment field makes an otherwise correct item look wrong. |
| Run omits a field that the reference has | Counts as a disagreement. Reasonable. |
| Blank in reviewer comparison (`field_diffs`) | Ignored, so a missing value is not reported as a difference. This is the opposite of the exactness rule. |
| Audit of "human changed the labels" | Treats a blank as a change, so it overstates human disagreement: 7 of 10, although the main labels changed on 0 of 10. |
| Reviewer disagreement | Stored as `pending` with the differing fields. Never resolved automatically. |
| Preservation | Runs are never overwritten; snapshots are frozen and hashed; human and model-agreed references are marked and scored separately. |
| Versions | A set is tied to a taxonomy row, but the rubric text is not copied. An in-place rubric edit would silently change its meaning. |

**Consequence:** until fixed, use per-field metrics and ignore whole-item exactness. The fix is small (section 14, Phase 4) and changes scoring code, so it needs your approval.

### 10.2 The two rubrics must not be mixed

`devtools-gold-v1` contains a scope conflict:

- The taxonomy, the baseline labels and both reviewer runs used the **narrow** developer-tools rubric.
- The 32 human decisions used the **broader** software-product scope.

A difference between reviewer and human may therefore be a change of scope, not an error. **[Rec]**

1. Keep `devtools-gold-v1` as it is, and add a written scope note. Do not use it to approve the new engine.
2. Create a new set, `product-signal-v1`, for the new taxonomy. Pin the rubric text by hash in the set.
3. Never add the scores of the two sets together.

### 10.3 The 20 holdout items

They have no reviewer labels, so the set cannot be locked. Locking with `exclude_pending` would remove the entire holdout.

| Option | Cost to you | Result |
|---|---|---|
| **A. Leave untouched for now** (recommended) | None | The holdout stays clean until you decide the set is worth finishing |
| B. Finish it under the broad scope | Two blind runs plus about 20 decisions | A usable but small test set. Requires a rubric that states the broad scope. |
| C. Finish it under the narrow scope | Same | Inconsistent with your 32 decisions: not recommended |

If B is chosen: use fresh sessions that do no tuning, show items one batch at a time, let a person decide, lock, then score once per candidate. The access log already exists.

For the new set, keep holdout labels **outside** the main database, in a separate file that `query_local` cannot reach. This turns a procedural rule into a technical one.

### 10.4 What to measure

| Stage | Frozen set | Metric | Starting target [Assume] |
|---|---|---|---|
| Triage | 80 posts (50 dev, 30 holdout), human-adjudicated | Precision, recall | Recall ≥ 0.85, precision ≥ 0.70 |
| Extraction | 30 threads | Quote validity; missed main problem | 100%; ≤ 15% |
| Clustering | 60 pairs, half of them hard | False merges; candidate recall at 5 | ≤ 5%; ≥ 90% |
| Research | 10 opportunities with known competitors | Main competitor found | ≥ 90% |
| Report | Every run | Statements with valid support | 100%, blocking |
| Ranking | Every run | Share of delivered opportunities you accept | Baseline first; no target until 30 decisions |

Split by source and topic, so near-identical discussions never sit on both sides. Anthropic's guidance is to begin with 20–50 tasks taken from real failures, run several trials, calibrate model graders against people, and let graders answer "unknown" [Ext 15].

**Small samples.** With 18 of 20 correct, the 95% interval is roughly 70% to 97%. A change of two or three items is noise. Always show counts.

### 10.5 Promotion rule

A new version is promoted only if all of these hold:

1. The hypothesis and primary metric were written down before the test.
2. The primary metric improves on the development set in 3 repeated runs.
3. No blocking check gets worse.
4. The holdout, used once per candidate, does not contradict the result.
5. You approve it.

Each use of a holdout weakens it. After about 5 candidates, refresh it with new items. People also refine their criteria while grading [Ext 16], so a changed rubric requires a new version and re-adjudication, not edited labels.

---

## 11. Cost and resource management

### 11.1 Cost of one run

**[Data]** Projected from the Phase 0 measurements on 2026-12-23; see [PHASE0-RESULTS.md](PHASE0-RESULTS.md). Clustering and report cost are still estimates [Assume]. Size: 1,000 posts triaged, 120 threads read, 15 opportunities researched, all on Claude Opus 5.6.

| Stage | Claude Code, list price | Same tokens on the API |
|---|---|---|
| Triage (50 calls) | $4.55 | $3.33 |
| Extract (120) | $10.43 | $8.74 |
| Cluster (100) | $3.20 | $1.40 |
| Research (15) | $3.78 | $3.78 |
| Evaluate and skeptic (30) | $2.84 | $1.94 |
| Report (15) | $1.87 | $1.23 |
| **Total** | **about $27** | **about $20** |

On the subscription nothing is billed; such a run uses at most about half of a 5-hour window and about 8% of a week.

**Model choice.** Default to Claude Opus 5.6 everywhere. For triage, Claude Sonnet 5.6 cost about half and Claude Haiku 5.5 about a twentieth in Phase 0, but Haiku agreed with Opus on signal or no signal for only 50 of 60 posts, against 60 of 60 between two Opus runs. Extraction is the largest cost, so savings on triage are limited.

### 11.2 Controls

- Four hard limits per run: dollars (estimated), model calls, source requests, hours.
- Limits are checked before each item. Reserve 15% for evaluation and the report, so a run never ends without output.
- A maximum input size per stage. The per-call cost option of Claude Code stops only after the limit is passed [Data], so the runner counts cost itself.
- The cheapest filter runs first: code, then triage, then threads, then web research.
- Results are reused through `input_hash`.
- A monthly limit across projects for scheduled runs.

### 11.3 Growth

Cost grows with **new** posts triaged and the number of opportunities researched, not with stored history. Research is capped by `research_top`, so at ten times the collection volume only triage and extraction grow. At that point move triage to a cheaper model or a batch API.

Source requests are the real ceiling. At one request every 2 seconds plus about 2 seconds of latency [Code, Data], 250 requests take around 17 minutes without cooldowns. 62 of 270 logged calls ended as rate limited [Data], most of them refused by our own pacer before being sent.

---

## 12. Security and source compliance

### 12.1 Untrusted text

Any post or web page may contain instructions aimed at the model. The dangerous combination is private data, untrusted content and a way to send data out; the advice is to avoid having all three together [Ext 17].

| Worker | Private data | Untrusted text | Can send data out |
|---|---|---|---|
| Triage, extract, cluster | Little | Yes | **No**: no tools |
| Research | **No**: neutral brief only | Yes (web) | Yes: searches and URLs |
| Evaluate, report | Yes | Only as checked statements | **No** |

Further rules:

- Output is accepted only through a schema, with length limits. Text from posts is always treated as data.
- The research worker never sees your notes, other projects or raw posts.
- Accept only `http` and `https` links and escape them in the dashboard, as is already done for permalinks.
- No shell or file tools for any unattended worker.
- An injected post can still distort a label. Independence counts and quotes limit the damage to one author's weight.

### 12.2 Source compliance

This is a risk summary, not legal advice.

| Topic | Position |
|---|---|
| Reddit public API | Secondary reports, citing Reddit's announcements of 30 September 2026, say that new requests ended on 31 October 2026 and remaining public access closes in March 2027 [Ext 1]. I could not open Reddit's own pages from this environment. |
| Commercial use | Reddit's Data API Terms are reported to require an agreement for commercial use. Whether private research on archive data for a product decision is covered is **unresolved**. Read the current terms before relying on this commercially. |
| Arctic Shift | Free, with no uptime guarantee. Its documentation is reported to refer to Reddit's terms for how data may be used [Ext 2]. |
| PullPush | Reported to answer scripted requests with a refusal aimed at agents [Ext 2]. **[Rec]** Remove it from unattended use rather than work around the refusal. |
| Evading blocks | No proxies, rotation or disguised clients. A refusal means stop. |

### 12.3 Personal data and removed content

- Reports and exports contain no usernames.
- **[Rec]** Exclude removed posts from new evidence, and re-check quoted items before a report is written. The 411 removed posts whose text is still stored need a policy from you (D5).
- Reports, logs, specs and backups stay under `data/`, which is not committed. The repository is public.

---

## 13. External research and references

What each source contributed. Items marked † were read only through search summaries or secondary reporting.

| # | Source | Used for |
|---|---|---|
| 1 | [PPC Land: Reddit to halt public Data API access in March 2027](https://ppc.land/reddit-to-halt-public-data-api-access-in-march-2027-as-14-000-apps-register/) † secondary report of Reddit's announcement | Supply risk |
| 2 | [ChatterAPI: Pushshift vs PullPush vs Arctic Shift](https://chatterapi.com/blog/pushshift-vs-pullpush-vs-arctic-shift) † vendor blog, checks dated 14 October 2026; also [Arctic Shift repository](https://github.com/ArthurHeitmann/arctic_shift) | Archive status |
| 3 | [Viswanathan et al., Large Language Models Enable Few-Shot Clustering, TACL 2024](https://aclanthology.org/2024.tacl-1.18) † abstract and excerpts | Keyphrases and pairwise judgements |
| 4 | [Schmidt and Bijmolt, 2020, meta-analysis of hypothetical bias](https://link.springer.com/article/10.1007/s11747-019-00666-6) † abstract; [Murphy et al., 2005](https://econpapers.repec.org/RePEc:kap:enreec:v:30:y:2005:i:3:p:313-325) reports a median ratio of 1.35 † | Stated willingness to pay |
| 5 | [Cochrane Handbook, chapter 14 (GRADE)](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-14) † excerpts | Separating certainty from effect |
| 6 | [Huang et al., Large Language Models Cannot Self-Correct Reasoning Yet](https://arxiv.org/abs/2310.01798) † abstract | Limits of self-review |
| 7 | [Panickssery et al., LLM Evaluators Recognize and Favor Their Own Generations](https://arxiv.org/abs/2404.13076) abstract | Judge bias |
| 8 | [DBOS architecture](https://docs.dbos.dev/architecture); related: [Stripe idempotent requests](https://docs.stripe.com/api/idempotent_requests) | Checkpoint and resume pattern |
| 9 | [SQLite: write-ahead logging](https://www.sqlite.org/wal.html) | Single-writer rule |
| 10 | [Anthropic: How we built our multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system) | Token cost, resume, source quality |
| 11 | [Claude Help Center: Agent SDK with your Claude plan](https://support.claude.com/en/articles/15036540) | Billing of headless use |
| 12 | [Claude Code: run programmatically](https://code.claude.com/docs/en/headless) | Headless options |
| 13 | [Apple: scheduling timed jobs](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/ScheduledJobs.html) archived documentation | Sleep and wake behaviour |
| 14 | [Reflective Prompt Optimization of a Deep-Research Agent](https://arxiv.org/abs/2610.12601) single preprint, abstract | Risks of automatic tuning |
| 15 | [Anthropic: Demystifying evals for AI agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) | Set size, graders, regression |
| 16 | [Shankar et al., Who Validates the Validators?](https://arxiv.org/abs/2404.12272) † abstract | Criteria drift |
| 17 | [Willison: The lethal trifecta for AI agents](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/) | Tool separation |
| 18 | [Anthropic: Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) | Workflow rather than agent |

**How the evidence shaped the design.** [18] recommends predefined workflows for well-defined tasks and adding complexity only when it demonstrably helps. Our stages are known in advance, so a workflow fits. Only external research is open-ended, and it is the only worker with tools.

**What I did not find:** strong evidence that any automated system reliably predicts which product ideas succeed. This design therefore aims at trustworthy evidence and good triage of ideas, not prediction.

---

## 14. Phased roadmap

Each phase is useful alone and needs your approval to start. Size: S = one focused session, M = two or three, L = more [Assume].

### Phase 0: Decisions and feasibility (S)

- **Objective:** Remove the unknowns that could invalidate the plan.
- **Scope:** Decide D1–D5. Test the headless call on 20 stored posts and 3 threads outside the evaluation set. Measure tokens, time, schema failures and isolation. Hand-write one sample report from an existing idea.
- **Dependencies:** None.
- **Outputs:** A short measurement note and an approved report template.
- **Acceptance criteria:** 20 of 20 calls return valid output or a clear error; a planted instruction in test text triggers no tool use; no hook, project file or MCP server is loaded; the cost table is updated with measured values.
- **Verification:** Inspect the event stream of each call; compare table hashes before and after.
- **Excluded:** Migrations, application code, scheduling.

### Phase 1: Working batch loop (L)

- **Objective:** One command goes from objective to report, unattended, and survives a kill.
- **Scope:** Migration 007; runner; shared pacer; stages plan, collect, triage, deepen, extract, cluster, Gate A, a basic evaluation and report; budgets; retries; cancel; CLI; `product_signal` taxonomy. Without external research, the best possible verdict is **Promising**.
- **Dependencies:** Phase 0, D1.
- **Outputs:** `harvest run start | status | cancel | retry`, and a Markdown report.
- **Acceptance criteria:**
  1. A run with N = 5 finishes with no input after the start, using stored posts if no source is available.
  2. Killing the process in each stage and restarting repeats at most the calls that were active, and creates no duplicate rows.
  3. Budgets stop the run, and a report is still written.
  4. With an artificially strict gate, the report delivers 0 opportunities and says why.
  5. All quotes match stored text.
  6. Two processes together respect the source interval.
  7. Existing projects, ideas, findings and evaluation tables are unchanged.
- **Verification:** Unit tests with a fake worker and fake source, a kill test per stage, one real run on a copy of the database, then one on the live database after a backup.
- **Excluded:** Scheduling, learning, dashboard redesign, second source.
- **Proposed change after Phase 0:** include basic market research and Gate B here, because revenue cannot be judged without them.

### Phase 2: Evidence and market research (M)

- **Objective:** Make opportunities good enough to act on.
- **Scope:** Research worker, external sources, statement classes and checker, skeptic, Gate B, full report, source proposals, exploration sample, counter-evidence search.
- **Dependencies:** Phase 1.
- **Outputs:** "Test next" verdicts and a run page in the dashboard.
- **Acceptance criteria:** Every external statement has a URL, date and excerpt; for 10 known opportunities the main competitor is found in at least 9; the skeptic's objections appear in the report; the research worker's recorded input contains no raw post text.
- **Verification:** Replay the 12 existing ideas as a back-test and compare with what the owner already knows. Check 20 external statements by hand.
- **Excluded:** Any claim of market size without a cited source; automatic contact with anyone.

### Phase 3: Unattended operation (M)

- **Objective:** Run periodically without supervision.
- **Scope:** `launchd` job, overdue check, notifications, quota waiting, backup rotation, monthly limit, run history.
- **Dependencies:** Phase 1, preferably Phase 2.
- **Outputs:** An installable and removable schedule.
- **Acceptance criteria:** Four consecutive scheduled runs finish or stop with a clear reason and no manual repair; a run missed during sleep starts on wake; a simulated source outage leads to `waiting_source` and later recovery; consecutive runs repeat no triage and re-propose no rejected opportunity without new evidence.
- **Verification:** Two weeks of real operation, plus simulated outage, quota and disk failures.
- **Excluded:** Cloud hosting, parallel projects, e-mail or chat integrations.

### Phase 4: Feedback and evaluation (M)

- **Objective:** Measure quality with your judgement.
- **Scope:** Feedback buttons and reasons; correction of blank handling in the harness; pinned rubric text; `product-signal-v1`; clustering pairs; configuration versions with a promotion step; interactive confirmation for human labels.
- **Dependencies:** Phase 2 output to judge. Owner time of about 2–3 hours [Assume].
- **Outputs:** A baseline scorecard per stage.
- **Acceptance criteria:** Blank reference fields never count as mismatches, proven by tests; old and new sets are reported separately; an unattended run cannot write evaluation records or activate a version; the baseline is recorded with counts and intervals.
- **Verification:** Hand-calculated metric cases; hashes of existing references before and after.
- **Excluded:** Changing existing human decisions; automatic adjudication.

### Phase 5: Second source (M)

- **Objective:** Remove the dependence on one Reddit archive.
- **Scope:** One adapter, namespaced item ids, source-aware independence counts. Hacker News is the leading candidate because it has a public [search API](https://hn.algolia.com/api). It leans towards developers, so it complements Reddit rather than replacing it.
- **Dependencies:** Phase 1 and D4. **Do this before Phase 2 if Arctic Shift is not working reliably when Phase 1 ends.** Later triggers: 7 days without service, or a sharp drop in new data.
- **Outputs:** Opportunities with evidence from two platforms.
- **Acceptance criteria:** The same pipeline works without source-specific branches outside the adapter; existing ids and links still resolve; the source's terms are recorded.
- **Verification:** Contract tests with stored responses, and one mixed run.
- **Excluded:** Generic plug-in system, X/Twitter, login-based scraping.

### Phase 6: Assisted improvement (M)

- **Objective:** Turn feedback into tested proposals.
- **Scope:** Pattern report, single-change proposals, comparison of old and new versions, approval, rollback.
- **Dependencies:** Phase 4 and at least 30 recorded decisions.
- **Outputs:** A proposal list with evidence.
- **Acceptance criteria:** One proposal completes the full cycle; a deliberately harmful prompt is rejected by the test; rollback restores earlier behaviour.
- **Verification:** The harmful-prompt test and an audit of version history.
- **Excluded:** Automatic promotion, automated prompt search, fine-tuning.

### 14.7 Order

```
0 -> 1 -> 2 -> 3
          2 -> 4 -> 6
     1 -> 5   (before 2 if the archive is still unreliable)
```

### 14.8 Relation to Research Quality v1

| v1 change | Here |
|---|---|
| C2 sampling | Collection and triage selection, Phases 1–2 |
| C3 context, C4 deep pass | Triage and extraction input, Phase 1 |
| C5 provenance and confidence | `llm_calls`, `config_versions`, confidence bands |
| C6 taxonomy v2 | Superseded for this purpose by `product_signal`; `devtool_signal` is untouched |
| C7 independence and counter-evidence | Gates and signals |
| C8 term noise, C9 coverage | Optional; the coverage summary appears in the report |
| C10 spot checks | Phase 4 feedback |

---

## 15. Risks, trade-offs and unresolved decisions

### 15.1 Risks

| Risk | Likelihood | Impact | Response |
|---|---|---|---|
| Arctic Shift stops or thins out | Happening today, cause and duration unknown; high in 2027 | High | Second source before Phase 2 if it persists; stored data stays usable |
| Few opportunities pass the gates | High at first | Medium | Report near misses; widen sources, not gates |
| Discussion data misrepresents real demand | Certain to some degree | High | Confidence cap; every report names the cheapest real test |
| Headless use becomes separately billed or limited | Medium | Medium | Interface makes the API a small change |
| Runs consume your interactive quota | Medium | Medium | Budgets, quota waiting, schedule at quiet times |
| Wrong merges inflate demand | Medium | High | Keep separate when unsure; measured false merges |
| Confident but wrong model text | High | High | Quote check, statement classes, skeptic, human decision |
| Too little feedback to learn | High | Medium | One-click reasons; Phase 6 waits for 30 decisions |
| Over-building | Medium | High | Stop rule: if Phase 2 reports are not useful, fix quality before Phase 3 |

### 15.2 Trade-offs accepted

- SQLite and one machine: simple and local, but no runs while the computer is off.
- Strict gates: fewer opportunities, more trust.
- Splitting when unsure: demand may be understated.
- FTS before embeddings: some matches missed, measured in Phase 4.
- Sequential stages within a round: slower, easy to resume.

### 15.3 Decisions needed

| # | Decision | Options | Recommendation |
|---|---|---|---|
| D1 | How the runner calls Claude | – | **Decided 2026-12-23:** headless on the plan, behind a provider-independent interface. Fallback: API key using the monthly credits in the plan |
| **D2** | Budget per run and per month | – | $15 at list price per run for Phase 1; monthly limit before Phase 3 |
| **D3** | Evidence gate | Strict (3 threads, 5 authors, 2 communities or weeks) · looser | **Strict**; weaker ones are listed as near misses |
| **D4** | Second source and timing | After Phase 4 · straight after Phase 1 · only if the archive fails | **Straight after Phase 1 if the archive is still unreliable then**, otherwise after Phase 4 |
| **D5** | Text of removed posts | Keep privately, never quote · delete · keep as is | **Keep privately, never quote** at minimum; deletion is the more cautious choice and needs your explicit approval |
| D6 | The 20 holdout items | Leave · finish under the broad scope | **Leave** |
| D7 | What counts as success | – | **Decided 2026-12-23:** revenue. Near-zero maintenance is a hard limit, not an alternative goal. Gates: PHASE0-RESULTS.md, section 7 |

---

## 16. Acceptance criteria and final review

### 16.1 Acceptance summary

| Phase | Done when |
|---|---|
| 0 | Headless call is proven isolated, valid and measured |
| 1 | Unattended run from objective to report; survives a kill in every stage; delivers 0 rather than padding |
| 2 | Every statement is supported; the main competitor is found in 9 of 10 known cases |
| 3 | Four scheduled runs in a row without repair |
| 4 | Baseline scorecard with your labels; blanks handled correctly |
| 5 | One mixed-source run with no special cases outside the adapter |
| 6 | One improvement promoted, one harmful change blocked, one rollback |

**The overall test:** after four scheduled runs, did you act on at least one opportunity you would not have found yourself, and did you trust its evidence when you checked it? If not, the engine is not finished, whatever the metrics say.

### 16.2 Challenging this design

| Question | Honest answer |
|---|---|
| **Can it run unattended?** | Yes after Phase 3, while the computer is on and quota is available. It pauses rather than fails when either is missing. Truly always-on operation would need a hosted machine, which is excluded. |
| **Can it recover from partial failures?** | Yes. Each item commits alone, and at most the active calls are repeated. A bug that produces valid but wrong output is not caught by recovery, only by evaluation. |
| **Can it avoid duplicate research?** | For posts, yes, by coverage and input hash. For opportunities, mostly: it depends on clustering, which will miss some differently worded duplicates. |
| **Can it tell repeated discussion from independent demand?** | Partly. Distinct threads, authors, communities and weeks are strong improvements. It cannot detect one person using several accounts, coordinated promotion, or a trend copied between communities. |
| **Can it avoid padding to N?** | Yes, by construction. Gates are code, the runner cannot change them, and stopping short is a normal result. |
| **Can it prove why something was recommended?** | It can show the full chain from recommendation to quote, version and rule. It proves the reasoning is traceable, not that the opportunity will succeed. |
| **Can it improve without corrupting its baseline?** | Yes against accidents: separate tables, human-only promotion, holdout outside the main database. Repeated testing still wears a holdout out, so it must be refreshed. |
| **Is it economical at higher volume?** | Research is capped, so cost grows mainly with triage and extraction. The $23 estimate is unmeasured; Phase 0 must confirm it before anything else is built. |
| **What was removed as unnecessary?** | See below. |

### 16.3 Removed during review

- **Leases and worker heartbeats:** a single runner with a file lock does not need them. The heartbeat remains only for display.
- **A planning agent that chooses stages:** the stages are fixed.
- **Embeddings and a vector database:** no measured need.
- **A numeric opportunity score:** it suggested precision the data cannot support.
- **A panel of several model judges:** they share biases and multiply cost. One skeptic is enough to start.
- **A generic source plug-in framework:** one second adapter will show what is actually common.
- **Migrating or rewriting `ideas`, findings and classifications:** they stay as they are.
- **Automatic prompt optimisation:** not enough data.

### 16.4 What this plan does not verify

- The headless invocation has not been run.
- Token counts, costs, sizes and all target values are estimates.
- Gate values are judgement, checked only against 12 existing ideas.
- Reddit's own terms and announcements were not readable from this environment; the statements about them rest on secondary sources.
- Archive status comes from our own logs and two probes: mostly successful on 19 December, and failing on every attempt on 23 December. Whether it recovers is unknown.
