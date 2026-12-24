"""Build the claim adjudication report from the stored verification results. Run from the project root:
  python3 docs/phase1.5/scripts/make_adjudication.py
Reads only. Claim, URL, excerpt and checker output are copied from claim_checks.json; page quotes are checked against the stored page text.
Category, evidence note and suggested disposition below are the reviewer's proposals, not decisions."""
import collections, glob, hashlib, json
from pathlib import Path

DATA, OUT = Path("data/phase1.5"), Path("docs/phase1.5/private/CLAIM-ADJUDICATION.md")
rows = json.loads((DATA / "claim_checks.json").read_text())
pages = {}
for p in glob.glob(str(DATA / "work/pages/*.json")):
    d = json.loads(Path(p).read_text())
    pages[d["url"]] = (d, p)
report = Path("data/reports/run-0002.md").read_text().splitlines()
flat = lambda s: " ".join(s.split())

CATEGORIES = {"FE": "Factual error: the page says otherwise, or a material qualifier is missing",
              "UI": "Unsupported inference: the claim adds a conclusion or generalisation the page does not state",
              "RF": "Retrieval or extraction failure: the page was not obtained. Says nothing about whether the claim is true",
              "IV": "Inconclusive verification: this check cannot settle it (absence, search results, evidence on another page, checker limits)"}

