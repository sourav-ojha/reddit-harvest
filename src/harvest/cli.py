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
