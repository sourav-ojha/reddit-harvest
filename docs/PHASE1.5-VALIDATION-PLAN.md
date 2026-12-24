# Phase 1.5 validation plan

2026-12-24. Status: **proposal, waiting for review. Nothing here is implemented.** Scope: audit of [run results](PHASE1-RESULTS.md) and a plan to make them trustworthy. No Phase 2 work.

Markers: **[V]** verified from the database, the code or a request made today. **[J]** my judgement. **[R]** recommendation.

The auditor built the engine. This is not an independent review, and the judgements about grouping and meaning are not measurements.

## 1. Current state

**[V]** The engine runs end to end, quotes are exact (779 of 779 across both runs), and earlier data was not touched.

**[V]** What was not shown, or is weak:

| Area | Finding |
|---|---|
| Fresh collection | Never succeeded inside a run. All 15 communities and all 40 comment fetches failed in run 2 |
| Run status | A run in which every collection step failed still ends as `completed`. The failures are listed further down the report |
| Recovery | Failed collection steps are stored as `skipped`. `resume` and `retry` do not try them again |
| Comment coverage | 16 of 1,444 eligible posts have comments. 1,279 report having some |
| Time coverage | 1 to 4 calendar weeks per community. `smallbusiness` spans 3 days, `accounting` 2 |
| Comment ceiling | The engine fetches comments for at most 40 threads per run but reads up to 400 |
| Research excerpts | 94 of 136 found word for word on the page, 4 close, 1 only in page source, 16 not found, 21 pages not retrievable |
| Excerpt strength | 29 excerpts are only the page title. They show the page exists, not that it says what is claimed |
| Self-declared weak sources | 31 of 136 facts say themselves that the page was not opened or is third-party |
| Promotion risk | Triage rates it, but evidence counting ignores it |
| Earlier decisions | Runs do not see the project's existing idea cards or validation documents |

"Not found" includes pages that build their text with scripts, so it is not proof that a claim is false.

**[V]** Archive probe, 2026-12-23 19:10 UTC, one request per route, nothing stored:

| Route | Result |
|---|---|
| Arctic Shift, post search (2 communities), comment tree, comment search | HTTP 500 on all four |
| PullPush, recent posts | Timeout after 30 s |
| PullPush, comments of a recent post | HTTP 200, empty |
| PullPush, posts older than 45 days, and a comment request | Timeout after 40 s (the comment request had no post id, so it tests reachability only) |

**Fresh posts and comments cannot be collected at the moment.**

## 2. Audit of the eight researched opportunities

Post ids refer to stored posts. "Counted" means a clear first-hand statement by a distinct author.

### Two facts that apply to all eight

- **[V]** Only one (handmade) passed the evidence gate of 3 threads, 5 authors and 2 communities or weeks. The other seven could not have been shortlisted whatever the research found.
- **[V]** All four rejections rest on **exactly two** `weak` ratings, the minimum for rejection. Changing any one rating reverses the outcome. An earlier repeat test changed a rating in 1 of 3 identical calls.

So the rejections cite real competitor facts, but none is robust.

### 2.1 Podcast clips: RESEARCH FURTHER

| | |
|---|---|
| Evidence | **[V]** 3 counted authors, 2 threads (1ylgfho, 1yjcdre), one week. 3 statements against |
| Problems | **[V]** Both threads were rated medium promotion risk. A commenter in 1ylgfho advertises a tool they built. The mid-thought complaint rests on 2 statements. 4 excerpts not found |
| Contradicts earlier work | **[V]** This project's idea 9 covers the same two threads and was **dropped**: clipping vendors seed the topic, many incumbents, heavy video and speech dependencies (maintenance rated B, "months"). The run rated maintenance `low` and did not know |
| Unsupported | **[J]** That sentence-aware cutting is a gap; that local processing is low maintenance |
| Verdict | **Park.** The run adds no new evidence against the earlier decision |

### 2.2 Surprise carrier charges: RESEARCH FURTHER

| | |
|---|---|
| Evidence | **[V]** 4 authors, 4 threads, 3 communities, one week. Also found in run 1 |
| Problems | **[V]** 1ylj1sy reads like a market-research post and was rated medium promotion risk. `monetization weak` partly rests on three sources that were not opened |
| Scope | **[J]** The concept serves "eBay and other non-Shopify sellers" although one quoted author is a Shopify seller |
| Unsupported | **[V]** That scale photos improve dispute outcomes. No carrier rule was found either way |
| Verdict | **Investigate when data returns** (second priority). Recurs across runs and communities; revenue ceiling looks low **[J]** |

### 2.3 Blocked eBay listings: RESEARCH FURTHER