# (problem, ref): category, evidence note, [verbatim page quotes], suggested disposition
A = {
 (1,"E4"): ("FE", "The claim says no monthly credit allowance was shown. The page shows one for Starter.", ["$15 billed monthly 150 credits per month"], "correct"),
 (2,"E8"): ("FE", "The claim says the review describes charges found, not refunds won. The review says refunds were recovered; it gives no refunded amount.", ["We were able to contest many of them and successfully recover refunds."], "correct"),
 (2,"E9"): ("FE", "Page shows totals per period and a list of recent adjustments. It does not show totals by carrier or by order. The claim came from a search summary; the listing was since retrieved.", ["last 30 days, 90 days or 12 months, with a list of recent adjustments by order, carrier, date and amount"], "correct"),
 (3,"E4"): ("FE", "Yearly prices are shown as a Christmas offer, but the claim presents them beside 'regular' prices without saying so. The checker was wrong that $26.90 is missing: it is on the page. No VeRO mention in the stored text (absence, not provable from a static fetch).", ["PRO+ $26.90 /month $59.90 $322.80 billed annually", "*Stay subscribed and keep the Christmas price"], "correct"),
 (5,"E2"): ("FE", "The price is per year; the claim says 'starting price of EUR 49' with no period. 'Free version' appears only as a comparison-table label; the price block shows a free trial.", ["Starting Price €49.00 Flat Rate / year Free trial", "€49.00 year Free version Free trial"], "correct"),

 (1,"E13"): ("UI", "One vendor's alternative page is shown. 'Vendors' (plural), 'contested by several' and search targeting are not.", ["The Opus Clip alternative built for podcasts"], "downgrade confidence"),
 (2,"E2"): ("UI", "Both prices are on the page. 'Low price anchor' is a judgement with no comparison on the page.", ["Personal · $19 Office & Team · $99"], "retain with qualification"),
 (2,"E13"): ("UI", "One seller's thread. 'Sellers' in general, and forum answers or search as a route to them, are not shown.", ["How Can I Dispute an Incorrect FedEx Shipping Weight Adjustment? Unable to Reach eBay Support"], "downgrade confidence"),
 (2,"E14"): ("UI", "The recovery range is on the page. 'A small sum that limits willingness to pay' is the engine's own conclusion, and the same vendor page says the opposite (vendor marketing, so weak counter-evidence).", ["Parcel auditing almost always pays for itself. Most shippers recover 1% to 5% of their parcel spend"], "downgrade confidence"),
 (3,"E7"): ("UI", "One freelancer's gig. 'A paid market' needs more sellers or sales; no order count in the stored text. The claim already says volume was not verified.", ["MC999 Suspension Appeal Letter ₹2,926.55"], "downgrade confidence"),
 (3,"E11"): ("UI", "One thread. A general pattern and a route through search are not shown.", ["How to escalate an eBay appeal effectively?"], "downgrade confidence"),
 (3,"E13"): ("UI", "The quote is on the page. 'A tool cannot make eBay restore a listing' is reasoning, sound but not a page fact. The page also mentions mediation.", ["we consider our initial decision to be correct", "you may have the option to initiate mediation"], "retain with qualification"),
 (4,"E15"): ("UI", "The article exists. That it is search content meant to reach shoppers is inferred.", ["How to Spot AI-Generated Listings on Etsy"], "retain with qualification"),
 (5,"E8"): ("UI", "Windows-only is shown. The admin-rights note appears on the Personal edition only; Excel on the web and locked-down computers are inferred.", ["for Windows only; requires admin rights to install"], "retain with qualification"),
 (5,"E16"): ("UI", "Page shows one free tool. Which sites lead search results, and that search is the main route, cannot be shown by it; no search results were stored.", ["Free online tool to compare two lists and find matches, differences, and unique items"], "remove the search-ranking sentences; keep the free tool"),
 (6,"E13"): ("UI", "One thread with one comment. That the audience gathers there is inferred.", ["Putting eBay Fees & Ad Rates Into Perspective (Real-World Seller Math)"], "downgrade confidence"),
 (6,"E14"): ("UI", "Page is Wise's own calculator. The result count, the other companies and 'crowded' came from a search that was not stored.", ["eBay Fee Calculator US"], "remove, or retry with a saved search result"),
 (7,"E14"): ("UI", "Usage charges are shown for one app (Disputifier). Calling the apps direct rivals and generalising their pricing go beyond this page.", ["Free to install. Additional charges may apply."], "retain with qualification"),
 (8,"E7"): ("UI", "Price and features are on the page. 'Sets a low price ceiling' is a judgement.", ["$14.99 Per month, billed monthly Unlimited Items All Marketplaces Sale Detection and AutoDelisting"], "retain with qualification"),
 (8,"E11"): ("UI", "Meta's term is on the page. Applying it to Marketplace sale detection is an interpretation; the page does not name Marketplace.", ["without first obtaining Meta's express written permission"], "retain with qualification"),
 (8,"E16"): ("UI", "Only Crosslist's own roundup is shown. Competition among vendors in search and 'crowded for a solo entrant' are not.", ["Best 10 Cross Listing Apps in 2026 for Resellers"], "downgrade confidence"),

 (1,"E2"): ("IV", "This page never mentions markers. Live markers are on a different Riverside page cited as E1 of the same problem; the checker saw one page only.", ["An AI clip maker that actually picks your video's highlights automatically."], "retain with qualification: cite E1 too"),
 (2,"E5"): ("IV", "INR prices are on the page. 'From $29' is attributed to search results, which were not stored. The 14-day trial line sits before the Pro block; Pro's own trial is not clearly shown.", ["14-day free trial Pro ₹7,328.32 INR / month"], "remove the $29 figure; retry Pro trial"),
 (4,"E3"): ("IV", "The page says title, description and photo are inspected. Whether title gives a 'signal' and what 'separate' refers to are matters of reading.", ["Only inspects the active listing title, description, and main photo"], "retain with qualification"),
 (5,"E1"): ("IV", "Matching by identifier is shown. 'Nearly the proposed product' compares with a concept the checker was never given.", ["select a unique identifier column like employee ID or invoice number for row matching"], "retain as inference, not as an external fact"),
 (5,"E7"): ("IV", "99 is the Business price here. The claim also reports another Ablebits page with Personal at 99; that page was not cited, so it was not checked.", ["requires admin rights to install 49 49 Buy now Business edition", "Note : for Windows only 99 99 Buy now"], "remove the other-page sentence, or retry with its URL"),
 (5,"E14"): ("IV", "The built-in feature is described. 'At no extra cost' is not written on the page; it follows from being built in.", ["Conditional Formatting > Highlight Cells Rules > Duplicate Values"], "retain"),
 (6,"E1"): ("IV", "The calculator's fields are on the page. 'Covers most of the proposed function' compares with a concept the checker was never given.", ["Desired Profit"], "retain as inference, not as an external fact"),
 (6,"E2"): ("IV", "No 'weight' or 'dimension' in the stored text. A static fetch cannot prove a form lacks a field. 'Looked up and typed in' is inferred.", ["US eBay Shipping Calculator"], "retry in a browser; keep as an observation"),
 (7,"E15"): ("IV", "The thread is about exactly non-receipt despite confirmed delivery; the checker did not know what 'this exact problem' meant.", ["they never received an item, even though USPS tracking confirms it was delivered"], "retain"),
 (8,"E1"): ("IV", "Both channels are listed. 'Local pickup' is general knowledge, not page text.", ["Facebook Marketplace Cloud (US), Extension (Others)"], "retain with qualification"),
 (8,"E10"): ("IV", "This page shows only List Perfectly's position. Crosslist's table listing Vinted is on the page cited as E1 of the same problem.", ["that type of automation is not allowed by Vinted"], "retain with qualification: cite E1 too"),

 (2,"E11"): ("RF", "HTTP 403. Refusal not worked around.", [], "retry in your own browser"),
 (3,"E14"): ("RF", "A closure notice is served instead of the article.", [], "retry from the licence itself; until then downgrade"),
 (4,"E8"): ("RF", "Store says the item is not available. The extension may be gone, which would matter for 'competitor exists'; the page alone does not show when or why.", [], "downgrade confidence"),
 (4,"E13"): ("RF", "HTTP 403.", [], "retry in your own browser"),
 (5,"E3"): ("RF", "HTTP 403. The claim was already from a search summary only.", [], "retry in your own browser"),
 (5,"E5"): ("RF", "HTTP 403. The claim was already from a search summary only.", [], "retry in your own browser"),
 (5,"E6"): ("RF", "HTTP 403.", [], "retry in your own browser"),
 (5,"E9"): ("RF", "A verification wait page was served (HTTP 200).", [], "retry in your own browser"),
 (6,"E11"): ("RF", "eBay bot-check page. Not bypassed.", [], "retry in your own browser"),
 (7,"E11"): ("RF", "eBay bot-check page. Not bypassed.", [], "retry in your own browser"),
 (8,"E15"): ("RF", "HTTP 403.", [], "retry in your own browser"),
}

