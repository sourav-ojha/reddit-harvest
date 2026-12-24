"""Build the blind labelling pages. Reads the database read-only. Run from the project root: python3 docs/phase1.5/scripts/make_labelling.py
Model labels, ratings and group membership go only to data/phase1.5/labelling_key.json, never into the pages."""
import json, math, random, re, sqlite3, collections, hashlib, html
from pathlib import Path

SEED = 20261224
db = sqlite3.connect("file:data/harvest.db?mode=ro", uri=True)
db.row_factory = sqlite3.Row
sig = [dict(r) for r in db.execute("SELECT * FROM signals WHERE post_id NOT IN (SELECT post_id FROM eval_items) ORDER BY id")]
by_id = {s["id"]: s for s in sig}
posts = {r["id"]: dict(r) for r in db.execute("SELECT id, subreddit, title, selftext, permalink FROM posts")}
comments = {r["id"]: r["body"] for r in db.execute("SELECT id, body FROM comments")}


def source(s):
    p = posts[s["post_id"]]
    text = comments.get(s["item_id"], "") if s["item_kind"] == "comment" else (p["selftext"] or "")
    return {"kind": s["item_kind"], "item_id": s["item_id"], "community": p["subreddit"], "title": p["title"],
            "text": text or "", "post": (p["selftext"] or "")[:1500] if s["item_kind"] == "comment" else "",
            "quote": s["quote"], "link": p["permalink"] or ""}


# ---- statements: all supporting statements of the eight dossiers, plus a random sample of the rest ----
unique = collections.defaultdict(list)                      # the same words in both runs count once
for s in sig:
    unique[(s["item_id"], s["quote"])].append(s["id"])
eight = [(r["item_id"], r["quote"]) for r in db.execute(
    "SELECT DISTINCT s.item_id, s.quote FROM opportunity_signals x JOIN opportunities o ON o.id=x.opportunity_id "
    "JOIN signals s ON s.id=x.signal_id WHERE o.run_id=2 AND o.outcome IS NOT NULL AND x.kept=1 AND s.stance='supports' ORDER BY s.id")]
rest = sorted(set(unique) - set(eight), key=lambda k: min(unique[k]))
rng = random.Random(SEED)
sample = rng.sample(rest, 100)
items = [(k, "dossier") for k in eight] + [(k, "random") for k in sample]
rng.shuffle(items)
statements, skey = [], {}
for n, (k, group) in enumerate(items, 1):
    uid = f"S{n:03}"
    statements.append({"id": uid, "signal_ids": unique[k], **source(by_id[unique[k][0]])})
    skey[uid] = {"group": group, "signal_ids": unique[k]}

# ---- pairs from run 2: 50 grouped by the model, 50 look-alikes it kept apart, 50 random ones it kept apart ----
groups = collections.defaultdict(set)                       # signal -> problems it was kept in
linked = set()
for r in db.execute("SELECT x.signal_id, x.opportunity_id, x.kept FROM opportunity_signals x JOIN opportunities o ON o.id=x.opportunity_id WHERE o.run_id=2"):
    linked.add(r["signal_id"])
    if r["kept"]:
        groups[r["signal_id"]].add(r["opportunity_id"])
pool = [s for s in sig if s["run_id"] == 2 and s["id"] in linked]
words = {s["id"]: collections.Counter(re.findall(r"[a-z]{3,}", f"{s['quote']} {s['job']} {s['obstacle']}".lower())) for s in pool}
df = collections.Counter(w for c in words.values() for w in c)
vec = {i: {w: n * math.log(len(pool) / df[w]) for w, n in c.items()} for i, c in words.items()}
norm = {i: math.sqrt(sum(v * v for v in x.values())) or 1 for i, x in vec.items()}
same, apart = [], []
for i, a in enumerate(pool):
    for b in pool[i + 1:]:
        if a["item_id"] == b["item_id"]:
            continue
        if groups[a["id"]] & groups[b["id"]]:
            same.append((a["id"], b["id"]))
        else:
            sim = sum(v * vec[b["id"]].get(w, 0) for w, v in vec[a["id"]].items()) / (norm[a["id"]] * norm[b["id"]])
            apart.append((sim, a["id"], b["id"]))
