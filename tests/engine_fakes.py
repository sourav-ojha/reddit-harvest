"""A scripted model for engine tests. Answers are built from the request, like a well-behaved model would."""
import json
import re
import threading

from harvest.engine.llm import LLMResult, Usage

DAY = 86400
NOW = 1797600000  # the fixed clock of the svc fixture


def seed_corpus(svc, project="rev"):
    """12 posts in 3 communities: 8 people with the invoice problem, 1 seller, 3 unrelated. One thread has comments."""
    svc.project_create(project, goal="products that earn money")
    svc.project_add_subreddits(project, [{"name": n, "role": "core", "why": "t"} for n in ("smallbiz", "bookkeeping", "flips")])
    rows = []
    for i in range(12):
        sub = ("smallbiz", "bookkeeping", "flips")[i % 3]
        text = ("I retype every supplier invoice by hand each week and it takes hours, case %d of my shop." if i < 8 else
                "I built InvoiceBot, try my app and tell me what you think, launch offer %d for this community today." if i == 8 else
                "Just sharing a photo of my new desk and coffee corner number %d, have a great weekend everyone out there.") % i
        rows.append((f"p{i}", sub, sub, f"user{i}", f"Title {i}", text, f"/r/{sub}/comments/p{i}/x/", 5, 12 - i, NOW - (i + 1) * 9 * DAY, 0))
    c = svc.repo.conn
    with c:
        c.executemany("INSERT INTO posts(id,subreddit,subreddit_lc,author,title,selftext,permalink,score,num_comments,created_utc,is_removed) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        c.execute("INSERT INTO comments(id,post_id,author,body,created_utc,score) VALUES "
                  "('c1','p0','commenter','Same here, I pay a student to retype every supplier invoice for me.',?,3)", (NOW - 8 * DAY,))
        c.execute("UPDATE posts SET comments_fetched_at=?, comments_stored=1 WHERE id='p0'", (NOW - 7 * DAY,))
    return svc.repo.project_row(project)["id"]


def dim(band="moderate", refs=("S1", "E1")):
    return {"band": band, "reason": "because", "refs": list(refs)}


def evaluation(**over):
    out = {k: dim() for k in ("problem_demand", "commercial_intent", "differentiation", "distribution", "monetization")}
    out |= {"maintenance": {"level": "low", "reason": "small tool"}, "build_fit": {"value": "yes", "reason": "small", "refs": []},
            "core_function_prohibited": {"value": "no", "reason": "", "refs": []}, "product_concept": "Invoice reader",
            "revenue_model": "$19 a month", "summary": "Plausible.", "cheapest_test": "Pre-orders", "what_would_change": "No pre-orders",
            "inferences": [{"text": "Weekly work suggests a subscription", "refs": ["S1"]}],
            "assumptions": [{"text": "Accuracy is good enough", "how_to_test": "20 invoices"}]}
    return out | over


FACTS = [{"kind": "price", "name": "Rival", "statement": "Rival costs $29 a month", "url": "https://rival.example/pricing", "excerpt": "$29 per month"},
         {"kind": "channel", "name": "", "statement": "Rival sells through an app store", "url": "https://rival.example/apps", "excerpt": "apps"},
         {"kind": "competitor", "name": "Ghost", "statement": "Ghost exists", "url": "https://never-opened.example", "excerpt": "x"}]


class ScriptedModel:
    name = "scripted"

    def __init__(self, cost=0.01, worst=0.05, override=None):
        self.cost, self.worst, self.override = cost, worst, override or {}
        self.calls, self.active, self.peak, self.lock = [], 0, 0, threading.Lock()

    def worst_case_usd(self, req):
        return self.worst

    def count(self, task):
        return sum(1 for r in self.calls if r.task == task)

    def call(self, req):
        with self.lock:
            self.calls.append(req)
            n = self.count(req.task)
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            res = self.override[req.task](req, n) if req.task in self.override else None
            if res is None:
                res = getattr(self, "_" + req.task)(req)
            if isinstance(res, LLMResult):
                return res
            return self.ok(res)
        finally:
            with self.lock:
                self.active -= 1

    def ok(self, output, **trace):
        return LLMResult("ok", output, Usage(input=100, output=50, list_cost_usd=self.cost), 0.1,
                         quota={"five_hour": {"used": 0.1, "resets_at": NOW + 9999, "status": "allowed"}}, trace=trace)

    def _triage(self, req):
        out = []
        for pid, body in re.findall(r"\[post (\w+)\](.*?)(?=\n\n\[post |\n</data>)", req.input, re.S):
            hit = "retype" in body
            out.append({"id": pid, "signal_type": "problem" if hit else "launch" if "my app" in body else "none",
                        "speaker": "first_hand" if hit else "seller", "context": "business" if hit else "unclear",
                        "promo_risk": "low", "worth_deepening": hit, "injection_suspected": False})
        return {"results": out}

    def _extract(self, req):
        out = []
        for iid, body in re.findall(r"\[item (\w+)\][^\n]*\n(.*?)(?=\n\n\[item |\n</data>)", req.input, re.S):
            m = re.search(r"[^\n]*retype every supplier invoice[^\n]*", body)
            if m:
                out.append({"item_id": iid, "quote": m.group(0)[:200], "actor": "shop owner", "job": "enter supplier invoices",
                            "obstacle": "manual retyping", "stance": "supports", "role": "first_hand", "certainty": "clear",
                            "workaround": "by hand", "tools": [], "payment": "none"})
        return {"signals": out, "injection_suspected": False}

    def _cluster(self, req):
        ids = [int(x) for x in re.findall(r"^s(\d+) \|", req.input, re.M)]
        return {"clusters": [{"title": "Invoice typing", "problem": "Retyping invoices", "customer": "Shop owners", "signals": ids}]}

    def _verify(self, req):
        ids = [int(x) for x in re.findall(r"^s(\d+) \|", req.input, re.M)]
        return {"signals": [{"id": i, "same_problem": True} for i in ids], "title": "Invoice typing", "problem": "Retyping invoices",
                "customer": "Shop owners", "brief": "Reads supplier invoices into a spreadsheet for small shops."}

    def _research(self, req):
        return self.ok({"facts": FACTS, "solved_by_existing": "partly", "not_found": ["customer numbers"]},
                       urls=["https://rival.example/pricing", "https://rival.example/apps"], tool_calls=["WebSearch"])

    def _evaluate(self, req):
        return evaluation()

    def _skeptic(self, req):
        return {"objections": [{"text": "Crowded", "severity": "serious", "refs": ["E1"]}]}


def snapshot(repo, skip=("runs", "work_items", "llm_calls", "signals", "opportunities", "opportunity_signals", "opportunity_statements",
                         "source_pacer", "sqlite_sequence")):
    """Hash-able content of every table a run must not touch."""
    names = [r[0] for r in repo.conn.execute("SELECT name FROM sqlite_master WHERE type='table'") if r[0] not in skip]
    return {n: json.dumps([tuple(map(repr, r)) for r in repo.conn.execute(f'SELECT * FROM "{n}"')]) for n in names}
