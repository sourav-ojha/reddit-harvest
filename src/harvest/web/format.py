"""Template helpers: safe markdown, times, links. Reddit text is untrusted: it is always escaped, never rendered as HTML."""
from __future__ import annotations

import time
from datetime import datetime, timezone

from markdown_it import MarkdownIt
from markupsafe import Markup, escape

from ..normalize import reddit_url

_md = MarkdownIt("commonmark", {"html": False, "linkify": False, "breaks": False}).disable("image")


def _link_open(self, tokens, idx, options, env):  # bound to the renderer by add_render_rule, so `self` comes first
    t = tokens[idx]
    t.attrSet("rel", "noopener noreferrer nofollow")
    t.attrSet("target", "_blank")
    return self.renderToken(tokens, idx, options, env)


_md.add_render_rule("link_open", _link_open)


def md(text: str | None) -> Markup:
    """Claude-written markdown -> safe HTML (raw HTML is escaped, only http/https/mailto links, no images)."""
    return Markup(_md.render(text or ""))  # noqa: S704  (html disabled, links validated by markdown-it)


def when(ts: int | float | None, fmt: str = "%Y-%m-%d %H:%M") -> str:
    if not ts:
        return "never"
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime(fmt) + " UTC"


def day(ts: int | float | None) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")


def ago(ts: int | float | None, now: float | None = None) -> str:
    if not ts:
        return "never"
    d = (now or time.time()) - int(ts)
    if d < 0:
        return "in the future"
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if d >= n:
            return f"{int(d // n)}{unit} ago"
    return "just now"


def pct(x: float | None, digits: int = 0) -> str:
    return "–" if x is None else f"{x * 100:.{digits}f}%"


def reddit(permalink: str | None) -> str | None:
    return reddit_url(permalink) if permalink else None


def snippet(text: str | None, n: int = 220) -> str:
    t = " ".join((text or "").replace("*", "").replace("#", "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def register(env) -> None:
    env.filters.update(md=md, when=when, day=day, ago=ago, pct=pct, reddit=reddit, snippet=snippet)
    env.globals["escape"] = escape
