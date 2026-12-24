# Reassessment plan: three rejected opportunities

**Status: not executed. Skipped on 2026-12-24 by a ChatGPT ruling (DR-002) made on the owner's behalf.** The three rejections stand, marked **unverified**. Written 2026-12-24, revised the same day to a staged method after an outside review.
Scope: spreadsheet comparison (5), net profit after fees and shipping (6), sold items still listed elsewhere (8).
Stored ratings, outcomes, reports, database, prompts, scoring code and baselines stay unchanged throughout.

## 1. What the inspection found

### 1.1 The most that can change

A shortlist needs at least 3 threads, 5 first-hand authors and 2 communities or weeks (`engine/outcome.py`).

| Problem | Authors | Threads | Meets the gate? |
|---|---|---|---|
| Spreadsheet | 4 | 4 | No |
| Net profit | 3 | 3 | No |
| Sold items | 4 | 2 | No |

**The best possible result for all three is RESEARCH FURTHER.** Reassessment can only keep REJECT or lift it to RESEARCH FURTHER.
No new collection is in this plan.

### 1.2 Evidence status

| | Spreadsheet | Net profit | Sold items |
|---|---|---|---|
| Corrected by the owner | E1, E8, E16 | E1, E13, E14 | E1, E7 |
| Inconclusive (page refused) | E3, E5, E6 | none | none |
| Not supported, **not adjudicated** | E2, E7, E9, E14 | E2, E11 | E10, E11, E15, E16 |
| Passed the automated check, **not read by the owner** | E10, E11, E12, E13, E15 | E3, E5, E6, E7, E8, E9, E12 | E2, E3, E5, E8 |

- 5-E2 is a factual error that bears on spreadsheet monetization: the EUR 49 price is per year.
- "Passed" means a model checker accepted it. It is not owner verification, and the checker has erred at least once.
- Corrected wording exists only in the decision record. The engine's dossiers still hold the original text.

### 1.3 Statements

Labels are `human_reviewed_with_model_suggestions`, not blind ground truth.

| Problem | Labelled as stating the problem | Not, or unsure |
|---|---|---|
| Spreadsheet | S1, S2, S3, S4 | none |
| Net profit | S2 only | S1 unsure, S3 no |
| Sold items | S1, S2, S3, S6 | S4 no (rejects it), S5 no (neither) |

This was not visible in the 12-claim review. It bears on problem demand, mostly for net profit, where one of three statements is confirmed.
Problem demand can reject (as one of two weak ratings), so these need a re-read.

### 1.4 Rating instability (original, then three repeats, same evidence)

| Problem | Unstable rating | Outcomes |
|---|---|---|
| Spreadsheet | distribution: weak, moderate, weak, weak. monetization: moderate, moderate, moderate, weak | REJECT, FURTHER, REJECT, REJECT |
| Net profit | none among the market ratings | REJECT ×4 |
| Sold items | differentiation: weak, weak, moderate, moderate | REJECT, REJECT, FURTHER, FURTHER |

The product concept is rewritten on each run, so repeats may rate slightly different products. Stability is not correctness: sold-items
monetization was weak four times on a source that does not establish its price conclusion.

### 1.5 Are the rejection criteria still satisfied?

The rule: REJECT if two or more of problem demand, differentiation, distribution and monetization are weak (also: high maintenance, not
buildable, prohibited; none of these applied). Each of the three rejections rests on exactly two weak ratings.
**For none of the three can this be confirmed or refuted on verified evidence today.**

| Problem | Weak rating | Support left | Current reading (not a re-rating) |
|---|---|---|---|
| Spreadsheet | differentiation | corrected E1, E8; unread E11, E12, E13 | Open |
| | distribution | unread E12, a free tool's page | No verified claim about a channel. Doubtful |
| Net profit | distribution | corrected E13, E14; unread E6 (a price) | Doubtful |
| | monetization | unread E3, E6, E8, E9 | Open. Corrected E1 weakens "free tools cover most functions" |
| Sold items | differentiation | corrected E1; unread E3, E5 | Open, and unstable on the original evidence |
| | monetization | corrected E7; statements S2, S4 | Doubtful. S4 (a manual routine works) may count against |

## 2. Evidence required for each rating

This reads the engine's existing rubric more strictly. It adds no scoring rule. Each dimension has its own bar. A rating other than unknown
needs at least one item that the owner has verified or corrected, whose own text bears on it.

| Rating | `weak` needs | Not enough for `weak` | `moderate` or `strong` needs |
|---|---|---|---|
| Problem demand | Verified statements show the problem is rare, costless or already solved for these people | Few statements | Independent first-hand statements confirmed on re-read |
| Differentiation | A verified product, usable by the same customer, that does the concept's core job. List the job and tick it off | A competitor merely exists (owner, 5-E1) | A named gap that verified competitors do not cover |
| Distribution | Verified evidence that a route is closed, crowded or unaffordable | One tool or forum page; a price; an unsaved search summary | A named route with its rules or cost checked |
| Monetization | A verified price for a comparable scope leaving no room, or evidence that buyers refuse or free options satisfy | The price of a broader suite as a ceiling (owner, 8-E7) | A verified price anchor and a stated model |
| Commercial intent (cannot reject) | Refusal, or free options satisfying | No payment mentioned | Public prices for comparable products, or stated payment |

