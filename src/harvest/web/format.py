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


def iso_day(ts: int | float | None) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d") if ts else ""


def hl(text: str | None) -> Markup:
    """FTS snippet with \x02 / \x03 markers around matches -> escaped text with <mark> around the matches."""
    return Markup(str(escape(text or "")).replace("\x02", "<mark>").replace("\x03", "</mark>"))


def mmdd(ts: int | float | None) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%m-%d") if ts else ""


def bar_chart(series: list[dict], key1: str = "posts", key2: str = "positives", width: int = 720, height: int = 170,
              label_every: int = 7) -> Markup:
    """Server-rendered SVG bars: key1 as the full bar, key2 drawn on top in a second colour. No JavaScript, no library."""
    n = len(series)
    if not n:
        return Markup('<p class="muted small">No data in this window.</p>')
    left, bottom, top = 34, 22, 8
    top_val = max(max((r.get(key1) or 0) for r in series), 1)
    plot_h = height - bottom - top
    bw = (width - left - 6) / n
    out = [f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="Daily counts">']
    for frac in (0, 0.5, 1):
        y = top + plot_h * (1 - frac)
        out.append(f'<line class="grid" x1="{left}" x2="{width - 4}" y1="{y:.1f}" y2="{y:.1f}"/>'
                   f'<text x="{left - 5}" y="{y + 3:.1f}" text-anchor="end">{int(round(top_val * frac))}</text>')
    for i, r in enumerate(series):
        x = left + i * bw
        h1 = plot_h * (r.get(key1) or 0) / top_val
        h2 = plot_h * (r.get(key2) or 0) / top_val
        title = f'{day(r["day"])}: {r.get(key1) or 0} posts, {r.get(key2) or 0} pain points'
        if h1:
            out.append(f'<rect class="bar1" x="{x:.1f}" y="{top + plot_h - h1:.1f}" width="{max(bw - 1, 1):.1f}" height="{h1:.1f}"><title>{escape(title)}</title></rect>')
        if h2:
            out.append(f'<rect class="bar2" x="{x:.1f}" y="{top + plot_h - h2:.1f}" width="{max(bw - 1, 1):.1f}" height="{h2:.1f}"><title>{escape(title)}</title></rect>')
        if i % label_every == 0:
            out.append(f'<text x="{x:.1f}" y="{height - 6}">{mmdd(r["day"])}</text>')
    out.append("</svg>")
    return Markup("".join(out))


def register(env) -> None:
    env.filters.update(md=md, when=when, day=day, ago=ago, pct=pct, reddit=reddit, snippet=snippet, hl=hl, mmdd=mmdd)
    env.globals["bar_chart"] = bar_chart
    env.globals["escape"] = escape
