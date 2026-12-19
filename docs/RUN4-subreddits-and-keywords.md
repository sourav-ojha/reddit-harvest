# Run 4: candidate subreddits and keywords

Prepared 2026-12-19 for the fourth mining pass of project `micro-app-ideas`. All 28 subreddits below are recorded as
**candidate** sources in the project (with the reason), so the dashboard Sources tab shows them.

## How this list was made, and what it is worth
- Web searches (guides on finding micro-SaaS ideas on Reddit) gave method, not data: pick 3 to 5 communities, search
  complaint and request phrasing, sort by top and controversial. They named only generic founder subreddits (r/SaaS,
  r/microsaas, r/AppIdeas, r/indiehackers, r/Entrepreneur, r/alphaandbetausers), which I **left out**: they are builders
  talking to builders, the same trap as r/SomebodyMakeThis (rejected in run 1).
- The subreddit picks are my judgement of where people describe manual work or ask for a tool. **They are unvalidated**:
  only existence and member count were checked against the archive (23 requests, all 29 found). Activity, removed-body
  rate and signal are still unknown. Treat the tiers as hypotheses to test, not findings.
- Already rejected with reasons (do not re-mine): accounting, excel, freelance, landlord, msp, printondemand, shopify,
  somebodymakethis, teachers, bookkeeping, homeschool, kdp, podcasting. Already stored: etsy (core), smallbusiness,
  3dprinting, datahoarder.

## Candidate subreddits (members from the archive)
**Tier A, request-style.** People write "is there a tool/app for X". Highest prior for a findable gap.

| Subreddit | Members | Why |
|---|---|---|
| selfhosted | 875k | Local-first, no-account tools fit the near-zero-maintenance goal |
| androidapps | 586k | App requests; check replies for existing free apps |
| iosapps | 133k | App requests, fewer posts |
| software | 387k | "Is there a program that" threads; wide, filter hard |
| chrome_extensions | 55k | Extension requests, direct fit for client-side builds |
| ObsidianMD | 381k | Plugin and workflow gaps; users tolerate DIY |
| Anki | 212k | Add-on and card-making gaps |
| Notion | 477k | Template and automation gaps; template-selling promo |

**Tier B, operators with manual workflows.** Spreadsheets, copy-paste, fee and margin maths.

| Subreddit | Members | Why |
|---|---|---|
| Flipping | 516k | Inventory, fees, profit tracking |
| eBaySellers | 48k | Fee, listing and shipping calculators |
| EtsySellers | 263k | Seller side of the core cluster |
| AirBnBHosts | 29k | Turnover, pricing, messaging chores |
| PropertyManagement | 76k | Rent and maintenance tracking |
| ecommerce | 691k | Store operators; agency promo risk |
| WeddingPlanning | 1.59M | Budget, guest and vendor sheets; seasonal |
| VideoEditing | 535k | Workflow gaps between tools |
| nonprofit | 97k | Volunteer, donor, grant tracking; low budgets |
| ynab | 224k | Paying budget users; import and report gaps |

**Tier C, hobby and niche communities.**

| Subreddit | Members | Why |
|---|---|---|
| DMAcademy | 716k | Tabletop GM tools, often client-side |
| homelab | 1.13M | Self-run tooling culture, overlaps selfhosted |
| HamRadio | 129k | Logging and calculation tools |
| Genealogy | 213k | Records, citations, imports |
| languagelearning | 3.42M | Study-tool gaps; crowded app market |
| ADHD | 2.32M | Task and routine tools; subscription fatigue |
| realestateinvesting | 1.98M | Deal calculators; many exist already |
| sysadmin | 1.36M | Small utilities; vendor-thread noise |
| nursing | 1.15M | Shift and calculation helpers; stay away from clinical content |
| SmallBusinessUK | 86k | smallbusiness audience with UK tax and invoicing |

Dropped before vetting: r/Reseller (2k members, too small).

## Keywords for `search_posts` (scoped to one subreddit at a time: the archive's full-text search needs a subreddit)
Run a few per subreddit, newest 30 to 60 days, not all of them everywhere.

- **Tool-seeking:** "is there a tool", "is there an app", "is there a way to automatically", "looking for software",
  "any alternative to", "does anyone know a free", "what do you use to track", "what do you use for".
- **Manual-work smell:** "manually", "every week i have to", "copy and paste", "i built a spreadsheet", "my spreadsheet",
  "tedious", "takes me hours".
- **Wish and gap:** "i wish there was", "wish it could", "why is there no", "nothing out there", "can't find anything".
- **Price pain:** "too expensive for what it does", "$ a month just to", "subscription fatigue", "would pay for",
  "worth paying".
- **Local-first and privacy:** "without an account", "offline", "don't want to upload", "self hosted alternative",
  "open source alternative".
- **Abandonment:** "no longer maintained", "app was discontinued", "since they changed the pricing".

## Rules of thumb carried over from runs 1 to 3
- Demand needs repeated, independent posts, not one big thread. Look for the same ask in different weeks.
- Check for an existing free solution before scoring (the rubric has `existing_free_solution`).
- Mind removed bodies: skip a subreddit when most bodies are `[removed]`.
- Developers asking "what should I build" are not demand (`is_solicitation`).
- Seeded or promo threads (OP wrote 30% or more of comments, vendor replies) are weak evidence.
