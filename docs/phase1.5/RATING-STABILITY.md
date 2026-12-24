# Rating stability (step C)

Each of the eight dossiers rated three more times. Generated from `data/phase1.5/rating_stability.json`.

- Inputs: all 16 rebuilt requests (rating and objection step) hash-identical to the original calls (prompt `engine-2`).
- Model: Claude Opus 5.6, medium effort, same output limits. Each call a new process with no session. 48 calls, none failed, $1.41 list price.
- Outcomes computed by the unchanged code. Criteria were not touched.

## Every rating

Bands: strong, moderate, weak, unknown. `fatal` is the number of fatal objections.

| # | Problem | Run | problem demand | commercial intent | differentiation | distribution | monetization | maintenance | build fit | core function prohibited | fatal | Outcome |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Finding and cutting good podcast clips | original | moderate | moderate | moderate | unknown | moderate | low | yes | unknown | 0 | RESEARCH FURTHER |
| 1 | Finding and cutting good podcast clips | 1 | moderate | moderate | moderate | weak | moderate | low | yes | unknown | 0 | RESEARCH FURTHER |
| 1 | Finding and cutting good podcast clips | 2 | moderate | moderate | moderate | weak | moderate | low | yes | unknown | 0 | RESEARCH FURTHER |
| 1 | Finding and cutting good podcast clips | 3 | moderate | moderate | moderate | weak | moderate | low | yes | unknown | 0 | RESEARCH FURTHER |
| 2 | Surprise carrier weight charges after sh | original | moderate | moderate | moderate | moderate | weak | low | yes | unknown | 0 | RESEARCH FURTHER |
| 2 | Surprise carrier weight charges after sh | 1 | moderate | moderate | weak | moderate | weak | low | yes | unknown | 0 | REJECT |
| 2 | Surprise carrier weight charges after sh | 2 | moderate | moderate | moderate | moderate | weak | low | yes | unknown | 0 | RESEARCH FURTHER |
| 2 | Surprise carrier weight charges after sh | 3 | moderate | moderate | weak | moderate | weak | low | yes | unknown | 0 | REJECT |
| 3 | Wrongly blocked eBay listings with faile | original | moderate | moderate | moderate | moderate | weak | low | yes | no | 0 | RESEARCH FURTHER |
| 3 | Wrongly blocked eBay listings with faile | 1 | moderate | moderate | moderate | moderate | weak | low | yes | no | 0 | RESEARCH FURTHER |
| 3 | Wrongly blocked eBay listings with faile | 2 | moderate | moderate | moderate | moderate | weak | low | yes | no | 0 | RESEARCH FURTHER |
| 3 | Wrongly blocked eBay listings with faile | 3 | moderate | moderate | moderate | moderate | weak | low | yes | unknown | 0 | RESEARCH FURTHER |
| 4 | Buyers struggle to verify genuinely hand | original | moderate | unknown | moderate | unknown | unknown | low | yes | no | 0 | RESEARCH FURTHER |
| 4 | Buyers struggle to verify genuinely hand | 1 | moderate | unknown | weak | unknown | weak | high | yes | unknown | 0 | REJECT |
| 4 | Buyers struggle to verify genuinely hand | 2 | moderate | unknown | weak | unknown | weak | low | yes | unknown | 0 | REJECT |
| 4 | Buyers struggle to verify genuinely hand | 3 | moderate | weak | weak | unknown | weak | low | yes | unknown | 0 | REJECT |
| 5 | Comparing two spreadsheet lists for matc | original | moderate | moderate | weak | weak | moderate | near_zero | yes | unknown | 0 | REJECT |
| 5 | Comparing two spreadsheet lists for matc | 1 | moderate | moderate | weak | moderate | moderate | near_zero | yes | unknown | 0 | RESEARCH FURTHER |
| 5 | Comparing two spreadsheet lists for matc | 2 | moderate | moderate | weak | weak | moderate | near_zero | yes | unknown | 0 | REJECT |
| 5 | Comparing two spreadsheet lists for matc | 3 | moderate | moderate | weak | weak | weak | near_zero | yes | unknown | 0 | REJECT |
| 6 | Unclear net profit after fees and shippi | original | moderate | moderate | moderate | weak | weak | low | yes | unknown | 0 | REJECT |
| 6 | Unclear net profit after fees and shippi | 1 | moderate | moderate | moderate | weak | weak | low | yes | unknown | 0 | REJECT |
| 6 | Unclear net profit after fees and shippi | 2 | moderate | moderate | moderate | weak | weak | low | yes | unknown | 0 | REJECT |
| 6 | Unclear net profit after fees and shippi | 3 | moderate | moderate | moderate | weak | weak | low | yes | unknown | 0 | REJECT |
| 7 | Not-received claims on orders marked del | original | moderate | moderate | weak | unknown | weak | low | yes | no | 0 | REJECT |
| 7 | Not-received claims on orders marked del | 1 | moderate | moderate | weak | unknown | weak | near_zero | yes | no | 0 | REJECT |
| 7 | Not-received claims on orders marked del | 2 | moderate | moderate | weak | unknown | weak | near_zero | yes | no | 0 | REJECT |
| 7 | Not-received claims on orders marked del | 3 | moderate | moderate | weak | unknown | weak | low | yes | no | 0 | REJECT |
| 8 | Sold items stay listed on other marketpl | original | moderate | moderate | weak | unknown | weak | near_zero | yes | no | 0 | REJECT |
| 8 | Sold items stay listed on other marketpl | 1 | moderate | moderate | weak | unknown | weak | low | yes | no | 0 | REJECT |
| 8 | Sold items stay listed on other marketpl | 2 | moderate | moderate | moderate | unknown | weak | low | yes | no | 0 | RESEARCH FURTHER |
| 8 | Sold items stay listed on other marketpl | 3 | moderate | moderate | moderate | unknown | weak | low | yes | no | 0 | RESEARCH FURTHER |

