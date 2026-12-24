# Phase 1.5 validation results (no-archive steps)

2026-12-24. Steps A, B, C and E of the [plan](../PHASE1.5-VALIDATION-PLAN.md). Nothing in the engine, database or existing results was changed.

| Step | State |
|---|---|
| A. Human reference labels | Exported and locked as `human_reviewed_with_model_suggestions`. **No independent reference exists** |
| B. Claim verification | Done. Owner adjudicated the 12 decision-critical failures (section 2a); 31 others not adjudicated |
| C. Rating stability | Done |
| E. Cross-run matching | Compared with reviewed suggestions; **accuracy still unknown** |

## 1. Labelling exercise

**Classification: `human_reviewed_with_model_suggestions`. It is not independent blind ground truth.**

### Method

- Sample: 138 statements (38 from the eight dossiers, 100 random), 150 pairs, 23 run 1 problems; seed 20261224.
- Planned as a blind exercise. The owner found the volume too large and asked for suggested answers to review instead.
- Suggestions came from three separate Claude agents, one per page, given only the page content: no engine labels, sample key or reports.
- Pre-filled copies of the pages started on those suggestions, with not-sure items flagged (71, 23, 3). Blank pages were not changed.
- The owner exported all three. Exact bytes are locked in `data/phase1.5/labels/` with checksums in `LOCK.json`.
- Owner's account: reviewed; suggestions correct in almost every case and deliberately left unchanged.

### What the export records show

- Complete: every item has a valid answer; page stamps match; the stored suggestions equal what the agents produced.
- **1 of 725 answers differs: S002, "real problem?", suggested yes, owner no.** Preserved as exported. That record also says the speaker
  "has" the problem, which sits awkwardly with "not a problem"; it was not corrected.
- No answer was given on a blank page first, so there is no blind subset to compare against.
- **The records cannot show which items were read.** From opening each pre-filled page to its export: statements about 2 minutes (138),
  pairs about 1 minute (150), matching about 1 minute (23). That is under 1 second per statement and per pair, against the plan's estimate of
  2 to 3 hours. This is consistent with accepting the suggestions, but does not show that each item was checked against its text.

### Limitations

- Anchoring: a filled-in answer is easier to accept than to change.
- Suggester and engine are Claude models and can share mistakes, so agreement between them looks better than real accuracy.
- The override rate (1 of 725) is **not** a measure of the suggester's accuracy.
- The exercise was also only partly blind: the owner had read the audit and run reports earlier.
- One sample, one suggester run; the suggester's own consistency was not measured.

### What can be calculated

| Measure | Status |
|---|---|
| Completion, number of overrides | Valid |
| Agreement between the engine and a second Claude pass | Valid **only under that name** |
| List of items where the two disagree | Valid, as a queue for someone to check |
| Evidence gate without the disputed statements | Sensitivity check only |
| Label precision, grouping precision, pair recall, matching accuracy | **Not measurable** from this data |
| Agreement between two independent reviewers; suggester accuracy | **Not measurable** |
| Phase 2 criteria 2 and 5 | **Cannot be passed or failed** |

### Agreement figures (engine vs reviewed suggestions)

The frozen script was run unchanged. Its output says "precision" and "recall"; here those words mean agreement only.

| Counted statements accepted | Result | Definite "no" | Rejected only for "unsure" |
|---|---|---|---|
| Random | 64 of 80 (80%) | 10 | 6 |
| From the eight dossiers | 23 of 35 (66%) | 6 | 6 |

Without the S002 change the random figure would be 65 of 80. The sampling intervals the script prints (70% to 87%, 49% to 79%) do not
include any of the bias above.

- The second pass is below the 90% target on the same statements. This is not a failed criterion, but it is a reason not to assume the
  labels are good. The 16 random and 12 dossier disagreements are the place to look.
- Evidence gate: after removing disputed statements, every one of the eight keeps the same gate result. Sold items, podcast clips and net
  profit drop to 1 author and 1 thread.
- Pairs: the second pass agreed with all 50 pairs the engine grouped, and also called 10 of 50 look-alikes it kept apart the same. Nothing
  here tests whether that agreement is right.

A real reference needs answers given without suggestions, on items not yet seen in this exercise.

## 2. Claim verification

Details and every claim: [CLAIM-VERIFICATION.md](CLAIM-VERIFICATION.md).

| Facts cited by a rating | Supported | Partly | Unsupported | Unreachable |
|---|---|---|---|---|
| All 92 | 49 | 30 | 2 | 11 |
| 27 behind a `weak` rating in a rejection | 15 | 6 | 2 | 4 |

