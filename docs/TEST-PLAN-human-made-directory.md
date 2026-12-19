# Test plan: "human-made Etsy shops" directory (idea 2)

Status: **draft, nothing published or posted.** Assets live in `experiments/human-made-directory/`.
Why: see [VALIDATION-etsy-human-made-directory.md](VALIDATION-etsy-human-made-directory.md). Goal of this test: learn whether
people actually use a hand-checked list, before spending real build time. Cost: $0 and about one weekend of the owner's time.

## 1. Hypotheses and what would change our mind
| # | Hypothesis | Measured by |
|---|---|---|
| H1 | Buyers who ask "where are the non-AI artists?" will click a list when handed one | unique visitors from Reddit links; replies saying it helped |
| H2 | Honest sellers will opt in and send evidence unprompted | submissions (issues) per week; opt-in rate of the 47 seeded candidates |
| H3 | Reddit communities tolerate it (not removed as self-promo) | removed replies, mod messages |
| H4 | The list stays useful without Etsy shipping its own filter | watch Etsy announcements during the test |

**Proposed thresholds (my defaults, owner to adjust before starting):**
- **Go** (build a real v1, maybe a search UI): >= 300 unique visitors AND >= 10 unsolicited submissions AND >= 3 buyer comments
  saying it helped, within 3 weeks.
- **Stop**: < 50 unique visitors and 0 unsolicited submissions after 3 weeks, OR Etsy announces a buyer-facing AI filter/label,
  OR the first 2 Reddit replies are removed as promo and mods say no.
- Anything in between: one iteration (better seeding, different threads), then decide.

## 2. Inclusion rule v0 (published on the page)
Listed only if: (1) the owner opted in; (2) the shop states it uses no generative AI for products or listing photos;
(3) we saw process evidence (WIP photos, video, timelapse, consistent portfolio history); (4) the shop is real and active.
Removal on any credible report, no questions asked. The page says plainly it is checked by people and can be wrong.
`build.py` refuses to publish a shop without opt-in, evidence, a name and a verification date.

## 3. Seed list
- `shops.yaml` (local only, git-ignored; `shops.example.yaml` is the committed template) holds **47 candidates** extracted from stored r/Etsy threads (shop links people posted themselves when asked
  to showcase). **10** state "no AI" explicitly in their comment; the rest only describe handmade work.
- All are `status: candidate`. None is listed publicly until: opt-in received, evidence collected, an owner check done.
- Only the shop URL, the thread permalink and a yes/no flag were kept; no usernames, no comment text copied.
- Honest limit: these are **self-claims**. The tooling here cannot open Etsy (it returns 403 to fetchers), so evidence checking
  is a manual step for the owner (open the shop, look at process photos, listing photos, shop history).

## 4. Steps and timeline
**Day 0-1 (about 2-3 h): setup**
1. Create a public GitHub repo (name TBD) and enable Pages from `/docs`. Set `REPO_ISSUES_URL` in `build.py`.
2. Add an issue template `submit-shop.md` from `TEMPLATES.md` section 3.
3. `python build.py --preview-candidates` to look at it locally; `python build.py` for the real page (empty until verified).

**Day 1-3 (about 3-4 h): verify**
4. Start with the 10 explicit "no AI" shops. Open each shop; look for process photos/video and real shop history; record 1-2 evidence
   lines. Only then ask for opt-in (template 2, reply under their own comment, 5 per day at most).
5. When a shop opts in and passes: fill `name`, `category`, `evidence`, `verified_on`, `optin: true`, `status: verified`.
   Target 15-30 verified shops before announcing; fewer is fine if they are good.

**Day 3-4: announce (once)**
6. Check the rules of r/Etsy and each target sub. Reply in the 5-10 most recent buyer threads asking for non-AI artists, using
   template 1, disclosing it is your own project. Stagger over several days, not all at once. Do not post anywhere that bans it.

**Week 1-3: measure**
7. Weekly note in `metrics.md` (below): GitHub traffic insights (views, uniques, top referrers; only keeps 14 days, so copy it
   weekly), issues opened, replies and removals, any mod message.
8. Keep the page static. No analytics script (adds a third party). If traffic is too small to read, that is itself the answer.

**Day 21: decide** against section 1; write the outcome into the idea cards (`idea_upsert` notes) and `docs/`.

## 5. What to track (copy into `metrics.md`)
| Week | Unique visitors | Top referrer | Submissions | Opt-ins / asked | Replies posted | Removed | Buyer comments saying it helped | Notes |
|---|---|---|---|---|---|---|---|---|

## 6. Risks and how this test handles them
- **Trust damage from one bad listing:** only opt-in + evidence; a visible removal path; wording says "checked by people, can be wrong".
- **Reddit self-promo rules:** disclose, one reply per thread, staggered, delete on request. Read each sub's rules first.
- **Listing shops without consent:** never; candidates stay private until opt-in.
- **Affiliate / FTC:** none in the test. Revisit only after traffic exists (Etsy affiliate runs through Awin; terms vary).
- **Seasonality:** the evidence comes from Christmas gifting. A weak result in January may be partly seasonal; note it.
- **Etsy ships its own filter:** that is the stop signal, not a failure of the test.

## 7. What I can and cannot do for this test
- Can: keep `shops.yaml` and the page build tested; refresh candidates from newly synced threads; draft replies for specific threads;
  update idea cards with the outcome.
- Cannot / should not: open Etsy shops to verify them (403), post on Reddit, create the GitHub repo, or send anything on your
  behalf without you reading it first.

## 8. Decisions needed from the owner before Day 0
1. Repo name and whether to use your own GitHub identity or a project account.
2. Are you comfortable disclosing it on Reddit as your project (recommended)?
3. Thresholds in section 1: keep or change?
4. OK to skip analytics (use GitHub traffic insights only)?