| | |
|---|---|
| Evidence | **[V]** 4 authors, 4 threads, 1 community, 2 weeks |
| Problems | **[J]** Grouping is loose: mercury bulbs, off-platform accusation, a keyword block on a book title, a recall. 1yjv6k8 (book title) reports no appeal at all, so it does not support "appeals are denied" |
| Interpretation | **[V]** `monetization weak` cites free checkers that prevent blocks, while the proposed product is a paid **appeal** after a block. The substitute does not match |
| Unsupported | **[V]** That better letters get listings restored; that anyone pays for a single-listing appeal |
| Verdict | **Park until more data** (third priority) |

### 2.4 Verifying handmade items: RESEARCH FURTHER

| | |
|---|---|
| Evidence | **[V]** 6 authors, 5 threads, 3 weeks, 1 community. The only one past the gate. 3 statements against |
| Scope violation | **[V]** The quoted customers are **shoppers**. The revenue model charges **makers**. No maker statement supports willingness to pay. The evaluator instruction to stay with the quoted customers was not enforced |
| Missing, not negative | **[V]** `commercial_intent`, `distribution` and `monetization` are `unknown`; maker payment and existing directories were not researched |
| Already researched | **[V]** [Earlier validation](VALIDATION-etsy-human-made-directory.md) lists existing substitutes, and a [test plan](TEST-PLAN-human-made-directory.md) with 47 candidate shops exists. The run knew neither |
| Verdict | **Highest priority, but no more model research.** The next evidence has to come from the existing market test |

### 2.5 Comparing spreadsheet lists: REJECT

| | |
|---|---|
| Evidence | **[V]** 4 authors, 4 threads, 2 weeks, 1 community, all one-off help requests |
| Problems | **[V]** 4 excerpts not found, 6 pages not retrievable (the worst of the eight). One price is unreliable: reported as "$5 and a free Basic plan", but the page gives the Basic plan as €5 per user per month and "free Basic plan" is not on it. `differentiation weak` leans on directory listings that were not opened |
| Interpretation | **[J]** Competitors clearly exist, so the direction is plausible. Search traffic was not measured |
| Verdict | **Park.** Rejection plausible, not proven |

### 2.6 Profit after fees and shipping: REJECT

| | |
|---|---|
| Evidence | **[V]** 3 authors, 3 threads, one week |
| Problems | **[V]** The only statement about package size (1yligf8) comes from a medium-risk discussion starter who has already solved it by weighing first |
| Checks | **[V]** 12 of 14 excerpts found word for word |
| Verdict | **Park.** Free calculators are well documented; evidence for the distinctive feature is one statement |

### 2.7 Delivered but "not received": REJECT

| | |
|---|---|
| Evidence | **[V]** 3 authors, 3 threads, 2 communities |
| Problems | **[J]** Two processes are merged: card chargebacks and marketplace non-receipt cases. Both `weak` ratings draw largely on the same competitor facts |
| Checks | **[V]** 13 of 15 excerpts found; the platform help pages carry the argument |
| Verdict | **Park.** The best supported of the four rejections |

### 2.8 Sold items still listed elsewhere: REJECT

| | |
|---|---|
| Evidence | **[V]** 4 authors but only 2 threads, one week |
| Problems | **[V]** The main thread (1yknnkh) contains a referral link to a cross-listing product. `distribution` is `unknown` |
| Interpretation | **[J]** The rejection is of a manual checklist, a concept narrowed to keep maintenance low. It does not show that the problem has no market |
| Verdict | **Park** |

**[R]** Read REJECT as "this concept, on this evidence", never as "this problem is worthless".

## 3. Critical gaps, by priority

| # | Gap | Why it matters |
|---|---|---|
| 1 | No working source of fresh posts and comments | Nothing about recall or evidence strength can be validated without it |
| 2 | Comments missing | **[V]** All 6 counter-statements in the eight opportunities came from comments, from the few threads that had them. Without comments, evidence is one-sided |
| 3 | Outcomes hinge on single ratings | All four rejections can flip with one rating |
| 4 | Decision-critical claims not verified | Wrong or unsupported facts can move a rating |
| 5 | Earlier decisions and other runs invisible | Contradictory recommendations (podcast), repeated work (handmade) |
| 6 | Promotion and market-research posts counted as demand | Demand can be manufactured by sellers |
| 7 | Concept may leave the quoted customer | Ratings then describe a market nobody evidenced |
| 8 | Grouping accuracy unmeasured | A false merge invents demand; a split hides it |
| 9 | Collection failure does not show in the run status | A reader can mistake a stale run for a fresh one |

## 4. Proposed validation workflow

Steps A to C need no archive. Each step changes nothing in the engine; results go to files and, where named, to new tables that are approved first.