failed = {(r["opp"], r["ref"]): r for r in rows if r["status"] != "SUPPORTED"}
assert set(A) == set(failed), set(A) ^ set(failed)


def critical(r):
    weak = [u.split("=")[0] for u in r["used_by"] if u.endswith("=weak")]
    if r["outcome"] == "REJECT" and weak:
        return "Yes", f"supports a weak rating ({', '.join(weak)}) in a rejection"
    if weak:
        return "Partly", f"supports a weak rating ({', '.join(weak)}); one more weak rating could reject this problem"
    if any(u.startswith("prohibited") for u in r["used_by"]):
        return "Partly", "feeds the prohibited check, which can reject on its own"
    return "No", "supports only non-weak ratings"


index = {(r["opp"], r["ref"]): i for i, r in enumerate(rows)}
out, counts, crit = [], collections.Counter(), collections.Counter()
for code, label in CATEGORIES.items():
    keys = sorted((k for k in A if A[k][0] == code), key=lambda k: (critical(failed[k])[0] != "Yes", critical(failed[k])[0] != "Partly", k))
    out.append(f"\n## {code}. {label} ({len(keys)})\n")
    for k in keys:
        r, (_, note, quotes, action) = failed[k], A[k]
        d, path = pages.get(r["url"], ({}, ""))
        text = flat(d.get("text", ""))
        for q in quotes:
            assert flat(q) in text, (k, q)
        line = next(n for n, l in enumerate(report, 1) if r["claim"] in l and r["url"] in l and r["excerpt"] in l)
        c, why = critical(r)
        counts[code] += 1
        crit[code, c] += 1
        title = d.get("title") or "not obtained"
        flag = " **(the excerpt is only the page title)**" if r["excerpt_is_page_title"] else ""
        found = {True: "found on page", False: "not found on page", None: "not checked, page not obtained"}[r["excerpt_found"]]
        out += [f"### {r['opp']}-{r['ref']}. {r['title']}", "",
                f"**Engine claim** (`data/reports/run-0002.md` line {line}; topic {r['topic']}; rating use: {', '.join(r['used_by'])}):", "",
                f"> {r['claim'].strip()}", "",
                f"**Source:** <{r['url']}>  ", f"**Page title when fetched:** {title}", "",
                f"**Excerpt cited by the engine** ({found}){flag}:", "", f"> {r['excerpt']}", "",
                "**Retrieved source text:**", ""]
        out += [f"> {q}\n" for q in quotes] or ["_None. No source passage was obtained._\n"]
        sha = hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12] if path else "none"
        out += [f"**Checker (automated):** {r['status']}. {r.get('missing') or ''}".rstrip(),
                f"**Classification:** {code}. {note}",
                f"**Decision-critical:** {c}: {why}.",
                f"**Suggested disposition:** {action}.",
                f"**Retrieval record:** HTTP {r['http']}, {r['method'] or 'no page'}; page record `{Path(path).name or 'none'}` (sha256 {sha}); "
                f"`claim_checks.json` entry {index[k]} holds the full passage shown to the checker.",
                "", "**Your decision:** `[ ] correct  [ ] remove  [ ] downgrade  [ ] retry  [ ] retain with qualification  [ ] retain`", ""]

