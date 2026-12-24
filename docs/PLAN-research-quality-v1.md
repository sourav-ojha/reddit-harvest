# Research Quality v1: implementation plan

Status: **proposal, nothing built.** Based on the read-only audit of `developer-tools-intelligence` (project 12) and a read of the
current code. Wait for approval before any implementation.

Goal: make research conclusions more trustworthy, not make the tool bigger. Every change below has to move a number in the
evaluation (section 2) or remove a way to fool ourselves.

Labels used throughout: **[V]** verified in code or data, **[I]** inferred, **[U]** untested assumption.

## 0. What the code does today (verified facts the plan rests on)

| Area | Current behaviour | Source |
|---|---|---|
| Batch order | `get_unclassified` always `ORDER BY created_utc DESC`, paged by offset; only filters are source, dates, min comments/score, prefilter | [V] `store/repo_p35.py: unclassified_posts` |
| Context sent | id, subreddit, title, body cut to `max_chars` (default 800), score, num_comments, date, matched phrases, url. **No** author, link domain, flair, post type, upvote ratio, comments stored or not, comments | [V] `service_p35.py: get_unclassified` |
| Data already stored but unused | `posts.author`, `domain`, `link_flair_text`, `is_self`, `upvote_ratio`, `comments_stored`, `comments_fetched_at`; comments have `author`, `parent_id`, `depth`, `score` | [V] schema |
| Comments | `get_post` returns top comments by score, body cut to 600 chars, only if already stored. 3 of the 30 labelled posts have comments stored | [V] `service.py: get_post`, DB |
| Rationale | `classifications.rationale` column exists and `save_classifications` stores `rationale` per item. Nothing requires it, and the 30 labels all carry one constant string | [V] |
| Schema validation | field types bool/int/float/str/enum/list, `positive_field`, `required_if_positive`, optional `prefilter`, `scoring`. No per-field required flag, no conditional rules, no minimum length | [V] `classify.py: validate_labels` |
| Taxonomy versions | `define_taxonomy` creates a new version; project stats count the **current** version only | [V] v3 decision, `_tid` |
| Findings | evidence rows (kind, ref, stance, quote, `quote_verified`). Quote must exist verbatim. No check that a "counter" contradicts, no author/thread/source counts, confidence free-form 0..1 | [V] `service_ws.py: finding_add` |
| Rising terms | tokenizer `[a-z][a-z'\-]{2,}` over title+body; URLs not stripped; stop list small | [V] `service_insights.py: _terms` |
| Coverage | `_fill_posts` records the window actually fetched (a full 100-post page records `edge+1 .. hi`, not the whole requested window), so coverage windows are honest | [V] `service.py: _fill_posts` |
| Spot checks | `review_classification` with `review_status` auto/confirmed/rejected/overridden already exists | [V] schema |

Two corrections to my own audit: (1) coverage windows are already accurate; what is missing is *reporting* them next to a
project's results. (2) The rationale column exists; the audit failure was process (constant string), so the fix is enforcement,
not a new field.

## 1. Workflow after the change

```
get_unclassified(project, sampling=…, context="standard")      cheap triage pass, all sampled items
        │  returns batch_id + per-item metadata + coverage/sampling report
        ▼
Claude labels  ──► ambiguous / positive items ──► get_context(item_ids, profile=…, comments=true)   deep pass, few items
        │                                              (optional comment fetch, off by default)
        ▼
save_classifications(results, batch_id)      server records what context was shown, checks rationale,
        │                                      caps confidence by context, rejects impossible evidence claims
        ▼
findings: finding_add(evidence with counter notes)   server returns authors / threads / sources counts + warnings
        ▼
spot_check_queue → review_classification              human agreement rate in project_brief.quality
        ▼
eval_* regression on the gold set after any prompt, profile or taxonomy change
```

Principles: comments and deep context are opt-in per item; every default for existing projects stays as it is today; new
behaviour is selected by project or taxonomy configuration, the same pattern as A1–A3.

## 2. Evaluation baseline (change C1, Must do now, build first)

