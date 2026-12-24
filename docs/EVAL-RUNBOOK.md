# Evaluation harness runbook (Research Quality v1, Phase 1)

What it is: an isolated way to measure labelling quality. Everything lives in `eval_*` tables. Production labels, findings,
insights and project statistics are never written. Set `devtools-gold-v1` (60 posts: 40 dev, 20 locked holdout) already exists
for project `developer-tools-intelligence`, with the 24 matching production labels imported as the **baseline**
(predictions, not truth).

## Roles of a run
| kind | what | forms the reference? |
|---|---|---|
| `baseline` | existing production labels, imported once | yes (as one input) |
| `reviewer` | independent blind relabel, full context | yes |
| `candidate` | a pipeline version under test | no, it is scored |

The baseline only covers 24 of the 60 posts, so **two reviewer runs** are needed to give every item two independent labels.
Both are Claude, so they are not fully independent: that is why the human checks every disagreement and a random sample of the
agreements.

## Steps (use fresh Claude sessions for each reviewer run, so the second does not see the first)
1. Reviewer A, all 60 items (about 6 batches of 10):
   `eval_start_run(set="devtools-gold-v1", label="rev-a", kind="reviewer")`, then repeat
   `eval_next_batch(set, run="rev-a", split="all")` and `eval_save_labels(set, run="rev-a", results=[{post_id, labels, rationale}])`
   until `done`.
2. Reviewer B: same with `label="rev-b"`.
3. `eval_compare(set)` records agreements and disagreements. Nothing is resolved.
4. Human adjudication (about 90 minutes): `eval_review_queue(set, split="dev")` shows each disagreement and the random audit
   items with the post, both labels and their reasons. Answer with
   `eval_adjudicate(set, decisions=[{post_id, take: "rev-a"|"rev-b"|"baseline-production"|"consensus", override?, off_topic?, note?}])`.
   Do the same for `split="test"` last, and do not use a tuning session for it (the queue shows holdout posts).
5. `eval_lock(set)` freezes the reference. It refuses while disagreements are open; `exclude_pending=true` excludes them
   explicitly.
6. Baseline scores: `harvest eval score devtools-gold-v1 baseline-production` (dev) or the MCP `eval_score`. The holdout is
   scored only with `eval_score(..., split="test", confirm_holdout=true)` and returns aggregates only; every access is logged.

## Reading the numbers
- Every rate shows `k/n`, a percentage and a Wilson 95% interval. At this size an 80% result spans roughly 69–88%.
- Two blocks: **human_adjudicated_reference** is ground truth; **all_available_reference** adds provisional model consensus.
- The set deliberately includes known failure cases and the existing labelled posts, so rates are not production estimates.
- Confidence calibration cannot be established with a few dozen items; the report flags small bins.

## Comment context (optional collection)
`eval_fetch_comments(set)` lists posts that report at least 5 comments but have none stored. `max_requests=N` is a **hard cap**
on archive requests (a tree-then-flat fallback counts as two; no retries; paced), `post_ids=[...]` restricts it. Post content and
`content_hash` stay frozen; only the comment part of a snapshot is replaced, with provenance: method, source, fetch time, reported
vs stored vs removed/deleted counts, and a hash. Retrieval status per post: `retrieved`, `retrieved_partial`, `genuinely_zero`,
`unavailable_in_archive`, `unavailable_deleted`, `failed`, `not_fetched`. Posts labelled by a reviewer or candidate run are never
changed; imported baseline labels do not block (their context was never recorded).

Both reviewers read the same frozen snapshot, rendered deterministically. `eval_status` shows a `context_fingerprint_full`; each
saved label records the hash of what it saw, and `eval_compare` reports `context_mismatch` if two reviewers' contexts differ.
`eval_status` separates `selection.stored_comments_at_build` (historical, never rewritten) from `comments_now` (current snapshots).
