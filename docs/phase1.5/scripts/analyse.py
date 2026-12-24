import sys,json,collections,itertools
sys.path.insert(0,"docs/phase1.5/scripts")
from common import *
R=[json.loads(l) for l in open("data/phase1.5/rating_runs.jsonl")]
ok={(d["key"],d["stage"],d["rep"]):d["output"] for d in R if d["status"]=="ok"}
ev0=repo.engine_outputs(2,"evaluate"); sk0=repo.engine_outputs(2,"skeptic")
DIMS=list(outcome.MARKET)+["maintenance","build_fit","core_function_prohibited"]
val=lambda ev,d: ev[d]["band"] if d in outcome.MARKET else ev[d]["level"] if d=="maintenance" else ev[d]["value"]
res=[]
for n,k in enumerate(keys,1):
    o=opps[k]; valid=st.dossier(c,o)[1]; facts=[s for s in repo.engine_statements(o["id"]) if s["class"]=="external"]
    row={"opp":n,"title":o["title"],"original":{},"reps":[]}
    obs=[("original",ev0[k]["evaluation"],sk0[k])]+[(str(r),outcome.clean_evaluation(ok[(k,"evaluate",r)],valid),outcome.clean_objections(ok[(k,"skeptic",r)],valid)) for r in (1,2,3)]
    for name,ev,sk in obs:
        d=outcome.decide(o["evidence"],ev,sk,facts)
        item={"ratings":{x:val(ev,x) for x in DIMS},"outcome":d["outcome"],"reasons":d["reasons"],"fatal":sum(z["severity"]=="fatal" for z in sk.get("objections",[])),"concept":ev["product_concept"]}
        if name=="original": row["original"]=item; assert d["outcome"]==o["outcome"],(n,d["outcome"],o["outcome"])
        else: row["reps"].append(item)
    res.append(row)
json.dump(res,open("data/phase1.5/rating_stability.json","w"),indent=1,ensure_ascii=False)
short={"strong":"S","moderate":"M","weak":"W","unknown":"?","near_zero":"nz","low":"lo","high":"hi","yes":"Y","no":"N"}
print("dims",DIMS)
for r in res:
    print(r["opp"],r["title"][:45]); 
    for tag,it in [("orig",r["original"])]+[(f"rep{i}",x) for i,x in enumerate(r["reps"],1)]:
        print(f"   {tag:5}"," ".join(f"{short.get(v,v):3}" for v in it["ratings"].values()),f"fatal={it['fatal']}",it["outcome"])
for label,get in (("3 repeats",lambda r:r["reps"]),("original+3",lambda r:[r["original"]]+r["reps"])):
    print("\n##",label)
    for d in DIMS:
        cells=[[x["ratings"][d] for x in get(r)] for r in res]
        unstable=sum(len(set(v))>1 for v in cells); pairs=[a!=b for v in cells for a,b in itertools.combinations(v,2)]
        print(f"  {d:26} unstable dossiers {unstable}/8  pairwise flip {sum(pairs)}/{len(pairs)}={sum(pairs)/len(pairs):.0%}")
    oc=[[x["outcome"] for x in get(r)] for r in res]; pairs=[a!=b for v in oc for a,b in itertools.combinations(v,2)]
    print("  outcome unstable",sum(len(set(v))>1 for v in oc),"/ 8 pairwise",f"{sum(pairs)}/{len(pairs)}")
    allc=[len({x['ratings'][d] for x in get(r)})>1 for r in res for d in DIMS]; print("  all dimension cells unstable",sum(allc),"/",len(allc))
print("rating cost",round(sum(d["cost"] for d in R),2),"calls",len(R),"failed",sum(d["status"]!="ok" for d in R),"models",collections.Counter(tuple(d["models"] or []) for d in R))
F=json.load(open("data/phase1.5/claim_checks.json"))
print("\n## claim support per cited rating (opp outcome dim=band: S/P/U/unreach)")
g=collections.defaultdict(collections.Counter)
for f in F:
    for u in f["used_by"]: g[(f["opp"],f["outcome"],u)][f["status"][:5]]+=1
for k,v in sorted(g.items()): print("  ",k[0],k[1][:6],k[2],dict(v))
print("\n## by topic",{t:dict(collections.Counter(f["status"][:5] for f in F if f["topic"]==t)) for t in sorted({f["topic"] for f in F})})
print("## failures")
for f in F:
    if f["status"] in("UNSUPPORTED","UNREACHABLE"): print(f["opp"],f["ref"],f["status"],f["topic"],",".join(f["used_by"]),"|",f["claim"][:130],"|",f["missing"][:110],"|",f["url"][:60])