### 2.1 Why first
Without a measured baseline, every later change is a guess. Phase 1 produces the baseline on the **current** pipeline before
anything else changes.

### 2.2 Isolation: separate tables, not classifications
The existing `classifications` table is unique per (item, taxonomy), so re-labelling the same post for a test would overwrite
history. Evaluation data therefore lives in its own tables and never touches `classifications`, project stats, findings or
the dashboard's project views.

Migration `006` (additive):

```
eval_sets(id, name, project_id, taxonomy_name, seed, spec_json, created_at, locked_at)
eval_items(set_id, post_id, split CHECK('dev','test'), stratum_json, content_hash, PRIMARY KEY(set_id, post_id))
eval_runs(id, set_id, kind CHECK('baseline','reference','candidate'), label, config_json, created_at, by)
eval_labels(run_id, post_id, labels_json, rationale, context_json, PRIMARY KEY(run_id, post_id))
```

- The 30 existing labels are **copied** into a `baseline` run when the set is built, so later re-labelling cannot lose them.
- `content_hash` is a hash of title+body at build time; if a post is later edited or removed the item is flagged, not silently
  changed.
- The reference labels are a run of kind `reference`, with adjudication notes in `labels_json`/`rationale`.

### 2.3 The 60-post set
Deterministic (stored seed). Stratify on things visible **before** labelling, then check label-type coverage afterwards.

| Dimension | Target |
|---|---|
| Existing labelled posts | 24 of the 30 (keep all known errors and ambiguous ones; drop the most similar launch clones) |
| New posts | 36, chosen to fix the bias of the 30 (all newest, low engagement) |
| Source | chrome_extensions 10, software 10, obsidianmd 12, selfhosted 8 (only about 15 usable), notion 12; 8 flexible top-ups |
| Engagement (reported comments) | 0: 14, 1–4: 16, 5–19: 18, 20+: 12 |
| Date | 4 equal bands over the stored window. Only chrome_extensions and notion reach before Dec 12, so the early band is two sources; state this in the report |
| Body | at least 8 with empty or very short bodies; at least 8 over 1,500 characters |
| Types after reference labelling | launch ≥ 8, complaint ≥ 6, question ≥ 6, workflow ≥ 6, pricing_change ≥ 4, migration/adoption ≥ 4, clear negatives ≥ 12, ambiguous ≥ 8. If the data does not hold a type, report it as "not measurable", never pad |
| Split | 40 `dev` (used while iterating) and 20 `test` (locked, scored only at milestones, to stop us tuning to the set) |

Comment-dependent items: for posts with ≥ 5 reported comments in the set (about 15–20), comments are fetched once, up to about
20 archive requests. This is the only collection the plan needs and it happens at build time, not now.

### 2.4 Independent review and adjudication
1. **Reviewer A (blind):** Claude, in a fresh session or subagent, relabels all 60 with the deepest profile (full body, top
   comments where stored), **without** seeing existing labels.
2. **Diff:** A versus baseline, field by field.
3. **Adjudication (human, you):** every disagreement on `is_signal`, `signal_type`, `audience`; plus a random 10 of the
   agreements. Estimated 60–90 minutes. Delivered as an exported sheet or a simple dashboard page.
4. **Lock:** the reference run is locked (`locked_at`), so metrics are comparable over time.

Caveat [I]: Claude reviewing Claude is not independent. Only the human-checked items are real ground truth. Metrics are reported
twice: on the full set, and on the human-verified subset.

### 2.5 MCP and CLI
New tools (about 6): `eval_build_set`, `eval_next_batch` (blind, hides existing labels), `eval_save_labels`,
`eval_adjudicate`, `eval_score`, `eval_report`. MCP tool count 53 → about 59. All names start with `eval_`. No change to
existing tools.

