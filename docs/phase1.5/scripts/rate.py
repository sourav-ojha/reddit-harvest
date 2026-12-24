import sys,json,time
sys.path.insert(0,"docs/phase1.5/scripts")
from concurrent.futures import ThreadPoolExecutor,as_completed
from common import *
from harvest.engine.llm import ClaudeCodeProvider
ev0=repo.engine_outputs(2,"evaluate")
reqs={}
for k in keys:
    for name in ("evaluate","skeptic"):
        payload=None if name=="evaluate" else ev0[k]["evaluation"]["product_concept"]
        r=STAGE[name].request(c,k,payload); same=Runner._hash(r)==stored_hash(name,k); reqs[(k,name)]=(r,same)
print("inputs identical to the original calls:",sum(s for _,s in reqs.values()),"/",len(reqs))
if "--check" in sys.argv: sys.exit()
if not all(s for _,s in reqs.values()): sys.exit("inputs differ; stopping")
p=ClaudeCodeProvider(); spent=0.0; out=open("data/phase1.5/rating_runs.jsonl","a")
done={(d["key"],d["stage"],d["rep"]) for d in map(json.loads,open("data/phase1.5/rating_runs.jsonl")) if d["status"]=="ok"}
def one(k,name,rep):
    for attempt in (1,2,3):
        res=p.call(reqs[(k,name)][0])
        yield_ = {"key":k,"stage":name,"rep":rep,"attempt":attempt,"status":res.status,"cost":res.usage.list_cost_usd,"seconds":round(res.duration_s),
                  "output":res.output,"error":res.error,"models":res.trace.get("models"),"at":int(time.time())}
        attempts.append(yield_)
        if res.status in ("ok","auth","quota","config"): return
attempts=[]
jobs=[(k,n,r) for r in (1,2,3) for k in keys for n in ("evaluate","skeptic") if (k,n,r) not in done]
with ThreadPoolExecutor(4) as ex:
    for i in range(0,len(jobs),8):
        attempts.clear(); list(ex.map(lambda j:one(*j),jobs[i:i+8]))
        for a in attempts: out.write(json.dumps(a)+"\n"); spent+=a["cost"]
        out.flush(); bad={a["status"] for a in attempts}&{"auth","quota","config"}
        print(f"{min(i+8,len(jobs))}/{len(jobs)} spent ${spent:.2f} {sorted({a['status'] for a in attempts})}",flush=True)
        if bad or spent>6: sys.exit(f"stopped: {bad or 'cost cap'}")
