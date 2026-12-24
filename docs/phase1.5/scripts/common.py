import json,sys,hashlib
from harvest.store.repo import Repo
from harvest.engine import stages as st, outcome
from harvest.engine.runner import Runner, RunConfig
COPY="data/phase1.5/work/copy.db"   # a copy: the live database is never opened here
repo=Repo(COPY)
def ctx(rid):
    run=repo.engine_run(rid); return st.Ctx(run,RunConfig(**run["config"]),repo,None)
c=ctx(2)
keys=list(repo.engine_outputs(2,"research"))
opps={o["cluster_key"]:o for o in repo.engine_opportunities(2)}
keys.sort(key=lambda k:opps[k]["outcome_info"].get("rank",99))
STAGE={s.name:s for s in st.STAGES}
def stored_hash(stage,key):
    return repo.conn.execute("select input_hash from work_items where run_id=2 and stage=? and item_key=?",(stage,key)).fetchone()[0]