## Flip rates

*Unstable*: the runs do not all agree. *Pairwise*: share of run pairs that differ.

| Dimension | Unstable dossiers, 3 repeats | Pairwise | Unstable, original + 3 | Pairwise |
|---|---|---|---|---|
| problem demand | 0 of 8 | 0/24 = 0% | 0 of 8 | 0/48 = 0% |
| commercial intent | 1 of 8 | 2/24 = 8% | 1 of 8 | 3/48 = 6% |
| differentiation | 2 of 8 | 4/24 = 17% | 3 of 8 | 11/48 = 23% |
| distribution | 1 of 8 | 2/24 = 8% | 2 of 8 | 6/48 = 12% |
| monetization | 1 of 8 | 2/24 = 8% | 2 of 8 | 6/48 = 12% |
| maintenance | 2 of 8 | 4/24 = 17% | 3 of 8 | 10/48 = 21% |
| build fit | 0 of 8 | 0/24 = 0% | 0 of 8 | 0/48 = 0% |
| core function prohibited | 1 of 8 | 2/24 = 8% | 2 of 8 | 6/48 = 12% |
| **Outcome** | 3 of 8 | 6/24 = 25% | 4 of 8 | 14/48 = 29% |

## Product concept rated

The rating call writes the product concept itself, then rates it. So identical inputs can still rate a different product.

