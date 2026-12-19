#!/usr/bin/env python3
"""Build the static directory page from shops.yaml -> docs/index.html (GitHub Pages serves /docs).

Usage:
    python build.py                       # only shops with status: verified (the real page)
    python build.py --preview-candidates  # also show candidates, clearly marked UNVERIFIED (local preview only, never publish)

Guardrails (the build fails instead of publishing a weak entry): a verified shop needs opt-in, a verified_on date and at
least one evidence line. Requires PyYAML.
"""
from __future__ import annotations

import argparse
import html
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import yaml

HERE = Path(__file__).parent
REPO_ISSUES_URL = "https://github.com/OWNER/REPO/issues/new?template=submit-shop.md"  # TODO owner: set after creating the repo

RULE = [
    "The shop owner asked to be listed (opt-in).",
    "The shop states it does not use generative AI for its products or listing photos.",
    "We saw process evidence: work-in-progress photos or video, timelapses, or a consistent portfolio history.",
    "Shop is real and active (reviews or sales history). A shop is removed on a credible report, no questions asked.",
]


def load(preview: bool) -> list[dict]:
    src = HERE / "shops.yaml"
    if not src.exists():
        sys.exit("shops.yaml not found (it is git-ignored: candidates stay private). Copy shops.example.yaml to shops.yaml.")
    data = yaml.safe_load(src.read_text())
    shops = data.get("shops") or []
    out = []
    for s in shops:
        if s["status"] == "verified":
            problems = []
            if not s.get("optin"):
                problems.append("no opt-in")
            if not s.get("verified_on"):
                problems.append("no verified_on date")
            if not s.get("evidence"):
                problems.append("no evidence")
            if not s.get("name"):
                problems.append("no name")
            if problems:
                sys.exit(f"refusing to publish {s['shop']}: {', '.join(problems)}")
            out.append(s)
        elif preview and s["status"] == "candidate":
            out.append(s)
    return out


def card(s: dict) -> str:
    url = html.escape(s["url"], quote=True)
    if s["status"] != "verified":
        return (f'<li class="unverified"><a href="{url}" rel="noopener nofollow">{html.escape(s["shop"])}</a> '
                f"<em>UNVERIFIED candidate (preview only)</em></li>")
    ev = "".join(f"<li>{html.escape(e)}</li>" for e in s["evidence"])
    return (f'<li><a href="{url}" rel="noopener nofollow">{html.escape(s["name"])}</a>'
            f' <span class="meta">verified {html.escape(str(s["verified_on"]))}</span>'
            f"<details><summary>Why it is listed</summary><ul>{ev}</ul></details></li>")


def page(shops: list[dict], preview: bool) -> str:
    groups: dict[str, list[dict]] = defaultdict(list)
    for s in shops:
        groups[s.get("category") or "Uncategorised"].append(s)
    sections = "".join(
        f"<h2>{html.escape(cat)}</h2><ul>{''.join(card(s) for s in sorted(items, key=lambda x: x['shop']))}</ul>"
        for cat, items in sorted(groups.items())
    ) or "<p>No shops verified yet.</p>"
    rule = "".join(f"<li>{html.escape(r)}</li>" for r in RULE)
    banner = '<p class="warn">LOCAL PREVIEW: includes unverified candidates. Do not publish this file.</p>' if preview else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Human-made Etsy shops: a community-checked list</title>
<meta name="description" content="Etsy shops whose owners say they make their work by hand, with the evidence we checked.">
<style>
body{{font:16px/1.55 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;color:#1b1b1b}}
h1{{font-size:1.6rem}} h2{{margin-top:2rem;font-size:1.15rem;border-bottom:1px solid #ddd}}
.meta{{color:#666;font-size:.85rem}} .warn{{background:#fff3cd;padding:.5rem 1rem}} .unverified{{color:#888}}
li{{margin:.4rem 0}} summary{{cursor:pointer;color:#444;font-size:.9rem}}
</style></head><body>
{banner}
<h1>Human-made Etsy shops</h1>
<p>A small list of Etsy shops whose owners say they do not use generative AI for their products, with the evidence we checked.
It is checked by people, not by software, so it can be wrong: <a href="{html.escape(REPO_ISSUES_URL, quote=True)}">report a shop</a>
and it is removed. No affiliate links. Updated {date.today().isoformat()}.</p>
<h2>How a shop gets listed</h2><ol>{rule}</ol>
<p><a href="{html.escape(REPO_ISSUES_URL, quote=True)}">Submit a shop</a></p>
{sections}
</body></html>
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview-candidates", action="store_true")
    a = ap.parse_args()
    shops = load(a.preview_candidates)
    out = HERE / "docs" / ("preview.html" if a.preview_candidates else "index.html")
    out.parent.mkdir(exist_ok=True)
    out.write_text(page(shops, a.preview_candidates))
    print(f"wrote {out} with {len(shops)} shops")


if __name__ == "__main__":
    main()
