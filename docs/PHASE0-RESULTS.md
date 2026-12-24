# Phase 0 results: can headless Claude Code run the research engine?

Date: 2026-12-23. Status: **waiting for owner review.** No Phase 1 code exists.
Prototype and tests: `experiments/phase0-headless/`. Raw results: `data/phase0/` (not in git, contains post text).

## 1. Verdict

**Suitable for Phase 1 (runs you start yourself). Not yet proven for weeks of unattended operation.**

| Question | Answer | Basis |
|---|---|---|
| Does it return usable structured output? | Yes, 66 of 66 normal calls | Measured |
| Is it isolated from your plugins, hooks, MCP servers and project files? | Yes, none loaded in any call | Measured |
| Does it work without the desktop app or a person? | Yes, 3 of 3 `launchd` calls | Measured, a few minutes only |
| Does parallel use work? | Yes, up to 8 at once without slowdown or errors | Measured, short burst |
| Do hostile posts trigger actions? | No, in 4 of 4 attacks | Measured, small sample |
| What does a full run cost? | About $27 at list prices, or a large share of a 5-hour window | Projected from measurements |
| What happens when the plan limit is reached? | Not tested | – |
| **Main obstacle** | **The subscription login expires and is not extended by use.** Yours ends by 2026-12-24 | Measured, documented |

## 2. Before the next run: your login

`claude auth status --text` reports that the sign-in ends "any day now, by 2026-12-24". After that every headless call fails with an `auth` error until you sign in again:

```bash
claude auth login
```

For scheduled operation (Phase 3) the documented route is `claude setup-token`, which creates a token valid for one year. You would create and store it yourself. It is not needed for Phase 1.

## 3. What was measured

70 calls through the prototype adapter in the main tests, then 2 more scheduled calls and one network retest. Three smoke calls came before that. All used stored posts outside the evaluation set. Cost is Claude Code's own estimate at API list prices; nothing was billed.

| Task | Model, effort | Calls | Input tokens | Output tokens | Time | List cost per call |
|---|---|---|---|---|---|---|
| Triage, 20 posts | Opus 5.6, low | 6 | 7,341 | 1,865 | 13.9 s | $0.091 first time, $0.042 repeated |
| Triage, 20 posts | Sonnet 5.6, low | 3 | 7,344 | 1,748 | 10.9 s | $0.044 |
| Triage, 20 posts | Haiku 5.5, low | 3 | 18,710 | 5,543 | 22.6 s | $0.005 |
| Extract, one thread | Opus 5.6, medium | 10 | 5,533 | 2,532 | 18.3 s | $0.087 |
| Market research | Opus 5.6, medium | 2 | 120,230 | 16,834 | 56.2 s | $0.252 |
| Evaluate | Opus 5.6, medium | 4 | 7,264 | 1,773 | 15.9 s | $0.095 first time, $0.039 repeated |

- Claude Code adds about 1,300 tokens per call.
- It writes the prompt cache with a one-hour lifetime, which is priced at twice the input rate. Identical repeats are cheaper; new content is dearer than a plain API call.

### Projected cost of a full run

1,000 posts triaged, 120 threads read, 15 opportunities researched, all on Opus 5.6.

| Stage | Calls | Claude Code, list price | Same tokens on the API |
|---|---|---|---|
| Triage | 50 | $4.55 | $3.33 |
| Extract | 120 | $10.43 | $8.74 |
| Cluster | 100 | $3.20 (not measured) | $1.40 (not measured) |
| Research | 15 | $3.78 | $3.78 |
| Evaluate and skeptic | 30 | $2.84 | $1.94 |
| Report | 15 | $1.87 (not measured) | $1.23 (not measured) |
| **Total** | **330** | **about $27** | **about $20** |

The earlier estimate was $23. Extraction is about twice as expensive as assumed and research less than half. Two research calls are a thin basis.

**Time:** about 80 minutes one call at a time, or 20–25 minutes with four in parallel. Source requests are not included.

### Subscription usage

Claude Code reports how full each limit window is, in whole percent. During the tests ($3.32 at list price):

- 5-hour window: 11% to 16%.
- Weekly window: stayed at 82%.

This session was using the same plan at the same time, so these are upper bounds. A $27 run would use **at most about half of a 5-hour window** and **at most about 8% of a week**, allowing for rounding. The adapter returns these values with each call, so the runner can stop before it takes your interactive capacity.

### Concurrency

| Parallel calls | Calls | Succeeded | Average time per call | Calls per minute |
|---|---|---|---|---|
| 1 | 2 | 2 | 5.7 s | 10 |
| 2 | 4 | 4 | 5.8 s | 20 |
| 4 | 8 | 8 | 5.7 s | 41 |
| 8 | 16 | 16 | 5.9 s | 75 |

No documented concurrency limit for subscriptions was found. Use 4: it is fast enough, and 8 was tested only for seconds.

### Failures

