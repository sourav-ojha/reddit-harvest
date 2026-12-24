"""Command line: same service layer as the MCP server."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Optional

import typer

from .config import PROJECT_ROOT, Settings
from .service import HarvestService

app = typer.Typer(add_completion=False, help="reddit-harvest: local-first Reddit research store")


def _svc() -> HarvestService:
    return HarvestService()


def _out(obj) -> None:
    typer.echo(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


@app.command()
def init() -> None:
    """Create the database and apply migrations."""
    s = Settings()
    svc = HarvestService(s)
    _out(svc.repo.stats())


@app.command()
def status() -> None:
    """Sources, breakers, recent fetches, store size."""
    _out(_svc().source_status())


@app.command()
def subs(names: list[str] = typer.Argument(None), prefix: Optional[str] = typer.Option(None)) -> None:
    """Validate subreddits by name, or list by prefix."""
    _out(_svc().find_subreddits(names=names or None, prefix=prefix))


@app.command()
def search(
    subreddit: Optional[str] = typer.Option(None, "--sub", "-s"),
    query: Optional[str] = typer.Option(None, "--query", "-q"),
    author: Optional[str] = None,
    after: Optional[str] = None,
    before: Optional[str] = None,
    sort: str = "new",
    limit: int = 25,
    local_only: bool = False,
    max_requests: int = 3,
) -> None:
    """Search posts (local-first, fills gaps from archives)."""
    _out(_svc().search_posts(query=query, subreddit=subreddit, author=author, after=after, before=before, sort=sort,
                             limit=limit, local_only=local_only, max_requests=max_requests))


@app.command()
def post(post_id: str, comments: int = 10) -> None:
    """Show a post with top stored comments."""
    _out(_svc().get_post(post_id, comments=comments))


@app.command()
def comments(post_id: str, force: bool = False) -> None:
    """Fetch and store a post's comment tree."""
    _out(_svc().fetch_comments(post_id, force=force))


@app.command()
def sql(query: str, max_rows: int = 50) -> None:
    """Read-only SQL against the local store."""
    _out(_svc().query_local(query, max_rows=max_rows))



eval_app = typer.Typer(help="Evaluation harness (Research Quality v1): measure labelling quality on an isolated set")
app.add_typer(eval_app, name="eval")


@eval_app.command("status")
def eval_status_cmd(set: Optional[str] = typer.Argument(None)) -> None:
    """List evaluation sets, or show one."""
    _out(_svc().eval_status(set))


@eval_app.command("build")
def eval_build_cmd(name: str, project: str, size: int = 60, test_size: int = 20, seed: int = 20260101,
                   dry_run: bool = typer.Option(False, "--dry-run")) -> None:
    """Build an isolated, stratified evaluation set from a project's stored posts (use --dry-run to preview)."""
    _out(_svc().eval_build_set(name, project, size=size, test_size=test_size, seed=seed, dry_run=dry_run))


@eval_app.command("score")
def eval_score_cmd(set: str, run: str, split: str = "dev", details: bool = True) -> None:
    """Score a run against the reference (dev split; the holdout is scored through the MCP tool with confirm_holdout)."""
    if split != "dev":
        typer.echo("the holdout is scored only through eval_score with confirm_holdout=true", err=True)
        raise typer.Exit(2)
    _out(_svc().eval_score(set, run, split, False, details))

run_app = typer.Typer(help="Research runs: from an objective to a ranked report of product opportunities")
app.add_typer(run_app, name="run")


def _provider():
    from .engine.llm import ClaudeCodeProvider

    return ClaudeCodeProvider()


def _fail(msg: object) -> None:
    typer.echo(str(msg), err=True)
    raise typer.Exit(2)


def _run_or_fail(svc: HarvestService, run_id: int) -> dict:
    return svc.repo.engine_run(run_id) or _fail(f"run {run_id} does not exist")


def _execute(svc: HarvestService, run_id: int) -> None:
    import logging

    from .engine.runner import EngineBusy, Runner

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        status = Runner(svc, _provider()).run(run_id)
    except EngineBusy as e:
        _fail(e)
    r, sp = svc.repo.engine_run(run_id), svc.repo.engine_spend(run_id)
    typer.echo(f"run {run_id}: {status}" + (f" - {r['status_reason']}" if r["status_reason"] else ""))
    typer.echo(f"usage: ${sp['settled_usd']:.2f} list-price equivalent of ${r['budget_usd']:.2f} (subscription use, not billed), {sp['calls']} calls")
    if r["report_path"]:
        typer.echo(f"report: {r['report_path']}")
    if status not in ("completed", "cancelled"):
        typer.echo(f"continue with: harvest run {'retry' if status == 'blocked' else 'resume'} {run_id}")
        raise typer.Exit(1)


