# Plan v2: from "data store" to a research workspace

**Status (2026-12-19): phases A, B, C and D are built** (see BUILD-NOTES.md, "v2 phases A and B" and "v2 phases C and D"). The engine improvements listed under phase D (recall audit, clustering, spot-check queue, comment-level insights) are not built.

Date: 2026-12-19. Trigger: owner feedback after runs 1-3 and the first look at the dashboard.

## 0. What the owner said, and what it means
1. *"The dashboard and UI is very minimal, does not have enough info, does not feel useful."* The current UI is Datasette with
   canned queries: tables, not answers. It shows rows, not "where do I stand, what did we learn, what do I do next".
2. *"Add subreddits into projects so next time we continue the research we know them."* Today a project is a name and a question.
   The subreddits we vetted, the ones we rejected and why, the sync state: all of that lives in chat history, not in the system.
3. *"Classification by Claude is not just categories: we need valuable information out of the research: tags for each item, for each
   project a short summary, notes, action items."* Today Claude writes labels (a fixed schema) and one free-text note per run.
   Nothing turns a pile of labelled posts into findings, a project summary, or next steps.
4. *"What else can I do with such a system?"* See section 7.

Core shift: **a project becomes the unit of memory.** Everything Claude learns lands in a project (sources, findings, tags,
summary, actions), and a new session can *resume* a project from a single call instead of rediscovering it.

## 1. Gaps in what exists (verified in the database, 2026-12-19)
- `projects`: id, name, question. No goal, status, summary, last activity.
- `project_items`: 4 + 1 + 6 subreddit rows across three projects, with no role (core/candidate/rejected), no reason, no yield.
- `notes`: one free-text blob per run. Not structured, not searchable by type, no action items.
- Tags: only `project_items.tags` (a text column nobody filled) and enum labels in classifications. No tags on posts and comments in general.
- The 15 subreddits we mined have no record of how useful they were (e.g. Bookkeeping: 79% removed bodies, unusable). Next run would
  have to rediscover that.
- Dashboard: 28 canned queries, 7 write forms. No project home, no post page, no tag filtering, no charts, no "what needs attention".

## 2. Data model additions (migration 003; additive, nothing existing is dropped)
| Table / change | Purpose |
|---|---|
| `projects` += `goal`, `status` (active/paused/done), `summary_md`, `updated_at`, `last_reviewed_at` | a project has a goal and a living summary |
| `project_subreddits(project_id, subreddit, role core\|candidate\|rejected, why, added_by, added_at, last_synced_at, posts_stored, positives, removed_ratio, yield_note)` | **the memory of where to look**; rejected subs keep their reason so we never redo that work |
| `tags(id, name, color)` + `item_tags(item_kind, item_id, tag_id, project_id?, added_by, created_at)` | free-form tags on any post/comment/idea/finding, optionally scoped to a project; Claude and the owner can both tag |
| `findings(id, project_id, type signal\|pain\|competitor\|quote\|trend\|risk\|question, title, body_md, why_it_matters, confidence, status new\|confirmed\|rejected, created_by, created_at)` + `finding_evidence(finding_id, kind, ref_id, quote)` | the **valuable output** of research: a takeaway with evidence, not a label |
| `action_items(id, project_id, title, detail, status todo\|doing\|done\|dropped, priority, due, owner you\|claude, related_finding_id?, related_idea_id?, created_at, done_at)` | next steps that survive between sessions |
| `project_summaries(id, project_id, version, summary_md, key_findings_json, open_questions_json, created_at)` | versioned summaries: "what changed since last time" |
| `entities(id, kind tool\|competitor\|price\|persona\|term, name)` + `entity_mentions(entity_id, item_kind, item_id, sentiment?, quote?)` | competitor and tool map built from what people actually name and say |
| `activity_log(project_id, ts, actor, what, detail)` | timeline of every run, sync, summary, status change |
Ideas stay as they are, but get `project_id`, tags, linked findings and linked action items (validation steps become actions).

## 3. What Claude produces now (the "insight pass")
After classification batches, Claude runs a short, bounded **insight pass** per project and saves, through new MCP tools:
1. **Per item (post/comment):** tags (free-form, reuse existing tags first), a one-line *takeaway* ("so what"), an exact quote, entities
   (tools, competitors, prices), and a `worth_acting_on` flag. Stored as tags + a classification of type `insight_v1` (still schema-validated).
2. **Per cluster:** a **finding** card: title, why it matters, confidence, counter-evidence, evidence links with quotes.
3. **Per project:** a **summary** (what we know, what is uncertain), **open questions**, and **action items** (validate X, fetch Y,
   ask Z, build W), each tied to a finding or idea.
4. **Per source:** a one-line yield note for each subreddit (signal rate, removed-body share, seeded-thread suspicion) and a role.
The rubric tells Claude to prefer reusing existing tags, to attach evidence to every finding, and to list what it could *not* verify.

## 4. MCP tools to add (about 14; the 32 existing ones stay)
`project_create(goal)`, `project_update(status, goal)`, `project_add_subreddits(items: name, role, why)`, `project_sources`,
`tag_items(item_ids, tags)`, `list_tags`, `finding_add / finding_update`, `action_add / action_update / action_list`,
`project_set_summary(summary_md, key_findings, open_questions)`, `entity_add_mentions`, and the most important one:
**`project_brief(project)`**, one call that returns goal, latest summary, sources by role with yield, top findings, open actions, stale or
unsynced sources and the unclassified backlog. Starting a session with "continue project X" calls this first.
Also `project_next_steps(project)`: concrete suggestions (sync these 3 subs, classify these 40 posts, validate this idea).