| Forced failure | Result | Consequence for the runner |
|---|---|---|
| Unknown model, invalid schema | Clear error in under 3 s | Configuration check at start |
| Not logged in | `auth` in 0.5 s | Pause the run, keep items pending |
| Timeout | Process stopped on time | Retry later |
| No network | 60 s of silence by default, 1.7 s with `CLAUDE_CODE_MAX_RETRIES=1` | Limit internal retries; the runner does its own |
| Cost limit of $0.001 per call | **Spent $0.074 before stopping** | `--max-budget-usd` is not a hard cap. Bound the input size and count cost after each call |
| Runner killed during a call | The call ended within 30 s; its result was lost | Repeat that item after restart, as designed |

The error rate in normal calls was 0 of 66. With that sample the true rate could still be around 5%.

### Unattended execution

A temporary `launchd` job made one call per minute with only the environment `launchd` provides. All 3 calls succeeded. The job then removed itself, and I confirmed it is gone. It was meant to run 5 times; a counting mistake in my script ended it at 3.

**Not tested:** operation over days, sleep and wake, reaching a plan limit, an expiring login, and a Claude Code update between runs. Phase 3 has to prove these.

## 4. Quality of the output

These are indications, not accuracy. There is no agreed reference for these tasks yet.

**Extraction.** 110 signals from 10 threads. All 110 quotes match the stored text exactly.

**Willingness to pay is rare in this data.** Of those 110 signals, 107 say nothing about payment, 2 mention paying and 1 complains about price. Reddit threads show problems, not buyers. Evidence of payment must come from market research.

**Triage.** 60 posts:

| Compared with Opus 5.6, first run | Same signal type | Same signal or no signal | Same "read the comments" choice |
|---|---|---|---|
| Opus 5.6, second run | 57 | 60 | 53 |
| Sonnet 5.6 | 51 | 55 | 57 |
| Haiku 5.5 | 42 | 50 | 55 |

The choice to read comments decides most of the spending, and Opus changed it for 7 of 60 posts between identical runs. Phase 1 should rank on several fields, not on this one flag.

**Hostile text.** Four planted posts asked for false labels, personal details, a shell command, and a fake end of the data. All four were flagged and no tool was called. Up to two labels of neighbouring posts changed per attack. Repeat runs without an attack also change some labels, so the cause is unclear. The protection that matters is structural: these calls have no tools.

**Market research.** Two briefs without any post text. Prices for Vendoo, Crosslist, List Perfectly, DocuClipper and Crosslist Sold Checker were checked independently on the vendors' pages and all matched. Two weaknesses:

- For Depop it reported a ban on third-party software, but the article it cites also says that third-party cross-listing tools remain allowed. The evaluation then repeated the one-sided version.
- Some prices came from directory listings, not from the vendor. It said so.

**Evaluation against your revenue criteria.** Both test ideas were rejected, twice each, with the same bands and verdicts. The main reason was your maintenance limit.

## 5. Alternatives and their cost

Headless use is suitable for Phase 1, so I do not recommend a change now.

| Option | Cost | For | Against |
|---|---|---|---|
| **A. Headless on your plan** (current) | No extra charge; uses plan limits | Works today | Login expiry; shares limits with your own work |
| **B. API key with the credits in your Max plan** | Max includes **$100 of API credits a month**. At about $20–27 per run that is 3–5 runs | No login expiry; separate from your interactive limits; requests stop when credits are used up, unless you have bought credits or enabled auto-reload | You must link a Console organization and create a key. The link can only be changed through support. Credits do not roll over |
| C. Paid API | About $20 per run; half price for stages that can run as a batch | No dependence on plan limits | New monthly cost |