@run_app.command("start")
def run_start(
    project: str = typer.Option(..., "--project", "-p"),
    objective: str = typer.Option(..., "--objective", "-o"),
    subs: Optional[str] = typer.Option(None, "--subs", help="comma-separated; default: the project's core and candidate communities"),
    max_opportunities: int = typer.Option(5, "--max", help="ceiling for the shortlist, 1 to 5; never filled up"),
    budget: float = typer.Option(15.0, help="limit as list-price equivalent in US dollars, at most 15"),
    max_posts: int = 1000,
    days: int = typer.Option(180, help="only posts of the last N days"),
    collect: bool = typer.Option(True, "--collect/--no-collect", help="ask the archives for new posts and comments first"),
    dry_run: bool = typer.Option(False, "--dry-run", help="show what would be read and the limits; start nothing"),
) -> None:
    """Start a research run and wait for its report."""
    from .engine.runner import RunConfig, Runner

    svc = _svc()
    try:
        cfg = RunConfig(subreddits=[s.strip() for s in subs.split(",") if s.strip()] if subs else [], collect=collect, window_days=days,
                        max_posts=max_posts, max_opportunities=max_opportunities, budget_usd=budget)
        if budget < (need := Runner(svc, _provider()).minimum_budget(cfg)):
            _fail(f"a limit of ${budget:.2f} is too small: with less than ${need:.2f} at least one stage could not start any call")
        if dry_run:
            p = svc.repo.project_row(project) or _fail(f"project {project!r} does not exist")
            names = cfg.subreddits or [s["subreddit"] for s in svc.repo.project_sources(p["id"]) if s["role"] in ("core", "candidate")]
            names = [n.lower().removeprefix("r/") for n in names]
            now = svc._now()
            n = len(svc.repo.engine_candidate_posts(names, now - days * 86400, now)) if names else 0
            typer.echo(f"{n} stored posts in {len(names)} communities; at most {max_posts} are screened")
            typer.echo("limits (list-price equivalent): " + ", ".join(f"{k} ${v:.2f}" for k, v in cfg.stage_limits().items()) + f"; total ${budget:.2f}")
            return
        run_id = Runner(svc, _provider()).create(project, objective, cfg)
    except ValueError as e:
        _fail(e)
    typer.echo(f"run {run_id} started")
    _execute(svc, run_id)


@run_app.command("resume")
def run_resume(run_id: int) -> None:
    """Continue an interrupted or waiting run. Finished work is not repeated."""
    svc = _svc()
    _run_or_fail(svc, run_id)
    _execute(svc, run_id)


@run_app.command("retry")
def run_retry(run_id: int) -> None:
    """Try failed items again, then continue the run."""
    svc = _svc()
    r = _run_or_fail(svc, run_id)
    if r["status"] in ("completed", "cancelled"):
        _fail(f"run {run_id} is {r['status']}; start a new one")
    typer.echo(f"{svc.repo.engine_requeue_dead(run_id)} failed items queued again")
    _execute(svc, run_id)


@run_app.command("cancel")
def run_cancel(run_id: int) -> None:
    """Stop a run. Active calls finish; a report about the finished part is written."""
    from .engine.runner import EngineBusy, Runner

    svc = _svc()
    _run_or_fail(svc, run_id)
    svc.repo.engine_set_run(run_id, cancel_requested=1)
    try:
        typer.echo(f"run {run_id}: {Runner(svc, _provider()).run(run_id)}")      # not active: takes effect now
    except EngineBusy:
        typer.echo(f"run {run_id}: will stop after its active calls")


@run_app.command("status")
def run_status(run_id: Optional[int] = typer.Argument(None), as_json: bool = typer.Option(False, "--json")) -> None:
    """All runs, or progress, usage and problems of one."""
    from .engine.runner import EngineBusy, Runner

    svc = _svc()
    if run_id is None:
        _out(svc.repo.engine_runs())
        return
    r = _run_or_fail(svc, run_id)
    try:
        with Runner(svc, _provider()).lock():
            active = False
    except EngineBusy:
        active = True
    info = {k: r[k] for k in ("id", "project", "objective", "status", "status_reason", "report_path")}
    info |= {"process_active": active, "stages": {k: v for k, v in svc.repo.engine_stage_counts(run_id).items() if not k.startswith("plan:")},
             "list_price_equivalent_usd": svc.repo.engine_spend(run_id), "limit_usd": r["budget_usd"], "usage_by_stage": svc.repo.engine_usage(run_id),
             "subscription_windows_last_seen": svc.repo.engine_quota(run_id)[1], "problems": svc.repo.engine_problems(run_id)}
    if as_json:
        _out(info)
        return
    note = " (process is not running; use resume)" if r["status"] == "running" and not active else ""
    typer.echo(f"run {run_id} [{r['project']}]: {r['status']}{note}" + (f" - {r['status_reason']}" if r["status_reason"] else ""))
    for k, v in info["stages"].items():
        typer.echo(f"  {k:9}" + ", ".join(f"{n} {s}" for s, n in v.items()))
    sp = info["list_price_equivalent_usd"]
    typer.echo(f"  usage    ${sp['settled_usd']:.2f} settled + ${sp['reserved_usd']:.2f} reserved of ${r['budget_usd']:.2f} (list-price equivalent, not billed)")
    for p in info["problems"]:
        typer.echo(f"  problem  {p['stage']}: {p['items']} {p['status']} ({p['error_class']}) {(p['example'] or '')[:120]}")
    if r["report_path"]:
        typer.echo(f"  report   {r['report_path']}")


