"""Raw Reddit-format objects (as served by Arctic Shift / PullPush) -> store rows.

Both archives return Reddit's own object shape, so one set of functions serves all sources.
The archive's score / num_comments are snapshots taken at ingest time: for fresh posts they are
often 0/1 and do not reflect final values. Raw JSON is kept so this can be re-derived later.
"""
from __future__ import annotations

import json
import re
from typing import Any

REMOVED_TEXTS = {"[removed]", "[deleted]"}

REDDIT = "https://www.reddit.com"
_PERMALINK = re.compile(r"^/r/[A-Za-z0-9_]{1,40}/comments/[a-z0-9]{1,12}(?:/[^\s?#@\\]*)?$")


def safe_permalink(value: Any) -> str | None:
    """Archive data is third-party input: accept only a real Reddit post path (/r/<sub>/comments/<id>/...), else None.
    Prevents links like '@evil.example/x' that would turn https://www.reddit.com + value into another host."""
    return value if isinstance(value, str) and _PERMALINK.match(value) else None


def reddit_url(permalink: Any) -> str | None:
    p = safe_permalink(permalink)
    return f"{REDDIT}{p}" if p else None


def _int(v: Any, default: int | None = None) -> int | None:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def strip_prefix(value: str | None) -> str | None:
    if value and len(value) > 3 and value[2] == "_" and value[0] == "t" and value[1].isdigit():
        return value[3:]
    return value


def normalize_post(raw: dict[str, Any]) -> dict[str, Any]:
    selftext = raw.get("selftext") or ""
    removed = int(
        selftext.strip() in REMOVED_TEXTS
        or bool(raw.get("removed_by_category"))
        or (raw.get("author") == "[deleted]" and selftext.strip() in REMOVED_TEXTS | {""})
    )
    sub = raw.get("subreddit") or ""
    return {
        "id": strip_prefix(raw.get("id")),
        "subreddit": sub,
        "subreddit_lc": sub.lower(),
        "author": raw.get("author"),
        "title": raw.get("title") or "",
        "selftext": selftext,
        "url": raw.get("url"),
        "permalink": safe_permalink(raw.get("permalink")),
        "domain": raw.get("domain"),
        "score": _int(raw.get("score"), 0),
        "num_comments": _int(raw.get("num_comments"), 0),
        "upvote_ratio": raw.get("upvote_ratio"),
        "created_utc": _int(raw.get("created_utc"), 0),
        "link_flair_text": raw.get("link_flair_text"),
        "over_18": int(bool(raw.get("over_18"))),
        "is_self": int(bool(raw.get("is_self"))),
        "is_removed": removed,
        "raw_json": json.dumps(raw, separators=(",", ":"), default=str),
    }


def normalize_comment(raw: dict[str, Any], post_id: str | None = None, depth: int | None = None) -> dict[str, Any]:
    body = raw.get("body") or ""
    return {
        "id": strip_prefix(raw.get("id")),
        "post_id": post_id or strip_prefix(raw.get("link_id")),
        "parent_id": raw.get("parent_id"),  # keep kind prefix: t3_ = post, t1_ = comment
        "author": raw.get("author"),
        "body": body,
        "score": _int(raw.get("score"), 0),
        "created_utc": _int(raw.get("created_utc"), 0),
        "depth": depth if depth is not None else _int(raw.get("depth")),
        "is_removed": int(body.strip() in REMOVED_TEXTS),
        "raw_json": json.dumps({k: v for k, v in raw.items() if k != "replies"}, separators=(",", ":"), default=str),
    }


def normalize_subreddit(raw: dict[str, Any]) -> dict[str, Any]:
    name = raw.get("display_name") or raw.get("name") or ""
    return {
        "name_lc": name.lower(),
        "id": raw.get("id"),
        "name": name,
        "title": raw.get("title"),
        "public_description": raw.get("public_description"),
        "subscribers": _int(raw.get("subscribers")),
        "created_utc": _int(raw.get("created_utc")),
        "over18": int(bool(raw.get("over18") or raw.get("over_18"))),
        "raw_json": json.dumps(raw, separators=(",", ":"), default=str),
    }


def flatten_comment_tree(nodes: list[dict[str, Any]], post_id: str) -> tuple[list[dict[str, Any]], int]:
    """Arctic Shift /comments/tree -> flat normalized comments (+ count of collapsed 'more' stubs).

    Nodes look like {"kind": "t1", "data": {..., "replies": {"kind": "Listing", "data": {"children": [...]}} | ""}}.
    """
    out: list[dict[str, Any]] = []
    more = 0

    def walk(node: dict[str, Any], depth: int) -> None:
        nonlocal more
        kind = node.get("kind")
        data = node.get("data") or {}
        if kind == "more":
            more += len(data.get("children") or []) or 1
            return
        if kind != "t1":
            return
        out.append(normalize_comment(data, post_id=post_id, depth=depth))
        replies = data.get("replies")
        if isinstance(replies, dict):
            for child in (replies.get("data") or {}).get("children") or []:
                walk(child, depth + 1)

    for n in nodes:
        walk(n, 0)
    return out, more