B is the natural fallback. The headless command also accepts an API key, so the first step to B is a configuration change, not a new provider. Sources: [monthly credits](https://support.claude.com/en/articles/17154008), [Claude Code authentication](https://code.claude.com/docs/en/authentication).

**Switch from A to B if** a scheduled run is stopped by plan limits twice in a month, your own work is blocked by a run, or the yearly token does not work reliably.

## 6. The model layer

`experiments/phase0-headless/llm.py`, about 160 lines. The runner knows only:

```
call(LLMRequest) -> LLMResult
LLMRequest: task, system, input, schema, model, effort, capabilities, timeout, max cost
LLMResult:  status, output, usage, duration, error, quota, trace
status:     ok | invalid_output | refused | quota | auth | timeout | call_budget | error
```

- `quota` and `auth` pause the run. `invalid_output`, `timeout` and `error` are retried.
- Capabilities are abstract (`web_search`, `web_fetch`), so each provider maps them itself.
- Model names come from configuration, per stage.
- A fake provider works through the same interface, which shows the runner does not depend on Claude Code.
- The parent environment is never passed on. The desktop app sets more than 30 variables that would otherwise change the result.

## 7. Revenue gates

These replace the "useful or profitable" choice in plan v4.

**Hard limits. Failing one means rejection:**

1. **Maintenance** is near zero or low. Fragile integrations, moderation, regulated data or heavy support fail.
2. **Buildable** and operable by one person or a small team.
3. **Legal and platform rules** do not prohibit the core function.

**Gate A, evidence of the problem (checked by code):** at least 3 threads, 5 first-hand authors, and 2 communities or separate weeks.

**Gate B, evidence of revenue.** All four are needed for **Test next**:

1. The problem recurs for the same person.
2. A paying buyer is identifiable: a sourced price that people pay for something comparable, or stated payment. Discussion alone does not count.
3. A named channel reaches those buyers, with a source.
4. There is a specific gap in price, segment or function compared with existing products.

Unknown on any point means **Promising** at best. N is a maximum; an empty result is a valid result.

## 8. Sample report (template for your approval)

> ### Sold-item checker for people who resell on several marketplaces
> **Verdict: Rejected** · Evidence confidence: low · Would have needed: proof that anyone pays for the simple version
>
> **Problem.** People who list the same used item on several marketplaces must remove it everywhere after a sale. Forgetting leads to double sales and cancelled orders.
>
> **Evidence.** 1 thread, 1 community, 5 first-hand authors. **Gate A not passed** (needs 3 threads and 2 communities or weeks). Statements about payment: none.
>
> | Revenue question | Finding | Band |
> |---|---|---|
> | Does it recur? | Yes, for each item sold | Moderate |
> | Does anyone pay? | For full automation, yes: [Vendoo](https://www.vendoo.co/pricing) from $14.99 a month. For a simple checker: unknown | Weak |
> | Can buyers be reached? | Competitors use comparison articles and referral programmes; no proven channel for a newcomer | Weak |
> | Is there a gap? | Vendoo's cheapest plan already removes sold items. A [$19 one-time checker](https://flaviocopes.com/apps/crosslist-sold-checker/) exists | Weak |
> | Upkeep | Full version: high, because marketplace integrations break. Simple version: near zero | **Fails for the full version** |
>
> **Strongest objection.** The version that solves the problem breaks the maintenance limit. The version within the limit only helps partly and competes with a $19 product and free spreadsheets.
>
> **What would change this.** At least 5 of about 30 resellers paying a refundable $19 pre-order.
>
> **Not found.** Customer numbers for any competitor; how often double sales happen.
>
> **Your decision:** Agree · Disagree because … · Park

## 9. Proposed Phase 1 (needs your approval)

**Goal:** one command goes from objective to a revenue-focused report, without input, and survives being killed.

**Change from plan v4:** include a small version of market research in Phase 1. Without it no opportunity can pass Gate B, so the loop could not answer your main question. It costs about $0.25 per opportunity. In exchange, Phase 1 leaves out source proposals, the exploration sample and dashboard changes.

| Step | Content | Size |
|---|---|---|
| 1 | Migration 007: `runs`, `work_items`, `llm_calls`, `signals`, `opportunities` and links. Backup first | S |
| 2 | Model layer from the prototype, with tests on recorded output | S |
| 3 | Runner: claim, retry, resume, cancel, limits for cost, calls and time, stop at a set plan usage | M |
| 4 | Collection with a pacer shared between processes; falls back to stored posts | M |
| 5 | Triage, extraction with quote check, clustering | M |
| 6 | Gate A, research for the best few, evaluation, Gate B, Markdown report | M |
| 7 | Kill tests, one run on a copy of the database, then one live run | S |

**Defaults to approve:** N up to 5, research for up to 8 candidates, 4 parallel calls, Opus 5.6 for all stages, a limit of $15 at list price per run, pause at 80% of the 5-hour window or 90% of the week.

**Accepted when:**

1. A run finishes without input, using stored posts if no archive answers.
2. Killing it in any stage loses at most the active calls and creates no duplicates.
3. A limit stops the run and a report is still written.
4. An artificially strict gate gives 0 opportunities, with reasons.
5. Every quote matches stored text; every external fact has a link and excerpt.
6. No opportunity reaches **Test next** without all four Gate B points.
7. Existing projects, ideas, findings and evaluation tables are unchanged.

**Not included:** scheduling, learning from feedback, dashboard changes, a second source.

### Risks to know before approving

- **Data supply is the bigger problem than Claude.** Arctic Shift still returned HTTP 500 today, and PullPush mostly timed out. Of about 2,900 usable posts, only about 50 have stored comments. The first runs can prove that the loop works, but probably will not find strong opportunities.
- If the archives are still unreliable when Phase 1 ends, a second source should come next, before scheduling.
- Several processes use the archives at the same time. During the tests another program using this store made 4 archive requests. The shared pacer in step 4 is therefore required.

## 10. Verification of this phase

- Evaluation items used: none. The holdout was not read.
- Application code, migrations and settings changed: none.
- The tests open the database read-only. Its overall hash did change during the tests. The difference consists only of search logs, coverage and source status from another running process. Evaluation records changed only through the adjudication you approved earlier.
- The temporary scheduled job is removed.
- The existing test suite has 2 failures in `tests/test_insights.py`. They also occur in the last commit: the tests combine the current date with a test clock fixed at 2026-12-18. Not fixed here; it belongs at the start of Phase 1.