watch_app = typer.Typer(help="Manage synced subreddits")
app.add_typer(watch_app, name="watch")


@watch_app.command("add")
def watch_add(name: str, subreddit: Optional[str] = typer.Option(None, "--sub", "-s"), query: Optional[str] = None,
              author: Optional[str] = None, backfill_days: float = 30, every_hours: float = 24) -> None:
    """Keep a subreddit synced."""
    _out(_svc().watch_add(name, subreddit, query, author, backfill_days, every_hours))


@watch_app.command("list")
def watch_list() -> None:
    _out(_svc().watch_list())


@watch_app.command("remove")
def watch_remove(name: str) -> None:
    _out(_svc().watch_remove(name))


@app.command()
def sync(watch: Optional[str] = None, due: bool = typer.Option(False, "--due", help="only watches that are due"),
         max_requests: int = 6) -> None:
    """Run sync now (all enabled watches, one watch, or only due ones) and handle queued sync/comment requests."""
    svc = _svc()
    _out({"requests_handled": svc.process_requests(), "sync": svc.sync_run(watch, due, max_requests)})


@app.command()
def worker(interval: int = 60, once: bool = False) -> None:
    """Loop: handle queued sync/fetch_comments requests and run due watches. No LLM involved."""
    import time

    svc = _svc()
    while True:
        handled = svc.process_requests()
        res = svc.sync_run(only_due=True)
        if handled or res.get("results"):
            typer.echo(json.dumps({"handled": handled, "sync": res}, default=str))
        if once:
            break
        time.sleep(interval)


@app.command()
def ideas(status: Optional[str] = None, profile: Optional[str] = typer.Option(None, help="A,B for zero-maintenance")) -> None:
    """Ranked idea cards."""
    _out(_svc().idea_list(status=status, profiles=profile.split(",") if profile else None))


@app.command("ideas-rescore")
def ideas_rescore() -> None:
    """Recompute every idea's total_score with the current formula."""
    _out(_svc().idea_rescore())


@app.command()
def classified(taxonomy: str = "pain_point", limit: int = 20, project: str = "") -> None:
    """Classified items, best score first."""
    _out(_svc().get_classified(None if project else taxonomy, limit=limit, project=project or None))


@app.command()
def mcp() -> None:
    """Run the MCP server on stdio (register this command in Claude's MCP config)."""
    from .mcp_server import main
    main()


def _dashboard_guard(host: str, allow_remote: bool) -> None:
    if host not in ("127.0.0.1", "localhost", "::1") and not allow_remote:
        typer.echo(f"Refusing to bind {host}: the dashboard's write actions have no authentication. "
                   "Use 127.0.0.1, or pass --allow-remote if something else protects it.", err=True)
        raise typer.Exit(2)


def _datasette_metadata(s: Settings) -> dict:
    import yaml

    meta = yaml.safe_load((PROJECT_ROOT / "dashboard" / "metadata.yml").read_text())
    # Datasette names a database after its file stem; re-key the metadata to match whatever file is in use
    meta["databases"] = {s.db_path.stem: next(iter(meta["databases"].values()))}
    return meta


@app.command()
def dashboard(
    port: int = 8001,
    host: str = "127.0.0.1",
    allow_remote: bool = typer.Option(False, "--allow-remote", help="Bind a non-loopback host. The write actions have NO "
                                      "login: only use behind your own authentication (VPN, reverse proxy)."),
    no_raw: bool = typer.Option(False, "--no-raw", help="Do not mount the raw SQL browser (Datasette) at /raw."),
) -> None:
    """Dashboard: projects, sources, posts, findings, actions, post pages (raw SQL browser at /raw). It has write
    actions and no login, so it only binds to loopback unless --allow-remote is given."""
    _dashboard_guard(host, allow_remote)
    s = Settings()
    s.ensure_dirs()
    svc = HarvestService(s)  # make sure db exists and is migrated
    from .web.app import serve

    serve(host, port, svc, None if no_raw else _datasette_metadata(s), allow_remote=allow_remote)


@app.command("dashboard-raw")
def dashboard_raw(
    port: int = 8002,
    host: str = "127.0.0.1",
    allow_remote: bool = typer.Option(False, "--allow-remote"),
) -> None:
    """The original stage-A dashboard on its own: Datasette over the local database (canned queries, SQL)."""
    _dashboard_guard(host, allow_remote)
    s = Settings()
    s.ensure_dirs()
    HarvestService(s)
    import tempfile

    import yaml

    tmp = Path(tempfile.mkdtemp(prefix="harvest-ds-")) / "metadata.yml"
    tmp.write_text(yaml.safe_dump(_datasette_metadata(s), sort_keys=False))
    cmd = [sys.executable, "-m", "datasette", "serve", str(s.db_path), "--host", host, "--port", str(port),
           "--metadata", str(tmp)]
    typer.echo(f"Raw SQL dashboard: http://{host}:{port}  (Ctrl-C to stop)")
    raise SystemExit(subprocess.call(cmd))


if __name__ == "__main__":
    app()