apart.sort(key=lambda t: (-t[0], t[1], t[2]))
alike_pool = [(a, b) for _, a, b in apart[:400]]
alike = rng.sample(alike_pool, 50)
others = [(a, b) for _, a, b in apart[400:]]
chosen = [(p, "grouped") for p in rng.sample(same, 50)] + [(p, "lookalike") for p in alike] + [(p, "random") for p in rng.sample(others, 50)]
rng.shuffle(chosen)
pairs, pkey = [], {}
for n, ((a, b), stratum) in enumerate(chosen, 1):
    if rng.random() < 0.5:
        a, b = b, a
    uid = f"P{n:03}"
    pairs.append({"id": uid, "a": {"signal_id": a, **source(by_id[a])}, "b": {"signal_id": b, **source(by_id[b])}})
    pkey[uid] = {"stratum": stratum, "signal_ids": [a, b]}

# ---- cross-run problems ----
def problems(run):
    out = []
    for o in db.execute("SELECT id, title FROM opportunities WHERE run_id=? ORDER BY title, id", (run,)):
        q = db.execute("SELECT s.quote, s.community FROM opportunity_signals x JOIN signals s ON s.id=x.signal_id "
                       "WHERE x.opportunity_id=? AND x.kept=1 ORDER BY s.id LIMIT 4", (o["id"],)).fetchall()
        out.append({"id": o["id"], "title": o["title"], "quotes": [f"r/{r['community']}: {r['quote']}" for r in q]})
    return out


r1, r2 = problems(1), problems(2)
rng.shuffle(r1)

STYLE = """body{font:15px/1.5 system-ui,sans-serif;max-width:900px;margin:0 auto;padding:16px 16px 120px;color:#111;background:#fff}
@media(prefers-color-scheme:dark){body{color:#eee;background:#181818}.card{border-color:#444}mark{background:#6b5500;color:#fff}a{color:#8ab4f8}}
.card{border:1px solid #ccc;border-radius:8px;padding:12px;margin:14px 0}.text{white-space:pre-wrap;max-height:260px;overflow:auto}
.meta{opacity:.7;font-size:13px}label{margin-right:14px;display:inline-block}fieldset{border:0;padding:4px 0}
#bar{position:fixed;bottom:0;left:0;right:0;padding:10px;background:#333;color:#fff;display:flex;gap:16px;justify-content:center}
.two{display:grid;grid-template-columns:1fr 1fr;gap:12px}@media(max-width:700px){.two{grid-template-columns:1fr}}
.opts{max-height:220px;overflow:auto;border:1px solid #888;padding:6px}.opts label{display:block}mark{padding:0}"""

JS = r"""const D=JSON.parse(document.getElementById('d').textContent),KEY='p15-'+D.kind+'-'+D.stamp;
let ans=JSON.parse(localStorage.getItem(KEY)||'{}');
const el=(t,a={},...c)=>{const e=Object.assign(document.createElement(t),a);e.append(...c);return e};
function marked(text,quote){const i=text.indexOf(quote),d=el('div',{className:'text'});
 if(i<0){d.append(text);return d}d.append(text.slice(0,i),el('mark',{},quote),text.slice(i+quote.length));return d}
function src(s){const d=el('div',{},el('div',{className:'meta'},`r/${s.community} · ${s.kind} · ${s.item_id}`),el('b',{},s.title));
 if(s.post){d.append(el('details',{},el('summary',{},'Post the comment replies to'),el('div',{className:'text'},s.post)))}
 d.append(el('p',{},el('mark',{},'“'+s.quote+'”')),el('details',{},el('summary',{},'Full '+s.kind),marked(s.text,s.quote)));
 if(s.link.startsWith('https://www.reddit.com/'))d.append(el('a',{href:s.link,target:'_blank',rel:'noreferrer noopener'},'thread'));return d}
function save(){localStorage.setItem(KEY,JSON.stringify(ans));const n=D.items.filter(done).length;document.getElementById('n').textContent=`${n} of ${D.items.length} done`}
const done=it=>D.questions.every(q=>q.multi?(ans[it.id]||{})[q.key]?.length:(ans[it.id]||{})[q.key]);
function question(it,q){const f=el('fieldset',{},el('div',{},el('b',{},q.text)));const box=q.multi?el('div',{className:'opts'}):f;
 for(const [v,label] of q.options){const i=el('input',{type:q.multi?'checkbox':'radio',name:it.id+q.key,value:v});
  const cur=(ans[it.id]||{})[q.key];i.checked=q.multi?!!cur?.includes(v):cur===v;
  i.onchange=()=>{const a=ans[it.id]??={};if(q.multi){let s=new Set(a[q.key]||[]);i.checked?s.add(v):s.delete(v);
    if(i.checked){if(v==='none'||v==='unsure')s=new Set([v]);else{s.delete('none');s.delete('unsure')}
     box.querySelectorAll('input').forEach(x=>x.checked=s.has(x.value))}a[q.key]=[...s]}else a[q.key]=v;save()};
  box.append(el('label',{},i,' '+label))}
 if(q.multi)f.append(box);return f}
for(const it of D.items){const c=el('div',{className:'card'},el('div',{className:'meta'},it.id));
 if(D.kind==='statements')c.append(src(it));
 if(D.kind==='pairs')c.append(el('div',{className:'two'},src(it.a),src(it.b)));
 if(D.kind==='matching')c.append(el('b',{},it.title),...it.quotes.map(q=>el('p',{},q)));
 D.questions.forEach(q=>c.append(question(it,q)));document.body.append(c)}
document.getElementById('x').onclick=()=>{const a=el('a',{href:URL.createObjectURL(new Blob([JSON.stringify({kind:D.kind,stamp:D.stamp,answers:ans},null,1)],{type:'application/json'})),download:'labels-'+D.kind+'.json'});a.click()};
save();"""

