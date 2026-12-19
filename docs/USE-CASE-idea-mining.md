# First use case: mining Reddit for product ideas and user pain points

Status: plan only. Part of [PLAN.md](PLAN.md). Last updated 2026-12-19.

## 1. Objective

Find **real problems people complain about** that a small piece of software could solve: web app, client-side tool, browser extension, automation, micro-SaaS, micro-app.

Selection preference (the owner's):
1. **Revenue is optional.** A good idea may earn money, but it does not have to.
2. If it earns nothing, **maintenance cost must be near zero**: no server, no database, ideally static web + client-side only, or local-only / distributed via GitHub.
3. Ideas that need a backend, DB, accounts or payments are allowed only if the revenue case is clear.

This is a property of the *ideas we look for*. The harvest tool itself stays a local app (SQLite + files).

## 2. Workflow (Claude-driven, human in the loop)

```
1 Discover   Claude picks candidate subreddits + signal queries   (find_subreddits, search_posts)
2 Collect    posts stored locally, tracked as "watches"           (sync)
3 Pre-filter cheap heuristics drop noise (no LLM cost)            (code)
4 Classify   Claude labels candidates with the rubric, in batches (classify tools)
5 Deep-dive  for promising posts: fetch + read comments           (fetch_comments)
6 Cluster    group similar pain points into Idea cards            (idea tools)
7 Score      demand, feasibility, maintenance profile, revenue    (idea tools)
8 Review     owner browses Ideas board, accepts/rejects           (dashboard)
9 Validate   outside Reddit (search, competitors, trends) — manual / later
```

### 2.1 Candidate subreddits (starting list; Claude should expand per topic)
- Idea/problem hubs: r/SomebodyMakeThis, r/AppIdeas, r/Lightbulb, r/CrazyIdeas (low quality), r/Entrepreneur, r/SideProject, r/indiehackers, r/SaaS, r/microsaas, r/startups, r/buildinpublic
- Pain-rich professional/hobby communities: r/smallbusiness, r/freelance, r/Etsy, r/shopify, r/excel, r/sysadmin, r/projectmanagement, r/accounting, r/realestate, r/teachers, r/nursing, r/Parenting, r/personalfinance, r/ADHD, r/productivity, r/selfhosted, r/Automate, r/googlesheets, r/Notion, r/ObsidianMD
- Pick by *topic*, not just this list. Discovery quality is a known weak spot (see PLAN section 5).

### 2.2 Signal phrases (run as searches scoped to a subreddit; also used by the pre-filter)
"is there a tool", "is there an app", "is there a way to automate", "I wish there was", "why is there no", "how do you manage", "I spend hours", "tedious", "manually every", "paying for … but", "alternative to", "cheaper than", "too expensive", "anyone built", "looking for software", "would pay for", "spreadsheet to track".

### 2.3 Pre-filter (code, no LLM)
Keep posts that match a signal phrase **or** have comments/score above subreddit-relative thresholds. Drop: memes, very short posts, already-classified, deleted/removed, promo/self-advertising posts. Goal: send Claude only a fraction of the volume.

## 3. Classification

### 3.1 Principle
**Claude is the classifier; the app has no LLM key.** The app stores items, a taxonomy (rubric + JSON schema), and results. Claude fetches unclassified batches over MCP, labels them, and writes results back. Cost stays inside the owner's normal Claude usage.

### 3.2 Taxonomy `pain_point_v1` (versioned; bumping the version lets us re-classify)
| Field | Values / meaning |
|---|---|
| `is_pain_point` | bool — a real, specific problem, not venting/news/meme |
| `pain_summary` | one sentence, in neutral words |
| `persona` | who has it (e.g. "Etsy seller", "sysadmin at small firm") |
| `domain` | finance, ops, education, health, dev-tools, creator, … |
| `intensity` | 1–5 (annoyance → business-critical) |
| `frequency` | one-off / occasional / recurring |
| `current_workaround` | what they do today |
| `existing_tools` | named tools/competitors mentioned |
| `wtp_signal` | none / implied / explicit (+ exact quote) |
| `solution_type` | client-side web tool, browser extension, CLI/script, automation, local app, SaaS needing backend, mobile app |
| `maintenance_profile` | **A** static + client-side only, no server/DB • **B** local-only or GitHub-distributed (script, extension, desktop) • **C** light backend / serverless, no DB • **D** needs DB + server + accounts |
| `build_effort` | days / weeks / months (solo dev) |
| `revenue_potential` | none / low / medium / high (+ model: one-time, subscription, donation, ads, none) |
| `confidence` | 0–1, and `rationale` (short) with evidence quotes |

Profiles A and B are the owner's preferred zero-maintenance classes and get a score bonus.

### 3.3 Passes
1. **Triage pass** — title + first ~800 chars, 20–30 items per batch. Output: `is_pain_point`, `pain_summary`, rough intensity, `maintenance_profile` guess. Cheap, high volume.
2. **Deep pass** — only items above a triage threshold. Reads full post + top comments (fetched on demand). Fills every field, adds counter-evidence ("a free tool already does this").
3. **Review** — owner can override any label in the dashboard (`review_status`: auto / confirmed / rejected). Overrides win and are fed back as examples in the rubric.

### 3.4 Triggering
- **By Claude** (in a session): tools below.
- **By the owner from the dashboard:** button "classify these" creates a **request** in a queue; Claude picks it up in its next session via `get_pending_requests`. No API key needed.
- Optional later: dashboard calls the Anthropic API directly (needs key, per-use cost) or launches a headless Claude Code run. Decide after using the queue for a while.

## 4. Ideas layer
- `ideas(id, title, problem_statement, personas, domain, status[new|validating|building|dropped], maintenance_profile, revenue_model, build_effort, demand_score, feasibility_score, total_score, notes_md)`
- `idea_evidence(idea_id, kind[post|comment], ref_id, quote, permalink)` — every idea links to the Reddit posts/comments that justify it.
- **Demand score** inputs: number of independent posts, upvotes, comment engagement, recurrence over time, explicit WTP quotes.
- **Penalty**: strong existing free solutions, one-off complaints, niche too small, regulated domains.
- Clustering: Claude proposes groupings from `pain_summary` + FTS neighbors; owner can merge/split on the dashboard.

## 5. Dashboard views for this use case
- **Ideas board** — ranked, filter by maintenance profile (A/B only), effort, revenue, status; each card shows evidence with links.
- **Inbox** — unclassified/triaged posts with one-click "queue for Claude", confirm/reject labels.
- **Pain-point explorer** — filter by subreddit, domain, persona, intensity, WTP; SQL console for ad-hoc.
- **Trends** — pain mentions per week by domain/cluster.
- **Sync & ops** — watches, last sync, queue, fetch log.

## 6. Cost and volume control
- Pre-filter before any LLM work; triage in batches; deep pass only on top slice.
- Per-run budgets: max items classified per session, shown to the owner.
- Classification results are stored; nothing is classified twice unless the taxonomy version changes.

## 7. Risks
- Reddit complaints are biased toward vocal users; demand there is a *signal*, not proof. Validation outside Reddit is a separate step.
- LLM labelling noise → keep rationale + quotes, allow overrides, calibrate with owner-labelled examples.
- Ideas from Reddit are public and probably already seen by others; edge comes from niche + low-maintenance packaging, not discovery alone.
- Discovery of subreddits and keyless cross-subreddit search is weak (PLAN section 5).