| Step | Work | Output | Needs |
|---|---|---|---|
| A. Human reference | Owner labels, without seeing model output: the supporting statements of the eight (38), 100 random statements, and 150 statement pairs (same problem or not) | Precision of labels and grouping | About 2 to 3 hours of the owner **[J]** |
| B. Claim verification | For every fact cited by a rating: fetch, locate passage, compare numbers, currency and period, then a separate model call asks "does this passage support this statement?" Owner checks all failures and a sample of passes | Status per claim: supported, partly, unsupported, unreachable | No archive |
| C. Rating stability | Rate each of the eight dossiers 3 times, unchanged | Flip rate per dimension | About 24 calls, roughly $1.70 list price **[V]** per-call cost from run 2 |
| D. Collection readiness | One probe per route, then a small fetch: 3 communities and 20 comment threads | Coverage report | A working archive |
| E. Cross-run replay | Match problems of run 1 and run 2 by hand, then by the proposed rule | Match accuracy | Nothing new |
| F. Fresh run | One run on newly collected data, only after D passes | Sample report | D |
| G. Market test | One cheap real-world test, starting with the existing handmade test plan | Behaviour of real people | Owner decision; nothing is published without it |

### Claim verification design

1. **Passage exists.** Code fetches the page and looks for the excerpt. Unreachable and script-only pages are marked so, never counted as verified.
2. **Numbers match.** Amount, currency, billing period and date seen. Titles are not accepted as excerpts. Prices can differ by region, so the currency is recorded.
3. **Claim is supported.** A separate call sees only the passage and the statement. Absence claims ("the listing does not mention X") are labelled as absence, never as fact about the product.
4. **Scope.** Customer, payer and platform of the concept must each appear in a counted statement. Otherwise the report says which one is an assumption.
5. **Separation.** Reports already separate statements (S), external facts (E), inferences (I) and assumptions (A). Add the verification status to each E, and do not let an unsupported E be cited for a rating.

### Cross-run intelligence (proposal only)

- **Ledger.** A problem record that lasts longer than a run, with its member statements and the opportunities that pointed to it. Run results stay as they are.
- **Matching.** First by code: shared statement (same item and quote) or shared post. Then a model proposes matches for the rest, and uncertain ones wait for the owner. **[V]** Titles are not enough: matching problems carry different titles, and one problem of run 1 maps to two in run 2 in several cases.
- **Counting.** Recount over the union with the existing rule: one author once, threads once. Author keys are salted per project, so counts cannot be joined across projects without a change.
- **Duplicates.** A candidate that matches a known problem updates it and is not listed as new.
- **History.** Every decision is appended with date, run, evidence counts and reason. Nothing is overwritten.
- **Earlier work.** Existing idea cards and validation documents are shown beside a matching problem, after its ratings are made, so they do not steer them.

**[V]** Runs 1 and 2 shared 110 posts and 150 of 194 statements. Agreement between them is therefore not independent confirmation.

### Recovering collection

| Option | Limit |
|---|---|
| Wait and probe again | No control over timing |
| Collect ahead of research with the existing sync, over several days | Needs a working archive; builds history |
| PullPush for periods older than 30 days | Failing today; lags by design |
| Archive data dumps offered by the Arctic Shift project | **Not checked.** A new collection path, so it needs your approval |
| Reddit's official API | Outside current scope: you wanted no API key. Direct scraping was blocked in earlier tests |

## 5. Acceptance criteria

Where no sound basis for a number exists, the criterion is to measure first.

### Collection

| Criterion | Threshold | Why |
|---|---|---|
| Probe before a run | Every needed route answers, or the run is marked "stored data only" at the top | Stale data must not look fresh |
| Time span | At least 28 days in at least 80% of communities | Recurrence is counted in weeks. Four weeks gives a weekly event four chances and dilutes one bad week. **[J]** 28 days and 80% are choices to revisit after the first measurement |
| Comments of counted threads | 100% fetched or marked unavailable, for every researched opportunity | Counter-evidence came only from comments; a partial set cannot show it is absent |
| Freshness | Newest post no older than the configured archive lag (3 days) plus 1 | Anything older means collection did not work |
| Reliability | 3 successful probes on 3 separate days before calling a source usable | One success does not show availability |

### Evidence accuracy

| Criterion | Threshold | Why |
|---|---|---|
| Quote exactness | 100% | Checked by code; any miss is a defect |
| Counted statement is first-hand, real and not promotional | At least 90% precision on 100 sampled statements | The gate is 5 authors. With independent errors, the chance that 2 or more of 5 are wrong is about 8% at 90% precision and 26% at 80%. 100 samples give about ±6 points |
| Shortlisted opportunity | A person checks **every** counted statement; the gate still passes without the rejected ones | The number is small, so sampling is unnecessary |

### Research claims