### 2.6 Metrics (computed in pure Python, no new dependency)
| Metric | Definition |
|---|---|
| Classification agreement | raw agreement and Cohen's kappa per enum field (`is_signal`, `signal_type`, `audience`, `author_role`); weighted agreement for ordinal `evidence_strength` |
| Positive precision / recall / F1 | `is_signal` versus reference |
| Tool-name recall and precision | normalised (lower-case, trim, alias map) set match, over items whose reference lists ≥ 1 tool |
| Evidence quality | per finding: independent authors, threads, sources; share of quotes verified; counter-evidence validity (reference reviewer, 0/1) |
| Confidence calibration | accuracy of `is_signal` per confidence band, plus a Brier score; with n = 60, report bands with n < 10 as "too small" |
| Output usefulness | 5 fixed project questions, each scored answerable / partly / not, from stored evidence only |
| Context cost | characters and approximate tokens (chars / 4) per classification, comment fetches per item, wall time per batch |

With 60 items an 80% rate has an interval of roughly ±10 points. Report every rate with a Wilson interval and judge targets on
the point estimate **and** the lower bound.

### 2.7 Targets (initial hypotheses, revise after the baseline)
| Metric | Hypothesis |
|---|---|
| `is_signal` agreement | ≥ 85% (lower bound ≥ 75%) |
| `signal_type` agreement | ≥ 75%, kappa ≥ 0.6 |
| `evidence_strength` weighted agreement | ≥ 70% |
| Positive precision / recall | ≥ 85% / ≥ 80% |
| Tool recall | ≥ 80% |
| Off-topic positives | ≤ 1 in 20 sampled positives |
| Findings | no finding above confidence 0.5 with < 3 independent threads or < 2 sources |
| Calibration | confidence ≥ 0.7 band correct ≥ 85%; Brier ≤ 0.2 |
| Usefulness | ≥ 3 of 5 fixed questions answerable or partly |
| Context cost | standard ≤ 700 tokens/item average; with comments ≤ 1,800 |

[U] None of these is known to be achievable. If the baseline already beats one, raise it; if one is out of reach, report why
instead of lowering it silently.

## 3. Changes (each with the ten required facts)

### C2. Configurable sampling (Must do now)
1. **Current:** newest first only; offset paging. [V]
2. **Problem:** the sample is biased to the last 1–2 days and low engagement (6.3 vs 8.3 comments); the most discussed threads were never reviewed; one topic can dominate (the Notion block-limit has many near-duplicate threads).
3. **Solution:** a pure module `sampling.py` selects from a bounded candidate pool (unclassified, project-scoped, about 1,500 rows) with a strategy:
   ```
   {"mode":"mixed","seed":7,
    "quotas":{"engaged":0.4,"recent":0.25,"random":0.25,"type_probe":0.1},
    "per_source_max":0.35,"time_bands":4,
    "dedupe":{"max_per_author":2,"max_per_cluster":3,"title_jaccard":0.6}}
   ```
   Pools: `engaged` (most comments then score), `recent` (newest), `random` (seeded, stratified by time band), `type_probe` (posts whose title or body match phrase lists for types that are under-represented so far). Clusters are groups of posts in one source within 3 days sharing a title-token overlap above the threshold. The response adds a `sampling` report: quotas requested versus filled, pool sizes, clusters capped, per-source and per-band counts, seed, so bias is visible.
4. **Improvement:** removes the main sample bias and one-topic dominance; reproducible with the seed.
5. **Files:** new `src/harvest/sampling.py`; `service_p35.py` (`get_unclassified`); `store/repo_p35.py` (pool query); `mcp_server.py`.
6. **Schema:** `projects.sampling_json TEXT` (nullable, project-level default strategy). Optional; an explicit argument works without it.
7. **API:** `get_unclassified(..., sampling: dict | None)`; `project_update(sampling=…)`. Strategy `newest` stays the default.
8. **Compatibility:** with no `sampling` argument and no project default, behaviour is byte-for-byte today's. The micro-SaaS project keeps its flow.
9. **Tests:** pure-function tests on fixtures (quotas, caps, seed determinism, cluster cap, empty pools, single source); a test that default output is unchanged; a service test that the report counts match the items.
10. **Complexity / dependencies:** Medium (about 1.5 days). None; helps C1 (set building reuses it).