## 3. Missing or inconclusive evidence

- **Inconclusive:** removed from the dossier. Counts neither for nor against. Listed beside the rating as a gap.
- **Corrected:** the owner's wording replaces the claim. The original stays on record.
- **Not adjudicated:** adjudicated before it is used or dropped. Items a stage never needs stay unadjudicated and are listed as such.
- **Not checked because a stage stopped early:** listed as not checked. It is neither verified nor excluded.
- **Nothing verified left behind a rating:** `unknown`, never `weak`.
- **Statements labelled no or unsure:** recommended: not counted towards demand; a rejecting statement counts against. Engine counts stay unchanged.
- **"Searched for, not found" and "existing products solve this":** model summaries of the research step. Check each against the corrected
  facts; strike what relied on excluded evidence. Absence from a search is not absence.
- **Refused pages:** not bypassed. The owner may open them in a browser, but only if the result could change an outcome.

## 4. Method: one opportunity at a time

Order: spreadsheet, net profit, sold items. Spreadsheet goes first because one of its weak ratings (distribution) has no verified claim about
a channel, so it is the most likely to change.

| Stage | Who | What | Then |
|---|---|---|---|
| 0 | Claude | Record checksums of inputs. Build the evidence register | No judgements |
| 1 | **Owner** | Verify the items behind the two weak ratings; rate both against section 2, with a one-line reason and the items used | Both still weak: **REJECT stands, stop** |
| 2 | **Owner** | Only if a weak rating fails: verify the stage 2 items and rate everything else that can reject | Fewer than two weak, not prohibited, maintenance and buildability unchanged: **RESEARCH FURTHER**. Otherwise REJECT |
| 3 | Claude | Diagnostic: re-rate the corrected dossier 3 times with unchanged prompts, model and code, on a copy | Differences shown to the owner |
| 4 | **Owner** | State the final status and reason | Decision record |

**The owner's ratings decide.** Model runs are a diagnostic, not votes: they share one model and prompt, so their agreement is not
independent confirmation. A difference from the owner is shown with its reason, and the owner may re-check before deciding. This replaces the
existing "all 3 runs must agree" stability rule for this reassessment only.

- Owner ratings for an opportunity are recorded before its model results are shown.
- A run whose product concept targets a different job or customer is flagged; it is not silently rerun.
- Stage 3 costs about $0.17 per opportunity at list price on the subscription (6 calls), no API spend.

Outputs go to `data/phase1.5/reassessment/` and a report beside this plan. Nothing is written to the database.

## 5. What gets checked

Claims are read on the stored page, one at a time or as a table, as you prefer. "New" means passed the automated check and never owner-read;
"open" means not supported and not yet adjudicated.

| Opportunity | Stage 1: behind the weak ratings | Stage 2: only if a weak rating fails |
|---|---|---|
| Spreadsheet | new: E11, E12, E13 | open: E2, E7, E9, E14 |
| Net profit | new: E3, E6, E8, E9 | open: E2, E11. statements: S1, S3 |
| Sold items | new: E3, E5. statements: S2, S4 | open: E10, E11, E15, E16. statements: S5 |
| **Items** | **11** | **13** |

**Between 11 and 24 items**, against 23 required before. Claims that only support a moderate rating and already passed the automated check
are not read: they cannot turn a rating weak enough to reject without other verified evidence, and they matter only for a later shortlist.

No status changes unless: every item of each stage reached is resolved; each weak rating names verified support or becomes unknown; owner
ratings are recorded before model results are shown; and the owner states the decision.

## 6. Limits

- The evidence is small and one-time. Reassessment tests the old conclusions; it does not add demand evidence.
- With no new collection, a lift to RESEARCH FURTHER changes the label and nothing else until collection is approved. Skipping the
  reassessment and keeping the rejections marked unverified is a reasonable alternative.
- Stopping early leaves items unchecked. A confirmed REJECT says the two weak ratings hold, not that the rest of the dossier is correct.
- Pages were read on 2026-12-24, not necessarily as the run saw them.
- The owner has seen the original ratings, so owner rating is not blind to them.

## 7. Decisions needed

1. Approve the plan, change it, or skip the reassessment.
2. Let the owner's ratings decide, with model runs as diagnostic only (recommended), or also require model agreement to confirm REJECT.
3. Exclude statements labelled no or unsure from demand (recommended), or keep the engine's treatment.
4. Run stage 3 (recommended), or decide on owner ratings alone.

Not included: Phase 2, new collection or search, new sources, changes to prompts, scoring, thresholds, database or baselines, commit or push.
