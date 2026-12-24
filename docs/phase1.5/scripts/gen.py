import json,collections,itertools
F=json.load(open("data/phase1.5/claim_checks.json")); R=json.load(open("data/phase1.5/rating_stability.json"))
C=collections.Counter
esc=lambda s:str(s).replace("|","\\|").replace("\n"," ")
def cnt(rows):
    c=C(f["status"] for f in rows); return f"{len(rows)} | {c['SUPPORTED']} | {c['PARTLY_SUPPORTED']} | {c['UNSUPPORTED']} | {c['UNREACHABLE']}"
short={x["opp"]:x["title"] for x in R}
# ---- claims
L=["# Claim verification (step B)","","Every external fact that a rating of the eight researched problems cited: **92 facts, 68 pages**. Generated from","`data/phase1.5/claim_checks.json` (raw results with the passages shown to the checker; kept out of git).","","## Method","",
"1. Code fetched each page. Pages that answered but did not show the excerpt were also opened in a plain headless browser. Refusals (403) and",
"   bot-check pages were **not** worked around.","2. Code looked for the excerpt and selected passages.","3. A separate model call (Claude Opus 5.6, low effort, one claim per call) saw only the claim and the passage.",
"4. Second pass: each retrieved claim not judged SUPPORTED was checked again against much more of its page, because the first selection had cut off",
"   prices that were on the page. 6 moved from PARTLY_SUPPORTED to SUPPORTED. First verdicts are kept in the raw file.",
"5. Corrections by code: two bot-check pages, a closure notice and a removed store listing had been counted as retrieved (now UNREACHABLE); one",
"   page had been read without decompression (rechecked: SUPPORTED).","",
"A page title or a search result was not accepted as support. SUPPORTED means the passage shows the claim; it does not mean the claim is true.","",
"## Totals","","| Set | Facts | Supported | Partly | Unsupported | Unreachable |","|---|---|---|---|---|---|",f"| All cited by a rating | {cnt(F)} |"]
L+=[f"| Topic: {t} | {cnt([f for f in F if f['topic']==t])} |" for t in sorted({f['topic'] for f in F})]
dec=[f for f in F if f["outcome"]=="REJECT" and any(u.endswith("=weak") for u in f["used_by"])]
L+=[f"| **Behind a `weak` rating in a rejection** | {cnt(dec)} |","",
f"Excerpt found on the page: {sum(f['excerpt_found'] is True for f in F)}; not found: {sum(f['excerpt_found'] is False for f in F)}; page not retrieved: {sum(f['excerpt_found'] is None for f in F)}. "
f"Excerpt was only the page title: {sum(f['excerpt_is_page_title'] for f in F)}.",
f"Numbers: {C(f['numbers'] for f in F)['match']} match, {C(f['numbers'] for f in F)['mismatch']} mismatch, {C(f['numbers'] for f in F)['not_in_passage']} not shown. "
f"Currency and period: {C(f['currency_period'] for f in F)['match']} match, {C(f['currency_period'] for f in F)['mismatch']} mismatch. "
f"Claims that partly rest on something being absent: {sum(bool(f['absence_claim']) for f in F)} (a passage cannot prove absence).","",
"## Effect on the ratings","","Ratings were not redone. The table shows how much of each rating's cited support held up (S / P / U / unreachable).","",
"| # | Problem | Original outcome | Dimension = rating | Facts | S | P | U | X |","|---|---|---|---|---|---|---|---|---|"]
g=collections.defaultdict(list)
for f in F:
    for u in f["used_by"]: g[(f["opp"],u)].append(f)
for (o,u),rows in sorted(g.items()):
    c=C(f["status"] for f in rows); out=rows[0]["outcome"]; bold="**" if out=="REJECT" and u.endswith("=weak") else ""
    L.append(f"| {o} | {esc(short[o][:40])} | {out} | {bold}{u}{bold} | {len(rows)} | {c['SUPPORTED']} | {c['PARTLY_SUPPORTED']} | {c['UNSUPPORTED']} | {c['UNREACHABLE']} |")
