# Phase 1 milestones

Approved with conditions on 2026-12-23. Builds on [PLAN-v4](PLAN-v4-autonomous-research-engine.md) and [PHASE0-RESULTS](PHASE0-RESULTS.md); where they differ, this document wins.

**Result:** one command, started by hand, goes from an objective to a ranked report of at most 5 shortlisted product opportunities, survives being killed, and cannot spend past its limit.

## Pipeline

| Stage | Work | Who decides |
|---|---|---|
| collect | Fill gaps from the archives, one request at a time; continue on stored posts if they fail | Code |
| triage | Label posts in batches of 20 | Model |
| deepen | Fetch comments for the best posts | Code |
| extract | Problem statements with an exact quote | Model; code checks each quote |
| cluster | Group statements about the same problem | Model; code checks the grouping |
| verify | Remove statements that do not belong; write a neutral research brief | Model; code recounts evidence |
| research | Competitors, prices, channels, blockers from the web | Model with search only; code checks that each link was really seen |
| evaluate | Rate six dimensions | Model |
| skeptic | Argue against the opportunity | Model |
| report | Outcome, ranking, Markdown | Code only |

## Outcomes

Six separate dimensions: problem demand, commercial intent, differentiation, distribution, monetization, maintenance. Each is `strong`, `moderate`, `weak` or `unknown`, with a reason and references. Code derives the outcome:

- **REJECT**: maintenance is high; or one person cannot build it; or law or platform rules prohibit its core function; or at least two of demand, differentiation, distribution and monetization are `weak`. **Commercial intent never causes a rejection.**
- **SHORTLIST**: enough independent evidence (3 threads, 5 first-hand authors, 2 communities or weeks); all five market dimensions at least `moderate`; maintenance near zero or low; a price found on the web for a comparable product or stated payment; no fatal objection left open.
- **RESEARCH FURTHER**: everything else, with a list of what is missing.

Problems with too little evidence to investigate get no outcome. They are listed as a count with the closest misses.

## Budget rules

- Before each call, its worst possible cost is reserved in the database. If it does not fit into both the stage limit and the run limit, the call is not started.
- After the call, the reservation is replaced by the reported cost. If the cost is unknown (killed, timed out), the full reservation is kept.
- Stage limits add up to the run limit, so an early stage cannot starve a later one.
- Dollar figures are **list-price equivalents**. Subscription usage is reported separately, as a share of the plan's windows.

## Milestones

| # | Milestone | Accepted when |
|---|---|---|
| M0 | Two date-dependent tests | Full suite passes; only the two tests change |
| M1 | Migration 007 and run storage | Applies to a copy of the live database; every earlier table is unchanged |
| M2 | Model layer and budget ledger | Parses recorded output for each status; reservations never exceed a limit, also with parallel callers; unknown cost is charged in full |
| M3 | Runner | Resume, retry with waiting time, cancel, pause on quota or login, stop on repeated failures; no completed item runs twice |
| M4 | Collect to verify | Quotes must match; authors and threads counted independently; evaluation posts excluded; archive failure is visible and not fatal |
| M5 | Research to report | Unseen links are dropped; outcome rules covered by tests, including missing payment evidence; an empty result is possible |
| M6 | Kill tests | SIGKILL in each model stage, then resume: no duplicates, at most the active calls repeated |
| M7 | Real run | Completed on a database copy, then live; usage measured; earlier data unchanged |
| M8 | Completion report | All delivery items provided |

## Not included

Scheduling, self-improvement, automatic changes to prompts or taxonomies, dashboard changes, new sources, automatic product selection or development.