### C3. Standard context with metadata (Must do now)
1. **Current:** title, body cut at 800, 6 numbers. [V]
2. **Problem:** missing signals decide labels: link domain (github.com means maker launch), flair, whether it is a text post, the author, comments availability. The audit's errors (questions rated first-hand, missed tools after character 500) come from thin context plus my own 160-character preview. [V/I]
3. **Solution:** `context="standard"` returns: title, body up to 2,000 characters with an explicit `body_chars_total` and `truncated` flag, subreddit, author, `post_type` (self/link/image/video from `is_self` and `domain`), `link_domain`, `flair`, `upvote_ratio`, age in days, `num_comments` reported, `comments_stored`, `comments_complete` (false when stored/reported < 0.8 or post is newer than the archive lag), matched phrases. `max_chars` still wins when given.
4. **Improvement:** fixes tool misses and question-versus-first-hand errors; makes truncation explicit rather than silent.
5. **Files:** new `src/harvest/context.py`; `service_p35.py`; `classify.py` (taxonomy key `context`).
6. **Schema:** none (all fields already stored).
7. **API:** `get_unclassified(context: "legacy"|"standard"|"thread" = taxonomy default)`. A taxonomy may set `{"context":{"default":"standard"}}`; absent means `legacy` (today's output).
8. **Compatibility:** `pain_point` and every taxonomy without the key keep today's output exactly.
9. **Tests:** golden-output tests for `legacy` (unchanged), `standard` field presence and truncation flags, comments_complete logic, null author/domain.
10. **Complexity:** Small (about 0.5–1 day). Depends on nothing.

### C4. Deep pass: `get_context` with signal-type profiles and optional comments (Must do now, comments part optional)
1. **Current:** only `get_post` (top 20 comments by score, 600 chars each, if stored). [V]
2. **Problem:** types need different context; an answer in the replies often decides a question or migration label. Comments are not stored for most posts, and fetching them for all would raise cost and latency.
3. **Solution:** a deep pass on **selected** items only (positives and ambiguous ones from triage). New tool `get_context(item_ids, profile, fetch_missing=False, max_fetches=0)` with profiles:

   | Profile | Body | Comments | Why |
   |---|---|---|---|
   | `launch` | full, up to 2,500 | none | author claims are the content; link domain matters |
   | `adoption_migration` | full | top 5, plus OP replies | the reason for switching and the responses decide the label |
   | `complaint_question` | full | top 5, plus OP replies | the answer and agreement decide it |
   | `pricing_change` | full | top 3 | facts live in the body; reactions give impact |
   | `workflow` | full up to 3,000 | top 3 | specifics are in the body |

   Comment selection: drop removed and `[deleted]`, drop `AutoModerator`, take OP comments first (flagged `is_op`, up to 2), then top by score; each cut at 400 characters; always show `comments_total_reported` and `comments_stored` so a reader knows what is missing. If comments are not stored, return `comments: "unavailable"` with the reported count. Fetching is **off by default**; `fetch_missing=true, max_fetches=N` allows at most N `fetch_comments` calls (one archive request each, the existing pacer applies).
4. **Improvement:** richer evidence for the few items that matter, without paying for it on every post; makes "comments reviewed" a recorded fact.
5. **Files:** `context.py`, `service_p35.py`, `service.py` (reuse `fetch_comments`), `mcp_server.py`.
6. **Schema:** none.
7. **API:** new `get_context`; `get_post` unchanged.
8. **Compatibility:** additive.
9. **Tests:** OP-first ordering, bot and removed filtering, profile limits, unavailable-comments message, fetch budget respected (fake router), no network without `fetch_missing`.
10. **Complexity:** Medium (about 1.5 days). Depends on C3.

### C5. Context provenance and evidence-based confidence (Must do now)
1. **Current:** `confidence` is a free float; labels carry no record of what was shown. All 23 positives are between 0.4 and 0.6. [V]
2. **Problem:** confidence carries no information and `evidence_strength`/evidence source are self-declared.
3. **Solution:** `get_unclassified` and `get_context` return a `batch_id`; the server keeps what each item was shown (profile, body characters sent and total, comments count, OP comments) and `save_classifications(results, batch_id)` stores it as `context_json`. Rules the server applies on save, configured per taxonomy:
   - `confidence` ceiling by context: truncated body → ≤ 0.5; full body, no comments → ≤ 0.75; full body plus comments → ≤ 0.95. Over the ceiling is rejected with the reason.
   - `evidence_strength = corroborated_in_thread` requires that comments from ≥ 2 distinct authors were shown.
   - Evidence source (post-only, comments reviewed) is **derived** from `context_json`, never a label field.
   The in-memory batch map is lost on a server restart; then `context_json` is null and the ceilings are not applied (warning returned).
4. **Improvement:** confidence and evidence claims become checkable; calibration becomes measurable.
5. **Files:** `service_p35.py`, `classify.py`, `store/repo_p35.py` (`upsert_classification`), `mcp_server.py`.
6. **Schema:** `classifications.context_json TEXT` (nullable).
7. **API:** optional `batch_id` on `save_classifications`; response lists `context_warnings`.
8. **Compatibility:** no `batch_id` → today's behaviour; taxonomies without `confidence_caps` ignore the rules.
9. **Tests:** ceiling accept/reject, corroboration rule, restart fallback, old-style calls unchanged.
10. **Complexity:** Medium (about 1 day). Depends on C3, C4.

### C6. Taxonomy v2 for `devtool_signal` (Must do now)
Schema support: the validator handles the field types needed. It lacks a per-field required flag and rationale checks, so one small code change is required (`require_rationale`, `confidence_caps`, `context` keys in `validate_schema_definition`).

Field review:

| Proposal | Decision | Reason |
|---|---|---|
| Audience / relevance | **Add** `audience`: `developer_tool`, `dev_adjacent`, `consumer` | six consumer extensions were scored as developer-tool signals; the project decides what to include, the label records the fact |
| AI involvement | **Add** `ai_involvement`: `none`, `has_ai_features`, `built_with_ai`, `ai_stance_only` | the theme of finding 1 was only in free text; stance stays in `sentiment` |
| Evidence source | **Do not add as a field** | derived from `context_json` (C5); self-declaring it repeats the audit's failure |
| Feature requests | **Add value** `feature_request` to `signal_type` | present in the data (the Obsidian "link back to email" post) |
| Vendor vs independent | **Add** `author_role`: `maker_or_vendor`, `independent_user`, `unclear`; **remove** `promo_risk` and `is_self_promo` | `promo_risk=high` was a tautology for every launch; one field answers it |
| Required rationale | **Enforce on the existing column**, 10–240 characters, for positives and negatives | no new field |
| Meaningful confidence | ceiling rules (C5), anchored rubric (0.3 title or snippet only, 0.6 full body, 0.85 body plus comments) | evidence-based, checkable |
| Tools | keep `tools` (list); normalise at query and scoring time (case, trim, alias map in the entity layer) | recall is measured on normalised names |
| `evidence_strength` | keep, rewrite the rubric: `anecdote` = single assertion; `first_hand_detail` = concrete personal specifics (version, setup, numbers, outcome) by someone other than the vendor; `corroborated_in_thread` = ≥ 2 independent commenters | the old rubric let questions and vendor claims score first-hand |

Net: negatives need `is_signal` plus rationale only; positives require `signal_type`, `audience`, `author_role`, `evidence_strength`, `tools`, `confidence`. Fields go 10 → 11 (−2, +3).

- **Files:** `classify.py`, `service_p35.py`, `mcp_server.py` (taxonomy tool docs); a new taxonomy version via `define_taxonomy` (data, not code).
- **Schema:** none.
- **Compatibility / decision needed:** a new taxonomy version makes project stats start from zero, because stats count the current version only. The 30 test labels stay in the database under v1. I recommend accepting that for this project, since the labels were test fixtures. `pain_point` is untouched.
- **Tests:** schema validation, rationale enforcement, v1 labels still readable, project stats follow the default version.
- **Complexity:** Small to medium (about 1 day). Depends on C5 for the confidence and corroboration rules.

### C7. Findings: counter-evidence rule, independence counts, confidence guard (Must do now)
1. **Current:** evidence rows only check that the quote exists; a "counter" can be any quote. [V]
2. **Problem:** two of three findings had weak or wrong counter evidence; support counted posts, not independent authors or threads; a method note was filed with confidence 0.7.
3. **Solution:** (a) a `counter` row needs a `note` of at least 15 characters stating what it contradicts; (b) the finding view returns `independent`: distinct authors, distinct threads (post id, or the comment's post), distinct sources, support and counter counts, and the verified-quote share; (c) `finding_add` and `finding_update` return `warnings` when confidence > 0.5 with < 3 threads or < 2 sources, or when ≥ 2 support rows share one author. Warn, do not block: the call stays the analyst's judgement. (d) Check `FINDING_TYPES`; if it lacks a caveat or method type, add one so method notes do not carry empirical confidence.
4. **Improvement:** confidence becomes defensible; counter-evidence has to argue something.
5. **Files:** `service_ws.py`, `store/repo_ws.py` (join for counts), `service_insights.py` (report), `web/templates` (findings view).
6. **Schema:** `finding_evidence.note TEXT` (nullable).
7. **API:** optional `note` per evidence item; additive fields in finding responses.
8. **Compatibility:** existing evidence rows keep a null note; the rule applies to new `counter` rows only.
9. **Tests:** counter without note rejected, count queries with shared authors and threads, warning thresholds.
10. **Complexity:** Small (about 1 day). No dependency.

### C8. Rising terms: noise and missing baselines (Must do now)
1. **Current:** URL fragments (`https`, `google com`, `com detail`) lead the list; terms with `before: 0` get a large ratio when the baseline window is empty for most sources. [V]
2. **Problem:** misleading output presented as a trend.
3. **Solution:** strip URLs, domains, markdown and code before tokenising; extend the stop list with boilerplate (`https`, `www`, `com`, `github`, `reddit`, `imgur`); require a term to appear in ≥ 3 distinct authors; compute a baseline only from sources with ≥ N posts in the baseline window and say which sources were excluded; when no source qualifies return `status: "insufficient_baseline"` with the numbers instead of an empty or inflated list, and the digest prints that message.
4. **Improvement:** no false trends; honest absence.
5. **Files:** `service_insights.py` (`_terms`, `rising_terms`, digest), `store/repo_insights.py`.
6. **Schema / API:** none; additive `status` and `excluded` fields.
7. **Compatibility:** output shape kept; values change.
8. **Tests:** URL stripping, author threshold, empty-baseline status, digest message.
9. **Complexity:** Small (about 0.5 day).

### C9. Source coverage in the project brief (Must do now, small)
1. **Current:** correct coverage windows exist but are not shown with results. [V]
2. **Problem:** a reader sees "100 posts" and cannot tell it spans 1 day for `software` and 3 weeks for `chrome_extensions`.
3. **Solution:** `project_brief.sources[*]` and the report gain `stored_from`, `stored_to`, `posts_stored`, `removed_share`, `comments_stored_share`, and `window_note` ("page cap reached: older posts exist but are not stored").
4. **Improvement:** limits become visible beside conclusions.
5. **Files:** `service_ws.py`, `store/repo_ws.py`, report template. **Schema:** none. **API:** additive. **Compatibility:** additive.
6. **Tests:** fixtures with a capped page and an empty source.
7. **Complexity:** Small (about 0.5 day).

### C10. Classification spot checks (Useful later; start after C1–C8)
1. **Current:** `review_classification` exists; nothing proposes what to review. [V]
2. **Problem:** nobody measures how often labels are wrong in normal use.
3. **Solution:** `spot_check_queue(project, n=10)` returns a stratified random sample of auto labels weighted toward low confidence, positives with weak evidence, and negatives that had high engagement. Reviews use the existing tool. `project_brief.quality` shows the agreement rate (confirmed over confirmed + overridden + rejected) and counts.
4. **Improvement:** a running quality signal in normal use, not only in the gold set.
5. **Files:** `service_ws.py`, `repo_ws.py`, `mcp_server.py`, brief template. **Schema:** none. **API:** one new tool.
6. **Tests:** sampling weights, rate computation with mixed statuses.
7. **Complexity:** Small (about 0.5–1 day).

## 4. Sequence

| Phase | Content | Gate to pass before the next phase |
|---|---|---|
| 0 | Back up the DB; export the 30 labels | backup file exists |
| 1 | C1 evaluation harness; build the set, blind reference labelling, human adjudication, **baseline scores for the current pipeline** | baseline recorded in `eval_runs`; test split locked |
| 2 | C3 standard context, C2 sampling, C4 deep pass | re-run eval: no metric worse than baseline; context cost within hypothesis |
| 3 | C6 taxonomy v2, C5 provenance and confidence caps | re-run eval; calibration reported |
| 4 | C7 findings, C8 rising terms, C9 coverage | unit tests; one real digest and report reviewed by you |
| 5 | Re-run the developer-tools project on about 150 sampled posts with the new flow; score the 5 fixed questions | acceptance criteria below |
| Later | C10 spot checks, adjudication page in the dashboard | only if Phase 5 shows need |

Estimated total for Phases 1–4: about 8–10 working days of build and test, plus about 1.5 hours of your adjudication time.

## 5. Acceptance criteria
- All existing tests pass; new tests cover each change; the micro-SaaS project's snapshot (counts, classifications, findings, ideas) is identical after migration 006.
- Defaults for `pain_point` and the micro-SaaS project unchanged (golden-output test).
- The evaluation set exists, is locked, and a baseline run is stored.
- After Phases 2–3 the dev and test split meet the section 2.7 targets, or the report states which missed and why.
- Every finding returns author, thread and source counts; none above confidence 0.5 without ≥ 3 threads and ≥ 2 sources, or the warning is recorded.
- The rising-terms list on project 12 contains no URL fragments and says "insufficient baseline" when that is the case.
- The brief shows per-source coverage and the limit notes.
- A sampled batch reports its quotas and caps.

## 6. Not worth building yet
- Embeddings, vector search or clustering by meaning (excluded; the title-token cluster cap is enough).
- A second LLM as automatic judge, or auto-adjudication.
- Automatic comment fetching for every post.
- A general evaluation framework or a drag-and-drop adjudication UI.
- Probability recalibration models.
- Comment-level classification (revisit when a real question needs it).
- New sources.

## 7. Risks and trade-offs
| Risk | Effect | Mitigation |
|---|---|---|
| 60 items is small | wide intervals; easy to over-read | Wilson intervals, locked test split, report lower bounds |
| Claude labelling Claude | optimistic agreement | human adjudication of disagreements plus a random 10 agreements; report the human-verified subset separately |
| Version bump orphans v1 stats | project numbers restart | accepted for project 12 (test labels); `pain_point` untouched |
| Extra context raises cost and latency | slower, dearer batches | two-pass design; comments opt-in with a fetch budget; cost is a measured metric |
| Archive comments incomplete for posts under 3 days old | deep pass can mislead | `comments_complete` flag shown in context |
| Confidence ceilings feel restrictive | rejected saves | rejection message states the reason and how to raise the ceiling (read more context) |
| In-memory batch map lost on restart | no provenance for that batch | fallback to null with a warning; not a data-loss risk |
| Scope creep | tool grows | each change must map to a metric; section 6 is the stop list |
| Migration 006 is the first schema change since v3 | rollback risk | all additions nullable or new tables; backup before applying; migration tested on a copy |

## 8. Decisions needed from you
1. Approve building C1 first and freezing everything else until the baseline exists.
2. Accept the version bump for `devtool_signal` (project 12 stats restart from zero).
3. Approve the 60-item composition, or change the quotas.
4. Confirm you will adjudicate about 1.5 hours of disagreements (otherwise the reference is Claude-only and weaker).
5. Approve the single comment-fetch budget of about 20 requests when the set is built.
6. Whether `author_role` replacing `promo_risk` and `is_self_promo` is acceptable, since it removes two existing fields.