| Criterion | Threshold | Why |
|---|---|---|
| Facts cited by a rating in a REJECT or SHORTLIST | 100% passage found and judged supporting, else not cited | Only about 5 to 10 per opportunity carry the decision |
| Prices cited | Amount, currency and period 100% correct | They drive the monetization rating |
| All other facts | Status shown; no threshold | They do not move outcomes |

### Grouping

| Criterion | Threshold | Why |
|---|---|---|
| Pair precision (grouped pairs that really match) | At least 90% on the labelled pairs | Same arithmetic as above: false merges create demand |
| Pair recall | Measure first | A miss costs an opportunity but does not invent one. No basis for a target yet |

### Cross-run consistency

| Criterion | Threshold | Why |
|---|---|---|
| Matching against the hand-matched reference | No wrong merge; missed matches reported | A wrong merge corrupts the history and is hard to see later |
| Same input, rated 3 times | A REJECT or SHORTLIST stands only if all 3 agree, else RESEARCH FURTHER | A decision that changes on repetition is not a decision. Cost is a few cents each |
| Contradiction with an earlier decision | Every one shown with its reason | The podcast case |

### Commercial assessment

| Criterion | Threshold | Why |
|---|---|---|
| Owner rates the eight blind | Every disagreement explained; no percentage | Eight cases are too few for a rate |
| Payer and customer evidenced | No unflagged switch | The handmade case |
| Real-world test | At least one opportunity tested with real people | A model judging a model proves consistency, not demand |

## 6. Test scenarios

| # | Scenario | Expected |
|---|---|---|
| 1 | All archives down at run start | Run marked "stored data only" at the top; skipped work can be retried |
| 2 | Archive recovers mid-run | Remaining fetches happen; no duplicate posts |
| 3 | Comments unavailable for some counted threads | Opportunity cannot be shortlisted |
| 4 | Thread with a referral link or a vendor comment | Flagged; does not count towards the gate |
| 5 | Market-research post ("how do you all handle X?") | Flagged for review |
| 6 | One person posts the same complaint in three communities | Counts once (covered today) |
| 7 | Cited page returns 403, or needs scripts | "Unreachable", not verified |
| 8 | Excerpt exists but does not support the claim | Claim marked unsupported |
| 9 | Price shown in another currency or per seat | Mismatch reported |
| 10 | Concept charges a payer nobody quoted | Flagged as assumption; monetization not above `unknown` |
| 11 | Chargebacks and non-receipt cases in one group | Grouping reference catches it |
| 12 | Same problem in two runs under different titles | Matched once; authors not double counted |
| 13 | Problem matching a dropped idea | Earlier decision shown |
| 14 | One rating flips between repeats | Outcome becomes RESEARCH FURTHER |

## 7. Risks and dependencies

| Item | Effect | Mitigation |
|---|---|---|
| Archives stay down | Steps D and F cannot run | Do A, B, C, E first; decide on another path if still down after a set date you choose |
| One provider serves recent data | Single point of failure | Collect ahead and keep what is collected |
| Owner time for labelling | Accuracy criteria cannot be met without it | Keep samples small; reuse labels |
| Same model judges its own work | Shared blind spots | Owner reference and a real-world test |
| Stricter rules give nothing to shortlist | Looks like failure | An empty result is acceptable; do not lower thresholds |
| Small samples | Wide uncertainty | Report counts, not only percentages |
| Claude sign-in expires | Model steps pause | Sign in before starting |
| Christmas season | Buyer demand in the stored data is seasonal | Repeat over a later period before trusting it |
| Stored posts are deleted at the source | Evidence links break | Keep the quote and the date seen |

## 8. Entry criteria for Phase 2

All of these, each shown with numbers:

1. Collection met its criteria on 3 separate days, and one run was made on data collected for it.
2. Label precision and grouping precision are at least 90% on the owner's reference.
3. Decision-critical claims are 100% verified or removed, shown on one full report.
4. Outcomes are stable across repeated rating, or unstable ones are reported as RESEARCH FURTHER.
5. Cross-run matching has no wrong merge on the reference.
6. At least one real-world test has a result, positive or negative.
7. The owner has read one report and says it would change what they do next.

A shortlisted opportunity is **not** an entry criterion. Zero is a valid result.

## Recommendation: CONDITIONAL GO for Phase 1.5

**GO** now for steps A, B, C and E: they need no archive and test whether the conclusions can be trusted.

**Conditions** for steps D and F: an archive passes the probe on 3 separate days, or you approve another collection path.

**Outside the engine, in parallel:** decide whether to run the existing handmade-directory test. It can produce real evidence sooner than any change here **[J]**.

**Phase 2: NO-GO** until section 8 is met.

Decisions needed from you:

1. Approve steps A, B, C, E.
2. Whether you can give 2 to 3 hours for labelling.
3. Whether to run the handmade test.
4. Whether archive data dumps may be investigated.
