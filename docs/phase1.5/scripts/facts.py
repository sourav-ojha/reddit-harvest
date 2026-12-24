import sys,json
sys.path.insert(0,"docs/phase1.5/scripts")
from common import *
ev=repo.engine_outputs(2,"evaluate"); sk=repo.engine_outputs(2,"skeptic")
out=[]
for n,k in enumerate(keys,1):
    o=opps[k]; e=ev[k]["evaluation"]
    facts={s["ref"]:s for s in repo.engine_statements(o["id"]) if s["class"]=="external"}
    used={}
    for d in outcome.MARKET:
        for r in e[d]["refs"]:
            if r in facts: used.setdefault(r,[]).append(f"{d}={e[d]['band']}")
    for r in e["core_function_prohibited"]["refs"]:
        if r in facts: used.setdefault(r,[]).append(f"prohibited={e['core_function_prohibited']['value']}")
    for r,u in sorted(used.items(),key=lambda x:int(x[0][1:])):
        f=facts[r]; out.append({"opp":n,"title":o["title"],"outcome":o["outcome"],"ref":r,"topic":f["topic"],"claim":f["text"],"url":f["url"],"excerpt":f["excerpt"],"used_by":u})
json.dump(out,open("data/phase1.5/cited_facts.json","w"),indent=1)
import collections
print("facts cited by a rating:",len(out),"urls:",len({f['url'] for f in out}),dict(collections.Counter(f['opp'] for f in out)))
print("cited only by skeptic (not ratings):",sum(len({r for x in sk[k]['objections'] for r in x['refs'] if r.startswith('E')}-{f['ref'] for f in out if f['opp']==n}) for n,k in enumerate(keys,1)))