| # | Original | Repeat 1 | Repeat 2 | Repeat 3 |
|---|---|---|---|---|
| 1 | A local desktop app for podcasters who already use auto-clippers: import a finished episode plus optional rough timestamps, get a transcript-based shortlist whose cuts snap to complete sentences, adjust by text, export clips. One-time price, no per-minute credits. | A one-time-price desktop app for podcasters: import a finished episode plus optional rough timestamps, transcribe locally, propose clips whose start and end snap to complete sentences, adjust by clicking transcript text, export cut files. | A desktop app for podcasters already using OpusClip or CapCut: load a long episode plus optional rough timestamps, get a transcript-based shortlist whose cuts snap to complete sentences, adjust by text, and export clips. One-time price, local processing. | A one-time-purchase desktop app for podcasters: drop in a long episode plus optional rough timestamps, transcribe locally, and get candidate clips whose start and end snap to complete sentences, exported as files or an edit list for CapCut or Premiere. |
| 2 | A local, one-time-purchase tool for eBay and other non-Shopify sellers: import an adjustments CSV plus orders, attach scale and packing photos per order, and generate a carrier-specific dispute packet with a saved claim log. The seller files it. | Offline desktop or in-browser tool for eBay sellers: import the adjustments export and order list, attach packing and scale photos per order, flag implausible weights, save claim status, and export a ready-to-submit dispute packet the seller files personally. | A local browser or desktop tool for eBay and own-shop sellers: import label and adjustment CSVs, attach scale and packing photos per order, flag implausible charges, export a dispute packet, and save claim status locally. | A local, client-side tool for eBay sellers: import the label or adjustment CSV, attach a scale and dimension photo to each order, flag suspicious adjustments, and export a ready-to-submit dispute packet with a saved claim log. The seller files the dispute. |
| 3 | A client-side web tool for eBay sellers: paste a blocked or removed listing and eBay's notice, get the likely trigger words, matching policy, safer wording, and an evidence-checklist appeal letter with escalation steps. No eBay API connection, no reinstatement promise. | A paste-in web tool for eBay sellers with a removed or blocked listing: it takes the takedown notice and listing text, identifies the likely trigger, and produces a policy-cited appeal, evidence checklist, relist wording and escalation steps. No eBay API connection. | A client-side web tool where an eBay seller pastes the removal notice and listing text, and gets the likely trigger term, a compliant rewrite and an evidence-based appeal packet with escalation steps. No eBay API connection. | A client-side web tool where an eBay seller pastes a removed listing and eBay's notice, and gets the likely trigger wording, the matching policy exception, an evidence checklist and a ready-to-send appeal with escalation steps. No eBay API connection. |
| 4 | A human-vetted, static directory of a few hundred makers who document that they work without AI, starting with one niche (custom pet and memorial portraits), linking to their Etsy shops. No extension, scraping or fake-shop labels. | A browser extension for Etsy shoppers that, on click, checks the open listing on the shopper's device: reverse-image search links, shop-signal checklist, a prewritten question for the seller, and evidence shown instead of a "fake" verdict. | A small browser extension for Etsy shoppers that runs a guided check on the open listing when clicked (reverse image search links, shop signals, a ready-made question to the seller) and shows evidence, not a verdict. One-time unlock. | A browser side panel for Etsy shoppers that, on click for one open listing, guides a quick authenticity check: reverse image search links, seller warning signs, and a ready-made message asking the maker for proof. No scraping, no automated verdict. |
| 5 | A browser-only page where non-expert Excel users drop two files, pick the key column, and get missing, changed and matching rows flagged, aligned or removed in a downloadable Excel file. Files never leave the computer; preview is free, export is a one-time purchase. | A browser page where Excel users drop two files, pick a key column, and download a workbook with rows aligned and marked missing, matched or changed, or with both copies of duplicates removed. All processing stays on the user's device; one-time payment unlocks export. | A browser page where Excel users drop two files or sheets, pick a key column, and download one Excel workbook with matched, missing, changed-quantity and both-duplicates-removed rows. All processing stays on the user's device; no install. | A browser page where Excel users drop two files, pick a key column, and download one workbook with rows aligned and marked missing, changed or duplicated. Files are processed locally with no install or upload. |
| 6 | A client-side web calculator for US eBay sellers: enter packed weight and dimensions, promotion rate and item cost; see expected net, minimum price, and a warning when an extra inch or ounce raises postage. Uses an editable rate table. | Client-side eBay US pre-listing calculator: enter packed size, weight, item cost and promotion rate; see net payout, minimum price, and a warning when slightly larger or heavier packaging raises postage. Uses a dated rate table or seller-entered postage, with a one-time unlock. | A client-side eBay US pre-listing calculator: enter packed weight, dimensions, item cost, promotion rate and target profit; get net, minimum price, and a warning when an extra inch or few ounces crosses a postage tier. Manual entry, one-time unlock. | A client-side web calculator for US eBay resellers: enter packed weight, dimensions, item cost and promotion rate; see net profit, minimum price, and how close the package is to the next postage tier. One-time paid unlock for saved presets. |
| 7 | A client-side tool for small eBay and own-shop sellers: paste order, tracking and messages, get a platform-specific response checklist, buyer messages and a formatted evidence PDF to submit manually. No account integrations. | A client-side web tool for eBay and own-shop sellers: paste order and tracking details, get a deadline checklist, buyer reply messages and a print-ready evidence PDF for a delivered-but-not-received claim. No platform integrations or stored buyer data. | A client-side web tool for small eBay and own-shop sellers: paste tracking and order details, get deadline guidance, a buyer reply and a formatted evidence PDF to submit manually. No platform APIs or stored buyer data. | A client-side evidence-pack builder: the seller pastes order, tracking, delivery photo and messages, picks eBay or own-shop chargeback, and gets a deadline checklist, a buyer reply and a formatted rebuttal PDF to submit manually. No API integrations. |
| 8 | A phone-friendly, offline-capable web app: save each item with its listing links (Facebook Marketplace, OfferUp, eBay, Poshmark). Tap "sold" to get a one-by-one checklist that opens each remaining listing to end, with reminders until all are ticked. No scraping or automation. | A phone-friendly web app for resellers mixing eBay with Facebook Marketplace and OfferUp: save each item's listing links once, tap "sold", and get a checklist opening every remaining listing to end by hand. No scraping or marketplace automation. | A phone-friendly web app where hand-updating resellers store each item's listing links; one tap on 'sold' opens every remaining listing to end manually, tracks unfinished delists and offers a paste-ready 'sold' reply. No marketplace automation or data collection. | A phone-friendly web app where a reseller saves each item with its listing links (eBay, Poshmark, Facebook Marketplace, OfferUp). Tapping "sold" opens each remaining listing in turn to end, with a checklist and reminders until all are confirmed down. No marketplace automation or scraping. |