## 5. Dashboard v2 (stage B: a small custom app; Datasette stays at /raw for ad-hoc SQL)
Stack: FastAPI + Jinja + htmx, one small chart library served locally. Loopback only, CSRF token on every write, same single `harvest dashboard`
command. No LLM key: "Ask Claude" buttons queue requests that Claude picks up (already how the request queue works).

| Page | What it shows |
|---|---|
| **Home** | project cards (goal, status, summary snippet, counts, last activity), a "needs attention" strip (failed syncs, large unclassified backlog, actions due, stale sources), activity feed |
| **Project > Overview** | summary and open questions, key findings, open actions, source health, a "continue research" panel (brief + next-step suggestions) |
| **Project > Sources** | subreddits as a table: role (core/candidate/rejected), why, posts stored, positives, removed %, last sync, yield bar; add or change a source, sync now, mark rejected with a reason |
| **Project > Posts** | filterable by tag, label, score, subreddit, date; shows takeaway and tags inline; bulk tag, bulk skip |
| **Project > Findings & Ideas** | cards with confidence, evidence drawer (quote + link), counter-evidence; ideas board by status with a score breakdown |
| **Project > Actions** | todo / doing / done board, owner (you or Claude), due date |
| **Project > Log** | timeline of runs, summaries (with diff of versions), notes |
| **Post page** | full text, comment thread, tags (editable), Claude's takeaway, labels, linked findings and ideas, link to Reddit |
| **Subreddits** | all known subs: size, activity, removed %, which projects use them, yield history |
| **Search** | full-text over posts, comments and findings, with tag and project facets |
| **Trends** | posts per day, signal rate, tag and entity counts over time, rising phrases |
| **Sync & health** | watches, runs, source breakers, request queue |
A mockup of the Project page is in the chat for review before anything is built.

## 6. Phases (each ends in something usable)
| Phase | Scope | Result |
|---|---|---|
| **A. Memory** | migration 003, repo + service + MCP tools, rubric update, backfill of the 3 existing projects (sources with roles and reasons from runs 1-3, notes converted to summaries and findings, ideas linked) | a new session can `project_brief` and continue; data is structured |
| **B. Dashboard core** | Home, Project overview / sources / posts / actions, Post page | the UI becomes useful day to day |
| **C. Insight UX** | findings and ideas boards, search, subreddit explorer, sync and health pages, tag editing | review and curate Claude's output |
| **D. Intelligence** | trends charts, entities (competitor map), weekly digest, export | the system starts giving answers you did not ask for |
Tests: repo and service tests as before, plus page smoke tests (every route returns 200 on a fixture DB, writes require the CSRF token).

## 7. What else this system makes possible (opportunities)
1. **Idea pipeline with validation:** `new -> validating -> building -> shipped`, each stage with a checklist and evidence log. The Etsy
   validation we did by hand becomes a repeatable playbook (existing solutions, Etsy policy, search demand, cheapest test).
2. **Competitor and pricing map:** which tools people name, what they complain about, what they pay. Useful for positioning and pricing.
3. **Voice-of-customer bank:** tagged exact quotes you can reuse in landing pages, outreach, FAQ and ad copy; plus the questions people
   keep asking, which are content and SEO topics.
4. **Recurring radar:** weekly watches plus a digest ("3 new pain points this week in these subs, 1 rising"). A niche newsletter or a
   paid report is a possible product.
5. **Validate your own product:** point it at the subreddits of your target users after launch to see what they say about you and rivals.
6. **Beyond ideas:** market research for any topic, hiring and salary signals, content planning, learning what beginners struggle with,
   customer-support themes, trend spotting.
7. **More sources behind the same store:** Hacker News, Stack Exchange, GitHub issues, Product Hunt and app-store reviews as adapters; then
   one pain-point search across all of them.
8. **Reports and sharing:** a one-page research report per project (markdown, or a shareable page), export to Obsidian or Notion, CSV.
9. **Distribution:** the same data shows where a niche gathers (which subs, which threads), which helps you launch and test a product.
(Anything that contacts people, e.g. replying in threads, stays a manual step with the subreddit's rules respected.)

## 8. Improvements to the engine itself
- Seeded-thread detector (original poster dominating replies, vendor pitches): it would have caught the podcast and homeschool threads.
- Recall audit: sample the auto-skipped posts each run and report how many real pain points were missed.
- Per-subreddit **yield score** (positives per 100 posts, removed share, seeded suspicion) so source choice is evidence-based.
- Cluster similar pain points automatically (keyword overlap first, optional local embeddings later) so recurrence is counted for you.
- Classification quality check: a spot-check queue where you confirm or correct 20 random Claude labels, with an agreement rate on the dashboard.
- Comment-level classification (only post-level exists) and thread-level summaries for long threads.
- `find_subreddits` suggestions from what posts in a project mention (crossposts, "try r/x"), so source discovery compounds.
- Scheduled playbooks: "every Monday sync core sources, classify new items, write the weekly digest".
- Backup and export command; retention policy for deleted or removed content; SQLite stays until size or concurrency forces a move.

## 9. Decisions needed
1. **UI approach:** custom app (recommended: Datasette cannot do project pages, tag editing or boards) vs keep extending Datasette.
2. **Tags:** free-form with suggestions from existing tags (recommended) or a controlled list.
3. **Findings vs ideas:** keep ideas as a special kind of finding (recommended: findings of type `pain`, promoted to ideas) or separate.
4. **Insight pass cost:** every classification batch ends with an insight pass (richer, more tokens) vs only when you ask (cheaper).
   Recommended: on by default for a project, skippable.
5. **Backfill:** OK for me to convert the three existing runs into structured sources, findings and summaries?
6. **Order:** A then B (recommended), or dashboard first with fake data?
