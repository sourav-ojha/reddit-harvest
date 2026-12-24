# Passage selection can cut off what a claim needs. Re-check every retrieved non-SUPPORTED claim against much more of its page.
import json,collections,hashlib
from concurrent.futures import ThreadPoolExecutor
V="data/phase1.5/work"
ns={"__name__":"v"}; exec(open("docs/phase1.5/scripts/verify.py").read().split("with ThreadPoolExecutor")[0],ns)
F=json.load(open("data/phase1.5/claim_checks.json"))
base=ns["passage"]
def wide(text,claim,excerpt):
    if len(text)<=14000: return text, ns["tight_map"](excerpt)[0] in ns["tight_map"](text)[0]
    narrow,found=base(text,claim,excerpt); return text[:8000]+"\n[...]\n"+narrow,found
ns["passage"]=wide
todo=[f for f in F if f["status"] in("PARTLY_SUPPORTED","UNSUPPORTED")]
def redo(f):
    n=ns["one"]({k:f[k] for k in ("opp","title","outcome","ref","topic","claim","url","excerpt","used_by")})
    first={k:f.get(k) for k in ("status","numbers","currency_period","missing")}
    if n["status"]!="NOT_CHECKED": f.update(n); f["cost"]+=0
    f["first_pass_detail"]=first; return n["cost"]
with ThreadPoolExecutor(4) as ex: cost=sum(ex.map(redo,todo))
json.dump(F,open("data/phase1.5/claim_checks.json","w"),indent=1,ensure_ascii=False)
C=collections.Counter
print("rechecked",len(todo),"cost",round(cost,2))
print("moves",C((f["first_pass_detail"]["status"][:5],f["status"][:5]) for f in todo))
print(C(f["status"] for f in F))
print("numbers",C(f["numbers"] for f in F),"currency",C(f["currency_period"] for f in F),"absence",sum(bool(f["absence_claim"]) for f in F))
dec=[f for f in F if f["outcome"]=="REJECT" and any(u.endswith("=weak") for u in f["used_by"])]
print("behind weak ratings in rejections",len(dec),C(f["status"] for f in dec))
print("prices",C(f["status"] for f in F if f["topic"]=="price"))
g=collections.defaultdict(list)
for f in F:
    for u in f["used_by"]:
        if f["outcome"]=="REJECT" and u.endswith("=weak"): g[(f["opp"],u)].append(f"{f['ref']}:{f['status'][:5]}")
for k,v in sorted(g.items()): print(k,v)
for f in F:
    if f["status"]=="UNSUPPORTED" or f["numbers"] in("mismatch",) : print("!",f["opp"],f["ref"],f["status"],f["numbers"],f["missing"])
