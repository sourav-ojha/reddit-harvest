# Fetch cited public pages; render in a plain headless browser only those that answered 200 but did not show the excerpt.
# Refusals (401, 403, 429) are respected: no second attempt. Page text is untrusted data.
import json,re,html,sys,urllib.request,unicodedata,hashlib
sys.path.insert(0,"docs/phase1.5/scripts")
from safefetch import opener,launch_options
from concurrent.futures import ThreadPoolExecutor
from playwright.sync_api import sync_playwright
V="data/phase1.5/work"
F=json.load(open("data/phase1.5/cited_facts.json"))
def norm(t):
    t=unicodedata.normalize("NFKC",html.unescape(t))
    for a,b in (("’","'"),("‘","'"),("“",'"'),("”",'"'),("–","-"),("—","-")): t=t.replace(a,b)
    return re.sub(r"\s+"," ",t).strip()
def visible(raw): return norm(re.sub(r"<[^>]+>"," ",re.sub(r"(?is)<(script|style|noscript|svg|head)\b.*?</\1>"," ",raw)))
tight=lambda s:re.sub(r"[^a-z0-9$€£₹%]","",s.lower())
def has(text,ex): return bool(tight(ex)) and tight(ex) in tight(text)
def fetch(u):
    try:
        r=opener().open(urllib.request.Request(u,headers={"User-Agent":"research-link-check/1.0","Accept-Language":"en"}),timeout=20)
        raw=r.read(3_000_000).decode("utf-8","replace"); t=re.search(r"(?is)<title[^>]*>(.*?)</title>",raw)
        return {"http":str(r.status),"text":visible(raw),"title":norm(t.group(1)) if t else "","method":"static"}
    except Exception as e: return {"http":str(getattr(e,"code",type(e).__name__)),"text":"","title":""}
urls=sorted({f["url"] for f in F})
with ThreadPoolExecutor(8) as ex: pages=dict(zip(urls,ex.map(fetch,urls)))
need=[u for u in urls if pages[u]["http"]=="200" and any(not has(pages[u]["text"],f["excerpt"]) for f in F if f["url"]==u)]
with sync_playwright() as p:
    import glob,os
    b=p.chromium.launch(**launch_options(),executable_path=sorted(glob.glob(os.path.expanduser('~/Library/Caches/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell')))[-1])
    for u in need:
        ctx=b.new_context(locale="en-US",accept_downloads=False,service_workers="block"); pg=ctx.new_page()
        try:
            r=pg.goto(u,timeout=25000,wait_until="domcontentloaded"); pg.wait_for_timeout(2500)
            if r and r.status==200:
                text=norm(pg.inner_text("body"))
                if sum(has(text,f["excerpt"]) for f in F if f["url"]==u)>sum(has(pages[u]["text"],f["excerpt"]) for f in F if f["url"]==u) or len(text)>1.3*len(pages[u]["text"]):
                    pages[u]|={"text":text,"method":"rendered"}
        except Exception: pass
        ctx.close()
    b.close()
for u,v in pages.items():
    v["url"]=u; json.dump(v,open(f"{V}/pages/{hashlib.sha256(u.encode()).hexdigest()[:16]}.json","w"))
import collections
print("pages",len(urls),dict(collections.Counter(v["http"] for v in pages.values())),"rendered",sum(v.get("method")=="rendered" for v in pages.values()),"tried",len(need))
print("facts with exact excerpt",sum(has(pages[f["url"]]["text"],f["excerpt"]) for f in F),"/",len(F))
