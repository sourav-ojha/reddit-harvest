"""The pipeline stages. A model stage turns stored rows into one bounded request and checks the answer in code.

plan() runs once per run, after the previous stage has finished, and its result is stored: a resumed run works on the same units.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import outcome, prompts as P
from .llm import LLMRequest, LLMResult, norm_url

DAY = 86400
DEMAND = {"problem": 3, "workaround": 3, "pricing": 3, "switching": 2, "unclear": 1}


# What could pass for the end of a data block, or for the header of the next record.
_FORGED = re.compile(r"<(?=\s*/?\s*data\b)|(?:^|(?<=[\r\n\u2028\u2029]))[ \t]*\[(?=(?:post|item)\s)", re.I)
# Addresses, with or without a scheme, so that text from a post cannot name a place for the web-enabled step to visit.
_ADDRESS = re.compile(
    r"\S*(?:https?:|hxxps?:|www\.)\S*"
    r"|(?:[\w-]+\.)+[^\W\d_]{2,}\b(?:[/:?#]\S*)?"                                           # names
    r"|\b(?:\d{1,3}\.){3}\d{1,3}\b\S*"                                                      # IPv4
    r"|\[?(?<![\w:])(?:[0-9a-f]{0,4}:){2,7}(?:(?:\d{1,3}\.){3}\d{1,3}|[0-9a-f]{0,4})(?:%\w+)?\]?\S*",   # IPv6
    re.I)
_DOT = re.compile(r"\s*[\[({]\s*(?:\.|dot)\s*[\])}]\s*", re.I)                             # "example[.]com"


def clean_brief(text: str) -> str:
    """The brief is matched in the form a reader would understand it, so look-alike characters cannot hide an address."""
    text = "".join(ch for ch in unicodedata.normalize("NFKC", text) if unicodedata.category(ch) != "Cf")
    return _ADDRESS.sub("", _DOT.sub(".", text.replace("\u3002", ".")))[:700].strip()


def one_line(text: str) -> str:
    """For records that are one line each: no kind of line break may start a forged one."""
    return fenced(" ".join(text.split()))


def fenced(text: str) -> str:
    """Text from strangers, made unable to leave its <data> block. Ordinary text is returned unchanged."""
    return _FORGED.sub(lambda m: m[0].replace("<", "\u2039").replace("[", "("), text)


class BadAnswer(Exception):
    """The answer has the right shape but cannot be used; the item is retried."""


class SourceUnavailable(Exception):
    """An archive did not answer. The run goes on with stored data and says so."""


@dataclass
class Ctx:
    run: dict[str, Any]
    cfg: Any
    repo: Any
    svc: Any

    @property
    def id(self) -> int:
        return self.run["id"]

    @property
    def pid(self) -> int:
        return self.run["project_id"]


# The commit callback stores derived rows. It runs in the same transaction that marks the item as done.
Commit = Callable[[int], None]


class Stage:
    name = ""
    model = True
    reusable = False
    schema: dict = {}
    system = ""
    max_out = 4000
    timeout_s = 240.0
    capabilities: frozenset = frozenset()
    max_cost: float | None = None

    def plan(self, c: Ctx) -> dict[str, Any]:
        """{item key: payload}"""
        raise NotImplementedError

    def render(self, c: Ctx, key: str, payload: Any) -> str:
        raise NotImplementedError

    def accept(self, c: Ctx, key: str, payload: Any, res: LLMResult) -> tuple[dict, Commit | None]:
        raise NotImplementedError

    def work(self, c: Ctx, key: str, payload: Any) -> dict:
        raise NotImplementedError

    def request(self, c: Ctx, key: str, payload: Any) -> LLMRequest:
        return LLMRequest(self.name, self.system, self.render(c, key, payload), self.schema, c.cfg.model, c.cfg.efforts[self.name],
                          self.capabilities, self.max_out, self.timeout_s, self.max_cost)


def text_of(p: dict[str, Any]) -> str:
    return f"{p['title'] or ''}\n{p['selftext'] or ''}"


def author_key(pid: int, author: str | None) -> str | None:
    if not author or author.lower() in ("[deleted]", "[removed]", "automoderator"):
        return None
    return hashlib.sha256(f"{pid}|{author.lower()}".encode()).hexdigest()[:16]


# ------------------------------------------------------------------------------------------------------ collection
class Collect(Stage):
    name, model = "collect", False

    def plan(self, c):
        return {s: None for s in c.cfg.subreddits} if c.cfg.collect else {}

    def work(self, c, key, payload):
        r = c.svc.search_posts(subreddit=key, after=c.run["created_at"] - c.cfg.window_days * DAY, limit=1, max_requests=c.cfg.requests_per_source)
        pv = r["provenance"]
        if pv["errors"] and not pv["new_or_updated_posts"]:
            raise SourceUnavailable("; ".join(pv["errors"])[:400])
        return {"requests": pv["requests_made"], "posts": pv["new_or_updated_posts"], "complete": pv["status"] == "ok"}


class Triage(Stage):
    name, reusable, system, schema = "triage", True, P.TRIAGE_SYS, P.TRIAGE

    def plan(self, c):
        end = c.run["created_at"]
        by_sub: dict[str, list] = {}
        seen = set()
        for p in c.repo.engine_candidate_posts(c.cfg.subreddits, end - c.cfg.window_days * DAY, end):
            h = re.sub(r"\W+", " ", text_of(p).lower()).strip()
            if h not in seen:                       # the same text posted in several places
                seen.add(h)
                by_sub.setdefault(p["subreddit_lc"], []).append(p["id"])
        ids, queues = [], [by_sub[s] for s in sorted(by_sub)]
        while len(ids) < c.cfg.max_posts and any(queues):   # one from each community in turn
            for q in queues:
                if q and len(ids) < c.cfg.max_posts:
                    ids.append(q.pop(0))
        n = c.cfg.triage_batch
        return {f"batch-{i // n + 1:03}": ids[i:i + n] for i in range(0, len(ids), n)}

    def render(self, c, key, payload):
        posts = [c.repo.engine_thread(i, 0)[0] for i in payload]
        body = "\n\n".join(f"[post {p['id']}] r/{p['subreddit']}\nTitle: {fenced(p['title'] or '')}\n{fenced((p['selftext'] or '')[:2000])}" for p in posts)
        return f"Research objective: {c.run['objective']}\n\n<data>\n{body}\n</data>"

    def accept(self, c, key, payload, res):
        rows = {r["id"]: r for r in res.output["results"] if r["id"] in payload}
        if missing := [i for i in payload if i not in rows]:
            raise BadAnswer(f"{len(missing)} of {len(payload)} posts were not labelled")
        return {"results": list(rows.values())}, None


def ranked_posts(c: Ctx) -> list[str]:
    """Several fields decide, not one flag: identical runs changed the single worth-reading flag for 1 post in 9."""
    rows = [r for o in c.repo.engine_outputs(c.id, "triage").values() for r in o["results"]]
    scored = []
    for r in rows:
        if r["signal_type"] not in DEMAND or r["speaker"] == "seller":
            continue
        s = (DEMAND[r["signal_type"]] + 2 * (r["speaker"] == "first_hand") + 2 * r["worth_deepening"] + (r["context"] == "business")
             - {"low": 0, "medium": 1, "high": 3}[r["promo_risk"]])
        if s >= 4:
            scored.append((-s, r["id"]))
    return [i for _, i in sorted(scored)][:c.cfg.max_threads]


class Deepen(Stage):
    name, model = "deepen", False

    def plan(self, c):
        if not c.cfg.collect:
            return {}
        todo = [i for i in ranked_posts(c) if c.repo.get_post(i)["comments_fetched_at"] is None]
        return dict.fromkeys(todo[:c.cfg.max_comment_fetches])

    def work(self, c, key, payload):
        r = c.svc.fetch_comments(key)
        if "error" in r:
            raise SourceUnavailable(r["error"])
        return {"comments": r["comments_stored"]}


# ------------------------------------------------------------------------------------------------------ extraction
class Extract(Stage):
    name, reusable, system, schema, max_out = "extract", True, P.EXTRACT_SYS, P.EXTRACT, 6000

    def plan(self, c):
        rich, plain = [], []
        for i in ranked_posts(c):
            (rich if c.repo.engine_thread(i, 1)[1] else plain).append(i)
        n = c.cfg.extract_batch
        units = [[i] for i in rich] + [plain[k:k + n] for k in range(0, len(plain), n)]
        return {f"unit-{k:03}": u for k, u in enumerate(units, 1)}

    def _items(self, c, payload):
        """[(post, {item id: (kind, author, time, text shown to the model)})]"""
        out = []
        for pid in payload:
            post, comments = c.repo.engine_thread(pid, c.cfg.comments_per_thread)
            items = {post["id"]: ("post", post["author"], post["created_utc"], fenced(text_of(post)[:4000]))}
            items |= {x["id"]: ("comment", x["author"], x["created_utc"], fenced(x["body"][:1200])) for x in comments}
            out.append((post, items))
        return out

    def render(self, c, key, payload):
        parts = []
        for post, items in self._items(c, payload):
            people: dict = {}                       # names never reach the model
            for iid, (kind, who, _, text) in items.items():
                tag = people.setdefault(who, f"person{len(people) + 1}")
                parts.append(f"[item {iid}] {kind} in r/{post['subreddit']} by {tag}\n{text}")
        return "<data>\n" + "\n\n".join(parts) + "\n</data>"

    def accept(self, c, key, payload, res):
        where = {iid: (post, it) for post, items in self._items(c, payload) for iid, it in items.items()}
        rows, bad = [], 0
        for s in res.output["signals"]:
            post, it = where.get(s["item_id"], (None, None))
            if not it or len(s["quote"].strip()) < 12 or s["quote"] not in it[3]:
                bad += 1                            # never repaired, only counted
                continue
            rows.append({"run_id": c.id, "project_id": c.pid, "post_id": post["id"], "item_kind": it[0], "item_id": s["item_id"],
                         "author_key": author_key(c.pid, it[1]), "community": post["subreddit_lc"], "said_at": it[2], "stance": s["stance"],
                         "role": s["role"], "certainty": s["certainty"], "actor": s["actor"], "job": s["job"], "obstacle": s["obstacle"],
                         "workaround": s["workaround"], "tools_json": json.dumps(s["tools"], ensure_ascii=False), "payment": s["payment"], "quote": s["quote"],
                         "created_at": c.svc._now()})
        if bad > 2 and bad > len(rows):
            raise BadAnswer(f"{bad} of {bad + len(rows)} quotes do not match the text")
        return {"signals": len(rows), "quotes_rejected": bad}, lambda now: c.repo.engine_add_signals(rows)


# ------------------------------------------------------------------------------------------------------ clustering
class Cluster(Stage):
    name, system, schema, max_out, timeout_s = "cluster", P.CLUSTER_SYS, P.CLUSTER, 12000, 400.0

    def plan(self, c):
        sig = [s for s in c.repo.engine_signals(c.id) if s["role"] != "seller"]
        # demand first, so that a cut (reported) loses the least useful statements
        sig.sort(key=lambda s: (s["stance"] != "supports", s["role"] != "first_hand", s["certainty"] != "clear", s["id"]))
        ids = [s["id"] for s in sig]
        return {"all": {"ids": sorted(ids[:c.cfg.max_signals]), "left_out": len(ids[c.cfg.max_signals:])}} if len(ids) >= 2 else {}

    def render(self, c, key, payload):
        want = set(payload["ids"])
        return "<data>\n" + "\n".join(
            one_line(f"s{s['id']} | {s['actor']} | {s['job']} | {s['obstacle']}") + (" | against" if s["stance"] == "against" else "")
            for s in c.repo.engine_signals(c.id) if s["id"] in want) + "\n</data>"

    def accept(self, c, key, payload, res):
        by_id = {s["id"]: s for s in c.repo.engine_signals(c.id)}
        free, groups, ignored = set(payload["ids"]), [], 0
        for g in res.output["clusters"]:
            ids = [i for i in dict.fromkeys(g["signals"]) if i in free]
            ignored += len(g["signals"]) - len(ids)     # unknown ids, or already in another group
            if len(ids) >= 2:
                free -= set(ids)
                groups.append((g, ids))

        def commit(now):
            for n, (g, ids) in enumerate(groups, 1):
                c.repo.engine_add_opportunity(c.id, c.pid, f"c{n:03}", g["title"], g["problem"], g["customer"],
                                              outcome.count_evidence([by_id[i] for i in ids]), ids, now)
        return {"groups": len(groups), "ungrouped": len(free), "ignored_ids": ignored, "left_out": payload["left_out"]}, commit


def by_evidence(c: Ctx) -> list[dict[str, Any]]:
    ops = [o for o in c.repo.engine_opportunities(c.id) if outcome.worth_investigating(o["evidence"])]
    return sorted(ops, key=lambda o: (not outcome.enough_evidence(o["evidence"]), -o["evidence"]["threads"], -o["evidence"]["authors"], o["id"]))


class PerOpportunity(Stage):
    def opp(self, c: Ctx, key: str) -> dict[str, Any]:
        return next(o for o in c.repo.engine_opportunities(c.id) if o["cluster_key"] == key)


class Verify(PerOpportunity):
    name, system, schema, max_out = "verify", P.VERIFY_SYS, P.VERIFY, 2500
    MAX_SHOWN = 60

    def plan(self, c):
        return {o["cluster_key"]: None for o in by_evidence(c)[:c.cfg.max_verified]}

    def render(self, c, key, payload):
        o = self.opp(c, key)
        rows = c.repo.engine_opportunity_signals(o["id"])[:self.MAX_SHOWN]
        head = [one_line(f"Problem: {o['problem']}"), one_line(f"Customer: {o['customer']}")]
        said = [one_line(f"s{s['id']} | {s['stance']} | r/{s['community']} | {s['quote']}") for s in rows]
        return "<data>\n" + "\n".join(head) + "\n</data>\n\n<data>\n" + "\n".join(said) + "\n</data>"

    def accept(self, c, key, payload, res):
        o, out = self.opp(c, key), res.output
        rows = c.repo.engine_opportunity_signals(o["id"])
        same = {s["id"] for s in out["signals"] if s["same_problem"]}
        keep = [s for s in rows if s["id"] in same]     # not confirmed means not counted
        drop = [s["id"] for s in rows if s["id"] not in same]
        ev = outcome.count_evidence(keep)
        brief = clean_brief(out["brief"])

        def commit(now):
            c.repo.engine_drop_signals(o["id"], drop)
            c.repo.engine_update_opportunity(o["id"], title=out["title"], problem=out["problem"], customer=out["customer"], evidence_json=ev)
            c.repo.engine_put_statements(o["id"], ("source",), [
                {"ref": f"S{n}", "class": "source", "topic": s["stance"], "text": s["quote"], "signal_id": s["id"]} for n, s in enumerate(keep, 1)], now)
        return {"brief": brief, "removed": len(drop), "kept": len(keep)}, commit


# ------------------------------------------------------------------------------------------------------ market and judgement
class Research(PerOpportunity):
    name, system, schema, max_out, timeout_s = "research", P.RESEARCH_SYS, P.RESEARCH, 8000, 600.0
    capabilities = frozenset({"web_search", "web_fetch"})
    max_cost = 0.50

    def plan(self, c):
        done = c.repo.engine_outputs(c.id, "verify")
        keys = [o["cluster_key"] for o in by_evidence(c) if o["cluster_key"] in done]
        return {k: done[k]["brief"] for k in keys[:c.cfg.max_researched]}

    def render(self, c, key, payload):
        return f"Opportunity:\n<data>\n{fenced(payload)}\n</data>\nConstraint: built and run by one person, near-zero ongoing maintenance, must earn revenue."

    def accept(self, c, key, payload, res):
        o, seen = self.opp(c, key), set(res.trace.get("urls", []))
        facts = [f for f in res.output["facts"] if norm_url(f["url"]) in seen]
        unseen = len(res.output["facts"]) - len(facts)
        if not facts and not res.output["not_found"]:
            raise BadAnswer("no fact with a link that was actually opened or found")
        rows = [{"ref": f"E{n}", "class": "external", "topic": f["kind"], "url": norm_url(f["url"]), "excerpt": f["excerpt"][:300],
                 "text": (f"{f['name']}: " if f["name"] and f["name"].lower() not in f["statement"].lower() else "") + f["statement"]}
                for n, f in enumerate(facts, 1)]
        return ({"facts": len(rows), "links_rejected": unseen, "not_found": res.output["not_found"], "solved_by_existing": res.output["solved_by_existing"]},
                lambda now: c.repo.engine_put_statements(o["id"], ("external",), rows, now))


def dossier(c: Ctx, o: dict[str, Any]) -> tuple[str, set[str]]:
    st = [s for s in c.repo.engine_statements(o["id"]) if s["class"] in ("source", "external")]
    sig = {s["id"]: s for s in c.repo.engine_opportunity_signals(o["id"])}
    src = [s for s in st if s["class"] == "source"][:30]
    ext = [s for s in st if s["class"] == "external"]
    r, e = c.repo.engine_outputs(c.id, "research")[o["cluster_key"]], o["evidence"]
    lines = ["The opportunity:", "<data>", one_line(f"Problem: {o['problem']}"), one_line(f"Customer: {o['customer']}"),
             one_line(f"Searched for but not found: {'; '.join(r['not_found']) or 'nothing'}"), "</data>",
             f"Counted by code: {e['authors']} independent first-hand authors in {e['threads']} threads, {e['communities']} communities, "
             f"{e['weeks']} weeks; {e['against']} disagree; {e['stated_payment']} mention paying.",
             f"Existing products solve this: {r['solved_by_existing']}", "",
             "Statements from discussions:", "<data>"]
    for s in src:
        g = sig[s["signal_id"]]
        lines.append(one_line(f"{s['ref']} ({g['stance']}, {g['role']}, payment: {g['payment']}, workaround: {g['workaround'] or 'not stated'}): {s['text']}"))
    lines += ["</data>", "", "Facts from the web:", "<data>"] + [one_line(f"{s['ref']} ({s['topic']}): {s['text']} [{s['url']}]") for s in ext] + ["</data>"]
    return "\n".join(lines), {s["ref"] for s in src + ext}


class Evaluate(PerOpportunity):
    name, system, schema, max_out = "evaluate", P.EVALUATE_SYS, P.EVALUATE, 4000

    def plan(self, c):
        return dict.fromkeys(c.repo.engine_outputs(c.id, "research"))

    def render(self, c, key, payload):
        return dossier(c, self.opp(c, key))[0]

    def accept(self, c, key, payload, res):
        o = self.opp(c, key)
        ev = outcome.clean_evaluation(res.output, dossier(c, o)[1])
        rows = [{"ref": f"I{n}", "class": "inference", "text": i["text"], "refs": i["refs"]} for n, i in enumerate(ev["inferences"], 1)]
        rows += [{"ref": f"A{n}", "class": "assumption", "text": a["text"], "excerpt": a["how_to_test"]} for n, a in enumerate(ev["assumptions"], 1)]
        return {"evaluation": ev}, lambda now: c.repo.engine_put_statements(o["id"], ("inference", "assumption"), rows, now)


class Skeptic(PerOpportunity):
    name, system, schema, max_out = "skeptic", P.SKEPTIC_SYS, P.SKEPTIC, 2500

    def plan(self, c):
        return {k: v["evaluation"]["product_concept"] for k, v in c.repo.engine_outputs(c.id, "evaluate").items()}

    def render(self, c, key, payload):          # it does not see the first evaluation's ratings
        return f"Product concept:\n<data>\n{one_line(payload)}\n</data>\n{dossier(c, self.opp(c, key))[0]}"

    def accept(self, c, key, payload, res):
        return outcome.clean_objections(res.output, dossier(c, self.opp(c, key))[1]), None


STAGES: list[Stage] = [Collect(), Triage(), Deepen(), Extract(), Cluster(), Verify(), Research(), Evaluate(), Skeptic()]
