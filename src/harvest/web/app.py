"""Dashboard v2 (phase B): Home, Project (overview, sources, posts, findings, ideas, actions, log), Post page,
Subreddits, Search, Sync. Server-rendered, localhost-only by default. Raw SQL browser (Datasette) is mounted at /raw."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from ..service import HarvestService
from ..store.repo_ws import norm_sub
from . import format as fmt
from . import security

HERE = Path(__file__).parent
PAGE = 50
FLASH = {
    "saved": "Saved.", "queued": "Queued for Claude. It picks this up with get_pending_requests in its next session.",
    "queued_worker": "Queued. The worker (harvest worker) or `harvest sync` runs it.", "created": "Created.",
    "removed": "Removed.", "watching": "Watch added: it keeps this source synced.", "nowatch": "Add a watch first.",
    "bad": "That input was not valid.", "tagged": "Tag added.", "untagged": "Tag removed.",
}
ROLES = ("core", "candidate", "rejected")


def build_app(svc: HarvestService, allowed_hosts: set[str], datasette_app: Any | None = None) -> Starlette:
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    fmt.register(templates.env)
    templates.env.globals["has_raw"] = datasette_app is not None
    repo = svc.repo

    # ------------------------------------------------------------------------------ helpers --
    def render(request: Request, name: str, status_code: int = 200, **ctx: Any) -> Response:
        ctx.update(csrf=security.csrf_token(request), flash=FLASH.get(request.query_params.get("m", "")),
                   path=request.url.path, now=svc._now())
        resp = templates.TemplateResponse(request, name, ctx, status_code=status_code)
        security.ensure_cookie(request, resp)
        return resp

    def project_or_404(pid: int) -> dict[str, Any]:
        p = repo.project_row(pid)
        if not p:
            raise HTTPException(404, "No such project")
        return p

    def project_ctx(p: dict[str, Any], tab: str) -> dict[str, Any]:
        return {"project": p, "tab": tab, "counts": repo.project_counts(p["id"])}

    async def post_form(request: Request) -> dict[str, str]:
        form = await request.form()
        if not security.verify_csrf(request, str(form.get("csrf") or "")):
            raise HTTPException(403, "Bad or missing CSRF token. Reload the page and try again.")
        return {k: str(v) for k, v in form.items() if k != "csrf"}

    def back(form: dict[str, str], default: str, flash: str | None = None) -> RedirectResponse:
        target = form.get("next") or default
        if not target.startswith("/") or target.startswith("//") or "\\" in target:
            target = default
        if flash:
            sep = "&" if "?" in target else "?"
            target = f"{target}{sep}{urlencode({'m': flash})}"
        return RedirectResponse(target, status_code=303)

    def intp(v: str | None, default: int = 0) -> int:
        try:
            return int(v)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return default

    # ---------------------------------------------------------------------------------- pages --
    def home(request: Request):
        ov = svc.workspace_overview()
        for p in ov["projects"]:
            p["summary_snippet"] = fmt.snippet(p.get("summary_md"), 240)
        return render(request, "home.html", **ov)

    def project_overview(request: Request):
        p = project_or_404(request.path_params["pid"])
        pid = p["id"]
        counts = repo.project_counts(pid)
        sources = repo.project_sources(pid)
        summ = repo.latest_summary(pid)
        backlog = repo.subreddit_backlog([s["subreddit"] for s in sources if s["role"] != "rejected"])
        steps = svc._next_steps(p, counts, [svc._source_view(s) for s in sources], summ)
        return render(request, "project_overview.html", project=p, tab="overview", counts=counts, summary=summ,
                      sources=[s for s in sources if s["role"] != "rejected"],
                      rejected=[s for s in sources if s["role"] == "rejected"], backlog=backlog,
                      findings=repo.project_findings(pid, limit=6), actions=repo.project_actions(pid, "open", 8),
                      ideas=repo.project_ideas(pid, p["name"])[:6], next_steps=steps, tags=repo.list_tags(pid, 20))

    def project_sources(request: Request):
        p = project_or_404(request.path_params["pid"])
        sources = repo.project_sources(p["id"])
        return render(request, "project_sources.html", **project_ctx(p, "sources"), sources=sources, roles=ROLES,
                      backlog=repo.subreddit_backlog([s["subreddit"] for s in sources]))

    def project_posts(request: Request):
        p = project_or_404(request.path_params["pid"])
        q = request.query_params
        page = max(1, intp(q.get("page"), 1))
        label = q.get("label", "all")
        if label not in ("all", "positive", "reviewed", "unreviewed", "insight", "actionable"):
            label = "all"
        sort = q.get("sort", "recent")
        search = (q.get("q") or "").strip() or None
        try:
            res = repo.project_posts(p["id"], subreddit=q.get("sub") or None, tag=q.get("tag") or None, label=label,
                                     q=search, sort=sort, limit=PAGE, offset=(page - 1) * PAGE)
            err = None
        except Exception as e:  # noqa: BLE001  FTS5 syntax errors in the search box must not become a 500
            res, err = {"total": 0, "rows": []}, f"Search syntax not understood: {e}"
        subs = [s["subreddit"] for s in repo.project_sources(p["id"]) if s["role"] != "rejected"]
        return render(request, "project_posts.html", **project_ctx(p, "posts"), res=res, page=page, per=PAGE, subs=subs,
                      tags=repo.list_tags(p["id"], 60), f={"sub": q.get("sub", ""), "tag": q.get("tag", ""), "label": label,
                                                         "sort": sort, "q": search or ""}, err=err)

    def project_findings(request: Request):
        p = project_or_404(request.path_params["pid"])
        status = request.query_params.get("status") or None
        fs = repo.project_findings(p["id"], status=status if status in ("new", "confirmed", "rejected") else None)
        for f in fs:
            f["evidence"] = repo.finding_evidence(f["id"])
            f["tag_list"] = [t["name"] for t in repo.item_tags("finding", str(f["id"]))]
        return render(request, "project_findings.html", **project_ctx(p, "findings"), findings=fs, status=status,
                      ideas=repo.project_ideas(p["id"], p["name"]))

    def project_actions(request: Request):
        p = project_or_404(request.path_params["pid"])
        acts = repo.project_actions(p["id"], None)
        groups = {s: [a for a in acts if a["status"] == s] for s in ("doing", "todo", "done", "dropped")}
        return render(request, "project_actions.html", **project_ctx(p, "actions"), groups=groups,
                      findings=repo.project_findings(p["id"], limit=50), ideas=repo.project_ideas(p["id"], p["name"]))

    def project_log(request: Request):
        p = project_or_404(request.path_params["pid"])
        notes = [dict(r) for r in repo.conn.execute(
            "SELECT id, title, body_md, created_at FROM notes WHERE project_id=? ORDER BY id DESC", (p["id"],))]
        return render(request, "project_log.html", **project_ctx(p, "log"), activity=repo.activity(p["id"], 100),
                      summaries=repo.summaries(p["id"]), notes=notes)

    def post_page(request: Request):
        pid_ = request.path_params["post_id"]
        post = repo.conn.execute("SELECT * FROM posts WHERE id=?", (pid_,)).fetchone()
        if not post:
            raise HTTPException(404, "Post not stored locally")
        post = dict(post)
        comments = repo.post_comments(pid_)
        projects = repo.post_projects(pid_)
        return render(request, "post.html", post=post, comments=comments, projects=projects,
                      tags=repo.item_tags("post", pid_), all_tags=repo.list_tags(None, 200),
                      insights=repo.item_insights("post", pid_), classes=repo.post_classifications(pid_),
                      findings=repo.post_findings(pid_), url=fmt.reddit(post["permalink"]),
                      active_project=projects[0]["id"] if projects else None)

    def idea_page(request: Request):
        iid = request.path_params["iid"]
        idea = repo.get_idea(iid)
        if not idea:
            raise HTTPException(404, "No such idea")
        return render(request, "idea.html", idea=idea, evidence=repo.idea_evidence(iid),
                      project=repo.project_row(idea["project_id"]) if idea.get("project_id") else None,
                      tags=repo.item_tags("idea", str(iid)))

    def subreddits_page(request: Request):
        return render(request, "subreddits.html", subs=repo.all_subreddits_overview())

    def search_page(request: Request):
        q = (request.query_params.get("q") or "").strip()
        kind = "comments" if request.query_params.get("kind") == "comments" else "posts"
        items, err = [], None
        if q:
            try:
                items = svc.search_local(q, kind=kind, limit=50)["items"]
            except Exception as e:  # noqa: BLE001
                err = f"Search syntax not understood: {e}"
        return render(request, "search.html", q=q, kind=kind, items=items, err=err)

    def sync_page(request: Request):
        return render(request, "sync.html", sync=svc.sync_status(), health=svc.source_status())

    # --------------------------------------------------------------------------------- writes --
    async def new_project(request: Request):
        f = await post_form(request)
        name = f.get("name", "").strip()
        if not (1 <= len(name) <= 80):
            return back(f, "/", "bad")
        p = svc.project_create(name, goal=f.get("goal", "").strip() or None)
        return RedirectResponse(f"/p/{p['id']}?m=created", status_code=303)

    async def set_status(request: Request):
        pid = request.path_params["pid"]
        f = await post_form(request)
        r = svc.project_update(project_or_404(pid)["name"], status=f.get("status"), actor="dashboard")
        return back(f, f"/p/{pid}", "bad" if "error" in r else "saved")

    async def save_source(request: Request):
        pid = request.path_params["pid"]
        p = project_or_404(pid)
        f = await post_form(request)
        r = svc.project_add_subreddits(p["name"], [{"name": f.get("name", ""), "role": f.get("role") or None,
                                                     "why": f.get("why", "").strip() or None}], actor="dashboard")
        return back(f, f"/p/{pid}/sources", "bad" if "error" in r else "saved")

    async def remove_source(request: Request):
        pid = request.path_params["pid"]
        p = project_or_404(pid)
        f = await post_form(request)
        svc.project_remove_subreddit(p["name"], f.get("name", ""), actor="dashboard")
        return back(f, f"/p/{pid}/sources", "removed")

    async def watch_source(request: Request):
        pid = request.path_params["pid"]
        project_or_404(pid)
        f = await post_form(request)
        sub = norm_sub(f.get("name", ""))
        if not sub:
            return back(f, f"/p/{pid}/sources", "bad")
        r = svc.watch_add(f"{sub}-30d", subreddit=sub, backfill_days=30)
        return back(f, f"/p/{pid}/sources", "bad" if "error" in r else "watching")

    async def sync_source(request: Request):
        pid = request.path_params["pid"]
        project_or_404(pid)
        f = await post_form(request)
        w = f.get("watch", "")
        if not w or not repo.get_watch(w):
            return back(f, f"/p/{pid}/sources", "nowatch")
        svc.request_create("sync", {"watch": w}, by="dashboard")
        return back(f, f"/p/{pid}/sources", "queued_worker")

    async def add_action(request: Request):
        pid = request.path_params["pid"]
        p = project_or_404(pid)
        f = await post_form(request)
        r = svc.action_add(p["name"], f.get("title", ""), detail=f.get("detail", "").strip() or None,
                           owner=f.get("owner", "you"), priority=intp(f.get("priority"), 2), due=f.get("due") or None,
                           related_finding_id=intp(f.get("finding")) or None, related_idea_id=intp(f.get("idea")) or None,
                           actor="dashboard")
        return back(f, f"/p/{pid}/actions", "bad" if "error" in r else "saved")

    async def action_status(request: Request):
        aid = request.path_params["aid"]
        a = repo.get_action(aid)
        if not a:
            raise HTTPException(404, "No such action")
        f = await post_form(request)
        r = svc.action_update(aid, status=f.get("status"), actor="dashboard")
        return back(f, f"/p/{a['project_id']}/actions", "bad" if "error" in r else "saved")

    async def finding_status(request: Request):
        fid = request.path_params["fid"]
        fd = repo.get_finding(fid)
        if not fd:
            raise HTTPException(404, "No such finding")
        f = await post_form(request)
        r = svc.finding_update(fid, status=f.get("status"), actor="dashboard")
        return back(f, f"/p/{fd['project_id']}/findings", "bad" if "error" in r else "saved")

    async def idea_status(request: Request):
        iid = request.path_params["iid"]
        if not repo.get_idea(iid):
            raise HTTPException(404, "No such idea")
        f = await post_form(request)
        r = svc.idea_upsert(idea_id=iid, status=f.get("status"))
        return back(f, f"/idea/{iid}", "bad" if "error" in r else "saved")

    async def tag_post(request: Request):
        post_id = request.path_params["post_id"]
        f = await post_form(request)
        proj = repo.project_row(intp(f.get("project")))["name"] if intp(f.get("project")) and repo.project_row(intp(f.get("project"))) else None
        tags = [t for t in f.get("tag", "").replace(",", " ").split() if t][:8]
        r = svc.tag_items([{"kind": "post", "ref_id": post_id}], tags, project=proj, actor="dashboard") if tags else {"error": "x"}
        return back(f, f"/post/{post_id}", "bad" if "error" in r else "tagged")

    async def untag_post(request: Request):
        post_id = request.path_params["post_id"]
        f = await post_form(request)
        svc.untag("post", post_id, f.get("tag", ""))
        return back(f, f"/post/{post_id}", "untagged")

    async def fetch_comments(request: Request):
        post_id = request.path_params["post_id"]
        f = await post_form(request)
        svc.request_create("fetch_comments", {"post_id": post_id}, by="dashboard")
        return back(f, f"/post/{post_id}", "queued_worker")

    async def ask_claude(request: Request):
        pid = request.path_params["pid"]
        p = project_or_404(pid)
        f = await post_form(request)
        text = f.get("ask", "").strip()[:1000]
        if not text:
            return back(f, f"/p/{pid}", "bad")
        svc.request_create("other", {"project": p["name"], "ask": text}, by="dashboard")
        repo.log(pid, "dashboard", "asked Claude", text)
        return back(f, f"/p/{pid}", "queued")

    async def sync_all(request: Request):
        f = await post_form(request)
        svc.request_create("sync", {"watch": None}, by="dashboard")
        return back(f, "/sync", "queued_worker")

    async def forbidden(request: Request, exc: HTTPException):
        return render(request, "error.html", status_code=exc.status_code, code=exc.status_code, message=exc.detail)

    P = "/p/{pid:int}"
    routes: list[Any] = [
        Route("/", home), Route("/projects/new", new_project, methods=["POST"]),
        Route(P, project_overview), Route(P + "/sources", project_sources), Route(P + "/posts", project_posts),
        Route(P + "/findings", project_findings), Route(P + "/actions", project_actions), Route(P + "/log", project_log),
        Route(P + "/status", set_status, methods=["POST"]), Route(P + "/source", save_source, methods=["POST"]),
        Route(P + "/source/remove", remove_source, methods=["POST"]), Route(P + "/source/watch", watch_source, methods=["POST"]),
        Route(P + "/source/sync", sync_source, methods=["POST"]), Route(P + "/action", add_action, methods=["POST"]),
        Route(P + "/ask", ask_claude, methods=["POST"]),
        Route("/action/{aid:int}/status", action_status, methods=["POST"]),
        Route("/finding/{fid:int}/status", finding_status, methods=["POST"]),
        Route("/idea/{iid:int}", idea_page), Route("/idea/{iid:int}/status", idea_status, methods=["POST"]),
        Route("/post/{post_id:str}", post_page), Route("/post/{post_id:str}/tag", tag_post, methods=["POST"]),
        Route("/post/{post_id:str}/untag", untag_post, methods=["POST"]),
        Route("/post/{post_id:str}/fetch-comments", fetch_comments, methods=["POST"]),
        Route("/subreddits", subreddits_page), Route("/search", search_page), Route("/sync", sync_page),
        Route("/sync/all", sync_all, methods=["POST"]),
        Mount("/static", app=StaticFiles(directory=str(HERE / "static")), name="static"),
    ]
    if datasette_app is not None:
        routes.append(Mount("/raw", app=datasette_app))
    app = Starlette(
        routes=routes,
        middleware=[Middleware(security.HostGuard, allowed_hosts=allowed_hosts), Middleware(security.SecurityHeaders)],
        exception_handlers={HTTPException: forbidden},
    )
    app.state.svc = svc
    return app


def make_datasette(db_path: Path, metadata: dict[str, Any]):
    """Datasette ASGI app for the /raw mount, or None if it cannot be built."""
    try:
        from datasette.app import Datasette
    except Exception:  # noqa: BLE001
        return None
    ds = Datasette([str(db_path)], metadata=metadata, settings={"base_url": "/raw/"})
    return ds.app()


def serve(host: str, port: int, svc: HarvestService, metadata: dict[str, Any] | None, allow_remote: bool = False) -> None:
    import uvicorn

    allowed = {f"{h}:{port}" for h in ("127.0.0.1", "localhost", "[::1]")} | {"127.0.0.1", "localhost", "[::1]"}
    if allow_remote:
        allowed |= {f"{host}:{port}", host}
    ds_app = make_datasette(svc.repo.path and Path(svc.repo.path), metadata) if metadata is not None else None
    app = build_app(svc, allowed, ds_app)
    print(f"Dashboard: http://{host}:{port}  (Ctrl-C to stop)", file=sys.stderr)
    uvicorn.run(app, host=host, port=port, log_level="warning")
