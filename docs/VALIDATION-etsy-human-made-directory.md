# Validation: "static directory of verified human-made Etsy shops" (idea 2) and the overlay extension (idea 1)

Date: 2026-12-19. Method: web search plus page reads (no paid tools, no search-volume data). Everything below is from third-party
reporting unless stated; Etsy's own pages returned HTTP 403 to the fetcher, so Etsy's policy text is **unverified first-hand**.

## Verdict
**Worth a cheap, time-boxed test; not yet worth a real build.** The pain is real and still unsolved on the buyer side, but three
things cap the upside: Etsy is moving on the problem itself, a few small substitutes already exist, and verification is hard.

## What exists already (competition and substitutes)
| Thing | What it is | Gap it leaves |
|---|---|---|
| Benable lists (e.g. "authentic handmade watercolor artists on etsy", "hand painted no AI clipart") | Small community-made curated lists; one states it excludes shops mixing AI and traditional art | Tiny, per-niche, not searchable as a whole, no verification method published |
| Etsy "Keep Commerce Human" featured page | Etsy-run editorial collection | Editorial, not an AI-free guarantee (could not read the page: 403) |
| Fybe (fybe.art) | New marketplace banning AI goods and drop-shipping, human moderators; opened to vendors Aug 2026 | A separate marketplace, not a directory of Etsy shops; no independent traction data found |
| MadeByHuman badge (Product Hunt) and similar "human-made" badges | Self-applied or paid badges for creators | Hackaday commenters: nothing stops misuse; no directory behind it |
| "Is Etsy Legit? AI Image Detector & Dropshipping Checker" (Chrome extension) | Combines 30+ signals into a 0-100 trust score per listing | Scores listings; does not filter or curate. **Directly overlaps idea 1** |
| Buyer how-to guides (SlashGear etc.) | Tips: check disclosures, reviews, process videos | Manual effort; no list |
No dedicated, maintained directory of verified non-AI Etsy shops turned up in these searches.

## What Etsy is doing (risk that the problem gets solved at the source)
- Oct 22, 2026 update, per Digital Commerce 360, Fortune, Digital Trends: AI-generated patterns/recipes banned; every listing needs at
  least one unedited photo of the real item; bot-made listings prohibited; AI use must be disclosed; detection at upload now,
  extended to existing listings "over time"; **buyers get an option to flag suspected AI listings**.
- **No buyer-facing AI/human filter or label was reported**, and none was reported as planned. One consultant claimed Etsy is
  testing human-made badges (single source, unverified).
- Fortune: a professor *proposes* a certified-handmade tier with buyer filtering; "his recommendation, not an Etsy program".
- Sellers say disclosure is rarely enforced. My read: Etsy will tighten rules and detection, but a verified-handmade filter is hard
  for them (verification at scale), so a buyer-side gap likely persists for a while. That is inference, not sourced.

## Demand signals
- Reddit (our data): ~12+ buyer threads in three weeks asking for non-AI artists; the biggest had 97 comments with ~12 sellers
  posting shop links. All from r/Etsy, one season (Christmas gifting).
- Press: seller losses are widely reported (e.g. Digital Trends, Sept and Oct 2026), but there is **no figure for the AI share of
  Etsy listings**. A claim of 150,000 vendor applications to human-only platforms comes from a low-credibility site: ignore.
- **Not measured:** search volume for "non AI etsy shops" and similar. No keyword tool was available. Check Google Trends / a
  keyword tool before building.

## Revenue reality (rough, my arithmetic, not sourced)
- Etsy's affiliate program runs through Awin; Etsy's terms say rates are set case by case. Third parties report ~4% (2% for
  user-generated content); verify in the Awin dashboard. At a $30 order and 4% that is ~$1.20 per sale, so ~$600/month needs ~500
  attributed sales/month. Realistic only with real search traffic.
- Affiliate links must be disclosed to visitors (FTC) and the program can remove affiliates at any time.
- Paid featured slots only make sense once there is traffic. Treat revenue as optional, as the owner said.

## Main risks
1. **Verification/trust**: the whole value is "these shops are really human-made". One AI shop slipping in damages it. Needs a
   published, evidence-based inclusion rule (process photos/video, shop age, reverse-image checks) and fast removal.
2. **Cold start / SEO**: a new static site has no traffic; the Reddit threads are the only obvious seed channel.
3. **Moderation load** (PRs, spam, takedown requests from listed or unlisted shops) is the real ongoing cost.
4. **Etsy ships its own filter/label** and the directory becomes redundant overnight.
5. **Seasonality** (gifting peak) and single-subreddit evidence.

## Cheapest test (about a weekend, no build)
1. Hand-pick 30-50 shops from the existing Reddit threads (the sellers who answered "I don't use AI" with process evidence).
2. Publish them as one static page on GitHub Pages with the inclusion rule written out, plus a "submit a shop" link.
3. Reply in the 5-10 most recent r/Etsy "find non-AI artists" threads linking the page (follow each sub's self-promo rules; disclose it
   is your project).
4. After 2-3 weeks look at: visits, submissions, whether people say it helped, and whether any thread reply gets removed as promo.
**Go** if you get meaningful repeat visits and unsolicited shop submissions; **stop** if traffic stays near zero or Etsy announces a
buyer filter. Keep the site static (maintenance A): data in a YAML/JSON file, build with a static generator, PRs for submissions.

## Idea 1 (overlay extension) after validation
Weaker than before: a trust-score extension already exists, Etsy is investing in detection and flagging, AI-image detection is unreliable
(false flags hurt honest sellers), and it needs weeks of work plus DOM maintenance. If anything, an extension should *consume* the
directory's list (highlight listed shops in Etsy search) after the directory proves demand.

## Not verified
Etsy's own policy pages and "Keep Commerce Human" page (403); Fybe's real traction; features of the Chrome trust-score extension
(not opened); size and quality of the Benable lists; any search-volume data.