head = ["# External claim adjudication (Phase 1.5)", "",
        f"{len(failed)} of {len(rows)} cited facts were not judged SUPPORTED: 30 partly, 2 unsupported, 11 unreachable. Pages were read on 2026-12-24, "
        "not on the day of the run. Nothing here changes a claim, rating or record. Holds third-party page text: this folder is ignored by git.", "",
        "Category, note and disposition are proposals from the same model family that wrote the claims. Quotes under *Retrieved source text* are verbatim "
        "from the stored page; page titles come from the fetch, the engine stored none.", "",
        "**Decision-critical:** *Yes* = behind a weak rating in a rejection. *Partly* = behind a weak rating elsewhere, or the prohibited check. *No* = neither.", "",
        "## Summary", "", "| Category | Claims | Critical: Yes | Partly | No |", "|---|---|---|---|---|"]
for code, label in CATEGORIES.items():
    head.append(f"| {code}. {label.split(':')[0]} | {counts[code]} | {crit[code,'Yes']} | {crit[code,'Partly']} | {crit[code,'No']} |")
head.append(f"| **Total** | **{sum(counts.values())}** | **{sum(v for (_, c), v in crit.items() if c == 'Yes')}** | "
            f"**{sum(v for (_, c), v in crit.items() if c == 'Partly')}** | **{sum(v for (_, c), v in crit.items() if c == 'No')}** |")
titles = sum(r["excerpt_is_page_title"] for r in failed.values())
head += ["", "## Systemic patterns", "",
         "1. **One page becomes a market.** A single thread, vendor page or gig is written up as what 'sellers' or 'vendors' do. Mostly channel claims.",
         "2. **Judgement inside a fact.** Price ceilings, 'low anchor', 'covers most of the proposed product' sit in the same sentence as a checkable fact and share its citation.",
         "3. **Search results as evidence.** Claims rest on search summaries or result counts that were not stored, so nobody can re-check them.",
         f"4. **Page title as excerpt** in {titles} of these {len(failed)}. A title shows a page exists, not what it says.",
         "5. **One citation per claim.** Claims combining two pages fail a one-page check even when the second page is already cited elsewhere.",
         "6. **Channel claims are weakest:** 0 of 12 were supported (8 partly, 2 unsupported, 2 unreachable).",
         "7. **The checker errs too:** at least one miss ($26.90 was on the page), from passage selection. Its error rate is unmeasured, and the 49 SUPPORTED claims were not re-read here.",
         "8. **Big sites refuse automated reading** (eBay, Etsy, marketplace listings), which hits the platform rules the prohibited check depends on."]
OUT.write_text("\n".join(head + out) + "\n")
print(dict(counts), {f"{a}/{b}": v for (a, b), v in sorted(crit.items())}, "title excerpts", titles, "bytes", OUT.stat().st_size)
