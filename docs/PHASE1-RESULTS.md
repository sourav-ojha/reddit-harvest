# Phase 1 results

2026-12-24. Scope and criteria: [PHASE1-MILESTONES](PHASE1-MILESTONES.md).

**The engine works end to end. It has not found a product worth building yet.** Two live runs shortlisted nothing. The main cause outside the engine is data: both public archives were failing, so the runs used stored posts, almost all without comments.

## Live runs

| | Run 1 | Run 2 |
|---|---|---|
| Posts screened | 520 | 1,000 (520 screened again) |
| Posts read closely | 110 | 400 |
| Statements with exact quotes | 194 | 585 |
| Distinct problems | 23 | 57 |
| Researched on the web | 1 | 8 |
| SHORTLIST / RESEARCH FURTHER / REJECT | 0 / 1 / 0 | 0 / 4 / 4 |
| Time | 4.6 min | 9.0 min |
| Model calls, failed | 58, 0 | 139, 0 |
| List-price equivalent | $3.79 | $8.33 |
| 5-hour window | 27% → 31% | 31% → 39% |

Run 2 followed run 1 because a cap of 110 posts had cut 225 relevant posts in half. Only reading caps were raised; evidence rules, outcome rules and the $15 limit stayed the same.

Window shares include any other use at the same time. The weekly window went from 82% to 83% over the test on a copy and run 1, then reset during run 2. Nothing was billed: dollar figures are what the tokens would cost on the paid API.

## Cost by stage (run 2)

| Stage | Calls | Input tokens | Output tokens | List-price equivalent |
|---|---|---|---|---|
| triage | 24 | 174,183 | 32,217 | $1.83 |
| extract | 82 | 289,429 | 97,376 | $3.38 |
| cluster | 1 | 25,023 | 6,918 | $0.33 |
| verify | 8 | 15,050 | 4,835 | $0.16 |
| research | 8 | 975,302 | 107,750 | $1.79 |
| evaluate | 8 | 45,357 | 16,054 | $0.53 |
| skeptic | 8 | 32,438 | 4,217 | $0.30 |

26 further triage batches and 6 extraction units were taken from run 1 without a call.

## Against the acceptance criteria

| # | Result | Evidence |
|---|---|---|
| M0 Date-dependent tests | Met | Only those two tests changed, plus an import they no longer need |
| M1 Migration | Met | Every row of every earlier table identical, on a copy and on the live database |
| M2 Budget | Met | Reservation tests, also with parallel callers; no live run came near its limit |
| M3 Runner | Met in tests | Resume, retry, cancel, quota pause, login pause and blocking are tested with a scripted model; only resume also happened with real calls |
| M4 Collect to verify | Partly shown live | All 779 stored quotes match their source text; no evaluation post was used; archive failure was visible and not fatal. **Successful collection inside a run has not been seen**, because the archives were down |
| M5 Research to report | Met | Rules tested; an empty shortlist was reported as such |
| M6 Kill tests | Met | SIGKILL in all seven model stages with a scripted model; once with real calls: 4 active calls repeated, no duplicates |
| M7 Real run | Met | Copy first, then live; human labels, evaluation data, projects, ideas and findings unchanged |
| M8 Report | Met | This document |

Tests: 253 pass. Eight deliberate faults in budget, quote, link, evaluation-isolation and outcome code were each caught by a test.

## Changes made because of real output

- The evaluator designed a product for other customers than the ones quoted. It now has to stay with the quoted customers and their platforms.
- It rated a dimension `weak` when something had only not been checked. That is now `unknown`, which does not count towards a rejection. Re-rating three of the four test opportunities changed one from REJECT to RESEARCH FURTHER; the fourth call failed and passed on repeats.
- Reading caps were raised, see above.

## Known limitations

1. **Data is the bottleneck.** Posts cover mostly one to three weeks. Of the 225 relevant posts in run 1, 10 had comments. Most problems therefore have too few independent authors.
2. **Ratings vary between calls.** Asked three times, the model gave one distribution rating as `unknown` once and `moderate` twice. Treat one REJECT near the boundary as a hint. Some `weak` ratings in run 2 still mention unchecked points.
3. **Links are checked, excerpts are not.** Code confirms that a page was opened or appeared in search results, not that the excerpt is on it. Check prices before relying on them.
4. **Runs do not know each other.** The same problem can appear in several runs, and its evidence is not added up.
5. **A killed call is charged at its maximum.** In the real kill test, four lost calls were booked at $1.23 although comparable calls cost about $0.03 each. This is deliberate, but repeated kills use up a run's limit.
6. **A limit below about $7.70 is refused**, because at least one stage could not start any call.
7. **Sign-in expires.** A run then pauses and says so; it cannot renew the sign-in.
8. Grouping has no measured accuracy. Verification removes wrong members, but nothing yet detects one problem split into two groups.

## Not started

Scheduling, self-improvement, dashboard changes, new sources and automatic product decisions.
