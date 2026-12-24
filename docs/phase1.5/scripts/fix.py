# First pass counted bot-check pages, a closure notice, a removed listing and compressed bytes as retrieved. Correct that.
import json,gzip,urllib.request,collections,hashlib,re
V="data/phase1.5/work"
F=json.load(open("data/phase1.5/claim_checks.json"))
exec(open("docs/phase1.5/scripts/fetch.py").read().split("def norm")[0].replace("from playwright.sync_api import sync_playwright",""))
src=open("docs/phase1.5/scripts/fetch.py").read(); exec("def norm"+src.split("def norm")[1].split("tight=lambda")[0])
F=json.load(open("data/phase1.5/claim_checks.json"))
NOT_SERVED={(3,"E14"):"site closed; a closure notice is served instead of the article",(4,"E8"):"store listing is no longer available",
            (6,"E11"):"bot-check page served instead of the article (not bypassed)",(7,"E11"):"bot-check page served instead of the article (not bypassed)"}
for f in F:
    k=(f["opp"],f["ref"])
    if k in NOT_SERVED:
        f.setdefault("first_pass",f["status"]); f.update(status="UNREACHABLE",retrieved=False,excerpt_found=None,numbers=None,currency_period=None,missing=NOT_SERVED[k])
    if k==(5,"E15"):
        r=opener().open(urllib.request.Request(f["url"],headers={"User-Agent":"research-link-check/1.0","Accept-Language":"en"}),timeout=20)
        b=r.read(3_000_000)
        if b[:2]==b"\x1f\x8b": b=gzip.decompress(b)
        t=visible(b.decode("utf-8","replace")); p=f"{V}/pages/{hashlib.sha256(f['url'].encode()).hexdigest()[:16]}.json"
        json.dump({"http":str(r.status),"text":t,"title":"","method":"static","url":f["url"]},open(p,"w"))
        ns={"__name__":"v"}; code=open("docs/phase1.5/scripts/verify.py").read().split("with ThreadPoolExecutor")[0]; exec(code,ns)
        old=f["status"]; f.update(ns["one"]({k2:f[k2] for k2 in ("opp","title","outcome","ref","topic","claim","url","excerpt","used_by")})); f["first_pass"]=old
        print("E15 rechecked:",f["status"],f["excerpt_found"],f["missing"])
json.dump(F,open("data/phase1.5/claim_checks.json","w"),indent=1,ensure_ascii=False)
C=collections.Counter
print(C(f["status"] for f in F))
print("retrieved",sum(bool(f["retrieved"]) for f in F),"excerpt",C(f["excerpt_found"] for f in F),"numbers",C(f["numbers"] for f in F),"currency",C(f["currency_period"] for f in F),"absence",sum(bool(f["absence_claim"]) for f in F),"title",sum(f["excerpt_is_page_title"] for f in F),"cost",round(sum(f["cost"] for f in F),2))
dec=[f for f in F if f["outcome"]=="REJECT" and any(u.endswith("=weak") for u in f["used_by"])]
print("facts behind weak ratings in rejections",len(dec),C(f["status"] for f in dec))
for f in F:
    if f["numbers"]=="mismatch" or f["currency_period"]=="mismatch" or f["numbers"]=="not_in_passage": print(f["opp"],f["ref"],f["status"],f["topic"],f["numbers"],f["currency_period"],"|",f["missing"])
for f in F:
    if f["status"]=="PARTLY_SUPPORTED" and f["topic"]=="price": print("P",f["opp"],f["ref"],"|",f["claim"][:100],"|",f["missing"])