def table(rows,title):
    out=["",f"## {title}","","| Fact | Used by | Status | Claim | What is not shown | Source |","|---|---|---|---|---|---|"]
    out+=[f"| {f['opp']}.{f['ref']} | {', '.join(f['used_by'])} | {f['status']} | {esc(f['claim'])} | {esc(f['missing'])} | {f['url']} |" for f in rows]
    return out
order=lambda f:(f["opp"],int(f["ref"][1:]))
L+=table(sorted([f for f in dec if f["status"]!="SUPPORTED"],key=order),"For your review 1: decision-critical facts that did not fully hold")
L+=table(sorted([f for f in F if f["status"] in("UNSUPPORTED","UNREACHABLE") and f not in dec],key=order),"For your review 2: other failed or unreachable facts")
L+=["","## All facts","","| Fact | Topic | Used by | Retrieved | Excerpt found | Status | Numbers | Currency/period | Claim | Source |","|---|---|---|---|---|---|---|---|---|---|"]
yn={True:"yes",False:"no",None:"-"}
L+=[f"| {f['opp']}.{f['ref']} | {f['topic']} | {', '.join(f['used_by'])} | {yn[bool(f['retrieved'])]} | {yn[f['excerpt_found']]} | {f['status']} | {f['numbers'] or '-'} | {f['currency_period'] or '-'} | {esc(f['claim'])} | {f['url']} |" for f in sorted(F,key=order)]
open("docs/phase1.5/CLAIM-VERIFICATION.md","w").write("\n".join(L)+"\n")
# ---- ratings
dims=list(R[0]["original"]["ratings"])
L=["# Rating stability (step C)","","Each of the eight dossiers rated three more times. Generated from `data/phase1.5/rating_stability.json`.","",
"- Inputs: all 16 rebuilt requests (rating and objection step) hash-identical to the original calls (prompt `engine-2`).",
"- Model: Claude Opus 5.6, medium effort, same output limits. Each call a new process with no session. 48 calls, none failed, $1.41 list price.",
"- Outcomes computed by the unchanged code. Criteria were not touched.","","## Every rating","",
"Bands: strong, moderate, weak, unknown. `fatal` is the number of fatal objections.","",
"| # | Problem | Run | "+" | ".join(d.replace("_"," ") for d in dims)+" | fatal | Outcome |","|"+"---|"*(len(dims)+5)]
for r in R:
    for tag,it in [("original",r["original"])]+[(str(i),x) for i,x in enumerate(r["reps"],1)]:
        L.append(f"| {r['opp']} | {esc(r['title'][:40])} | {tag} | "+" | ".join(it['ratings'].values())+f" | {it['fatal']} | {it['outcome']} |")
L+=["","## Flip rates","","*Unstable*: the runs do not all agree. *Pairwise*: share of run pairs that differ.","",
"| Dimension | Unstable dossiers, 3 repeats | Pairwise | Unstable, original + 3 | Pairwise |","|---|---|---|---|---|"]
def stat(get,key):
    cells=[[key(x) for x in get(r)] for r in R]; p=[a!=b for v in cells for a,b in itertools.combinations(v,2)]
    return f"{sum(len(set(v))>1 for v in cells)} of 8 | {sum(p)}/{len(p)} = {sum(p)/len(p):.0%}"
three=lambda r:r["reps"]; four=lambda r:[r["original"]]+r["reps"]
for d in dims: L.append(f"| {d.replace('_',' ')} | {stat(three,lambda x:x['ratings'][d])} | {stat(four,lambda x:x['ratings'][d])} |")
L.append(f"| **Outcome** | {stat(three,lambda x:x['outcome'])} | {stat(four,lambda x:x['outcome'])} |")
L+=["","## Product concept rated","","The rating call writes the product concept itself, then rates it. So identical inputs can still rate a different product.","","| # | Original | Repeat 1 | Repeat 2 | Repeat 3 |","|---|---|---|---|---|"]
for r in R: L.append(f"| {r['opp']} | "+" | ".join(esc(x['concept']) for x in [r['original']]+r['reps'])+" |")
open("docs/phase1.5/RATING-STABILITY.md","w").write("\n".join(L)+"\n")
print(len(dec),C(f["status"] for f in dec))