- **Both unsupported facts are claims about search results** ("about 19 results, nearly all calculators"; "results are led by forums and how-to
  sites"). One page cannot show them. Each helped rate `distribution` weak: in the spreadsheet rejection and in the net-profit rejection.
- **Unreachable (11):** refused pages (403), bot-check pages, a closed news site, a removed store listing, one script-only page. They may be
  true; they were not shown.
- **Partly (30):** typically the passage shows the product or price, and the claim adds a conclusion the page does not state ("sets a low price
  ceiling", "so it is a paid upsell"). 11 claims rest partly on something being absent.
- **One number mismatch:** a claim that one edition's price differs between two pages of a vendor; the page read shows 99 only as the other
  edition's price.

Effect on the original ratings (not re-rated):

| Rejection | Rests on | What held |
|---|---|---|
| Spreadsheet comparison | differentiation + distribution | **Weakest.** Distribution: 1 of 3 facts supported. Differentiation: 3 of 7 supported, 2 unreachable |
| Net profit | distribution + monetization | Monetization mostly held (4 of 5). Distribution: 1 of 3 supported |
| Not received | differentiation + monetization | Mostly held (8 of 9) |
| Sold items | differentiation + monetization | Small base: monetization rests on a single fact, partly supported |

## 2a. Owner adjudication of decision-critical claims

2026-12-24. The 12 claims that were not judged supported **and** sat behind a `weak` rating in a rejection were reviewed one at a time.
**8 corrected, 4 inconclusive, none retained unchanged, none removed.**

Kinds of statement in this section:

| Kind | Meaning | Where |
|---|---|---|
| Verified fact | Text read on the stored page on 2026-12-24 (not on the day of the run) | Inside corrected wording |
| Human correction | The owner's replacement wording | `correct` rows |
| Inconclusive claim | Neither confirmed nor false; the page was not obtained | `inconclusive` rows |
| Model recommendation | The reviewer's proposal or assessment, not a decision | Marked as such |
| Owner decision | What the owner decided | The decision column and rating notes |

### Decisions

| Claim | Problem | Owner decision | What the correction or finding is |
|---|---|---|---|
| 5-E1 | Spreadsheet | corrected | Compare2excel: identifier matching, differences, diff view, CSV/PDF/Excel/HTML export, local processing, no account, EUR 49 a year. Aligned or removed rows and free preview with paid export not established. Overlap, but not enough alone for weak differentiation |
| 5-E3 | Spreadsheet | inconclusive | Sheetmatcher page refused (403); search summary not verified |
| 5-E5 | Spreadsheet | inconclusive | CompareSheets listing refused (403); features unverified |
| 5-E6 | Spreadsheet | inconclusive | Marketplace page refused (403); pricing link and country versions unverified; comparability depends on 5-E5 |
| 5-E8 | Spreadsheet | corrected | Ablebits suite is Windows-only in all listed editions; admin rights stated for Personal only; Mac exclusion is a supported inference; Excel on the web and locked-down computers unsupported. May support differentiation |
| 5-E16 | Spreadsheet | corrected | TrumpExcel has a free list-comparison tool with CSV download. Search ranking and main discovery channel not established |
| 6-E13 | Net profit | corrected | One forum thread with one reply. A possible audience location, not a validated channel; promotion permission unknown |
| 6-E14 | Net profit | corrected | Wise has a free calculator and promotes another product on the same page. Result counts, crowding, traffic and acquisition cost not established |
| 6-E1 | Net profit | corrected | 3Dsellers computes fees, net profit and break-even. Weight and dimension shipping, threshold warnings and editable rates not established (unverified, not shown absent). Not "most of the proposed function" |
| 7-E11 | Not received | inconclusive | eBay policy page served a bot check; 3-day window, evidence fields, $750 threshold and signature rule unverified |
| 8-E1 | Sold items | corrected | Crosslist autodelists across 12 marketplaces, needing a Gold or Diamond plan and linked listings; extension use needs the computer on. It does not solve every case. Manual or cash sales and computer-off use are possible differentiators, not validated demand |
| 8-E7 | Sold items | corrected | Vendoo Starter $14.99 monthly or $12.49 yearly; auto-delisting listed for six marketplaces. No price ceiling or willingness to pay established. Owner flagged monetization for reassessment |

Exact corrected wording and source excerpts: `data/phase1.5/claim_decisions.json` and `private/CLAIM-ADJUDICATION.md` (both ignored by git).
The engine's database and run report still hold the original claim text.

### Implications for the weak ratings

The implications are the reviewer's reading of the decisions, except where an owner note is cited. No rating was recalculated.

| Problem | Differentiation | Distribution | Monetization |
|---|---|---|---|
| Spreadsheet | Weaker support: 5-E1 not sufficient alone (owner), 5-E3 and 5-E5 excluded (owner), 5-E8 may argue the other way (owner). Free tools passed by the automated check remain | Support gone: 5-E6 excluded, 5-E16 removed for distribution (owner). No remaining claim shows a weak channel | Not rated weak |
| Net profit | Not rated weak | Weaker support: crowding removed (6-E14), forum limited to a possible location (6-E13). A $4.99 price point remains | Price anchors not disputed; "free tools cover most functions" goes further than corrected 6-E1 |
| Not received | eBay part unsupported (7-E11); Shopify, chargeback apps and Etsy passed the automated check | Not rated weak | No claim adjudicated |
| Sold items | Competitor evidence stands with conditions (8-E1) | Not rated weak | Price-ceiling conclusion removed; flagged for reassessment (owner) |

### Reassessment

Each rejection rests on exactly two `weak` ratings, so if either falls the rule no longer rejects. The list below was the model's
recommendation; the owner asked for it to be recorded.

| Problem | Reassessment | Original outcome (unchanged) |
|---|---|---|
| Spreadsheet comparison | **Required** | REJECT |
| Net profit after fees and shipping | **Required** | REJECT |
| Sold items still listed elsewhere | **Required** | REJECT |
| Not-received claims | No immediate reassessment required based solely on the unverified eBay tracking claim | REJECT |

"Required" does not mean the rejection is wrong. No reassessment has been run.

**Rating instability (observed, section 3).** Spreadsheet comparison was REJECT originally and FURTHER, REJECT, REJECT on repeats. Sold
items was REJECT originally and REJECT, FURTHER, FURTHER. Under the owner's rule both are unstable and count as RESEARCH FURTHER. Net profit
and not received were REJECT in all repeats. All repeats used the original evidence, so they say nothing about the corrected claims.

**Not changed:** original ratings, rejection outcomes, historical reports, engine code, scoring logic, prompts, labels and production
database records.

### Reassessment status: skipped

- **Spreadsheet comparison, net profit after fees, and sold items still listed: REJECT (unverified).** The rejections are neither confirmed nor refuted.
- **Who decided:** a ChatGPT ruling (DR-002, 2026-12-24) under the owner's standing delegation of non-critical decisions. It is not an owner adjudication and not a verification.
- **Why:** none of the three passes the author gate, so the best possible result was RESEARCH FURTHER, and nothing in the engine acts on that label without new collection.
- **Unchanged:** stored ratings, outcomes, reports, database, prompts and scoring. The method is kept in `REASSESSMENT-PLAN.md` if this is reopened.

### Remaining evidence gaps

- **31 claims not judged supported are unadjudicated:** 5 factual errors, 11 unsupported inferences, 7 pages not obtained, 8 inconclusive
  (the model's categories). All 5 factual errors are among them.
- **12 of those 31 are partly decision-critical:** they support a weak rating outside a rejection, or the prohibited-feature check.
- **The 49 claims the automated check passed** were not adjudicated; none has had independent human review in this exercise. The checker
  is known to have erred at least once.
- Pages that refused access could still be checked by hand in a browser.

## 3. Rating stability

Details: [RATING-STABILITY.md](RATING-STABILITY.md). Inputs were hash-identical to the original calls.

| Measure | 3 repeats | Original + 3 |
|---|---|---|
| Outcome unstable | 3 of 8 | 4 of 8 |
| Dimension ratings unstable (of 64) | 8 | 13 |

`differentiation` and `maintenance` moved most. `problem_demand` and `build_fit` never moved.

| Problem | Original | Repeats | Under your rule |
|---|---|---|---|
| Podcast clips | FURTHER | FURTHER ×3 | RESEARCH FURTHER |
| Carrier charges | FURTHER | REJECT, FURTHER, REJECT | unstable → RESEARCH FURTHER |
| eBay appeals | FURTHER | FURTHER ×3 | RESEARCH FURTHER |
| Handmade | FURTHER | REJECT ×3 | unstable against original → RESEARCH FURTHER, see below |
| Spreadsheet comparison | REJECT | FURTHER, REJECT, REJECT | unstable → RESEARCH FURTHER |
| Net profit | REJECT | REJECT ×3 | **stable REJECT** |
| Not received | REJECT | REJECT ×3 | **stable REJECT** |
| Sold items | REJECT | REJECT, FURTHER, FURTHER | unstable → RESEARCH FURTHER |

**Only two of the four rejections are stable.** Neither becomes a shortlist: all eight stay below that bar.

**Important finding: the rating call also invents the product it rates.** For the handmade problem, the original call rated a *human-vetted
directory*; all three repeats rated a *browser extension* and rejected it. So 3 of 3 REJECT is a verdict on the extension, not on the
directory. The other seven kept roughly the same concept. This agrees with the earlier validation, which judged the extension weaker.
It does not tell us the directory is good.

The objection step ran with each repeat on the original concept; it raised no fatal objection, so it did not affect any outcome.

## 4. Cross-run matching

**Accuracy not measured.** Against the reviewed suggestions (none of the 23 was changed):

| Method | Agreed | Disputed |
|---|---|---|
| Shared statement (code) | 19 | 0 |
| Shared post (code) | 1 | 6 |
| Model proposal | 0 | 1 |

No match in the suggestions was missed by the approach. The 7 disputed merges are pairs of neighbouring problems (vendor prices, price
calculation and tax reserve, slow spreadsheet refreshes, bot orders); 6 come from the shared-post rule, which is worth checking by hand.
Shared-statement agreement is expected, since the evidence is nearly identical, and is not proof the rule is right.

The runs shared 110 posts and 150 of 194 statements. 16 of the 20 matches in the suggestions have no new thread in run 2: the same evidence
read twice, **not** independent confirmation.

Earlier dropped ideas and validation documents that match these problems: [EARLIER-WORK.md](EARLIER-WORK.md). Three problems correspond to
ideas you had already dropped.

## 5. Limitations

- No independent human judgement. Claim verdicts and labelling suggestions come from the same model family as the engine; see section 1.
- Each claim was judged once (twice if not supported at first). The checker's own error rate is unknown.
- The second claim pass and the retrieval corrections were added after seeing first results. Both are recorded in the raw file.
- Three repeats is a small sample. A flip rate of 0 does not mean a rating never changes. All repeats ran within minutes of each other.
- 9 facts cited only by objections, and facts no rating cited, were not checked.
- Pages were read today, not on the day of the run; some may have changed.
- The auditor built the engine.
- Collection is still untested: no archive step was in scope, and none was run.

Cost: about $4.70 at list price, on the subscription.

## 6. Phase 2 entry criteria, updated

| # | Criterion | State |
|---|---|---|
| 1 | Collection works on 3 days and one run uses fresh data | Not started |
| 2 | Label and grouping precision at least 90% | **Not measured:** no independent reference |
| 3 | Decision-critical claims all verified or removed | **Not met:** 15 of 27 passed the automated check only; 8 corrected and 4 inconclusive on record, not applied to the engine |
| 4 | Outcomes stable, or unstable ones reported as RESEARCH FURTHER | **Not met:** 3 of 8 unstable; the engine does not repeat ratings |
| 5 | No wrong merge across runs | **Not measured;** 7 disputed merges to check |
| 6 | One real-world test with a result | Not started |
| 7 | You say a report would change what you do | Open |
| 8 (new) | The product concept is fixed before it is rated, or shown to stay the same across repeats | **Not met** (handmade) |
| 9 (new) | A claim about search results or about something being absent cannot alone support a `weak` rating | **Not met** |

## 7. Recommendation

- **Phase 1.5: CONDITIONAL GO.** The 12 decision-critical failures are adjudicated; three rejections await reassessment, which is not authorised
  here. Step A did not produce a reference. Steps D and F still need a working archive.
- **Phase 2: NO-GO.**

Criteria 3, 4, 8 and 9 would need changes to the engine. None is made or authorised.

## Files

| File | Content |
|---|---|
| [LABELLING-INSTRUCTIONS.md](LABELLING-INSTRUCTIONS.md) | How to label |
| `private/label-*.html` | Blank and pre-filled (`-suggested`) labelling pages; contain Reddit users' text, ignored by git |
| [CLAIM-VERIFICATION.md](CLAIM-VERIFICATION.md), [RATING-STABILITY.md](RATING-STABILITY.md), [EARLIER-WORK.md](EARLIER-WORK.md) | Results |
| `scripts/` | Scripts used (paths made relative after the run; only the input check was re-run from here). Page fetching was hardened afterwards; see [SAFEFETCH.md](SAFEFETCH.md) for tests and limits |
| `data/phase1.5/` | Raw results, sampling key, predictions, database copy; ignored by git |