Q = {
    "statements": [
        {"key": "speaker", "text": "Who is speaking?", "options": [["first_hand", "About their own experience"], ["observer", "About others"], ["seller", "Selling or promoting"], ["unsure", "Can't tell"]]},
        {"key": "problem", "text": "Does the highlighted text show a real problem or unmet need?", "options": [["yes", "Yes"], ["no", "No"], ["unsure", "Unsure"]]},
        {"key": "stance", "text": "Towards that problem, the speaker…", "options": [["has", "has it or confirms it"], ["rejects", "says it is solved or not a problem"], ["neither", "neither"]]},
        {"key": "promo", "text": "Is the post or comment promotion or market research?", "options": [["yes", "Yes"], ["no", "No"], ["unsure", "Unsure"]]},
    ],
    "pairs": [{"key": "same", "text": "Same problem?", "options": [["same", "Same"], ["different", "Different"], ["unsure", "Unsure"]]}],
    "matching": [{"key": "match", "text": "Which run 2 problems are this same problem? Tick all that are, or “none”.", "multi": True,
                  "options": [["none", "None of them"], ["unsure", "I can't decide"]] + [[str(p["id"]), p["title"] + " — " + (p["quotes"][0][:110] if p["quotes"] else "")] for p in r2]}],
}
out = Path("docs/phase1.5/private")
files = {}
for kind, rows in (("statements", statements), ("pairs", pairs), ("matching", r1)):
    stamp = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()[:10]
    data = json.dumps({"kind": kind, "stamp": stamp, "items": rows, "questions": Q[kind]}, ensure_ascii=False).replace("<", "\\u003c")
    page = ('<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'unsafe-inline\'; style-src \'unsafe-inline\'">'
            f'<meta name="viewport" content="width=device-width"><title>Label {kind}</title><style>{STYLE}</style><body><h1>Label {kind}</h1>'
            '<p>Read LABELLING-INSTRUCTIONS.md first. Answers are kept in this browser; export when done.</p>'
            f'<div id="bar"><span id="n"></span><button id="x">Export answers</button></div><script type="application/json" id="d">{data}</script><script>{JS}</script></body>')
    (out / f"label-{kind}.html").write_text(page)
    files[kind] = {"items": len(rows), "stamp": stamp}
Path("data/phase1.5/labelling_key.json").write_text(json.dumps(
    {"seed": SEED, "files": files, "statements": skey, "pairs": pkey, "pools": {"rest_statements": len(rest), "grouped_pairs": len(same), "apart_pairs": len(apart)}}, indent=1))
print(files, {"dossier": len(eight), "rest_pool": len(rest), "pool_signals": len(pool), "grouped_pairs": len(same), "apart_pairs": len(apart), "matching_run2_options": len(r2)})
print("lookalike similarity cut:", round(apart[399][0], 3), "max", round(apart[0][0], 3))
