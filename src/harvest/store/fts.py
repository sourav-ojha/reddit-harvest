"""All SQLite-FTS5-specific code lives here, so a later move to Postgres (tsvector) or DuckDB only
touches this module and the FTS statements in migrations."""
from __future__ import annotations

import re

_TOKEN = re.compile(r"[\w][\w'\-]*", re.UNICODE)


def to_match_query(text: str) -> str:
    """User text -> safe FTS5 MATCH expression (all words must match, each quoted).

    Double-quoted segments in the input are kept as phrases. Operators / punctuation are dropped so
    user or Claude-supplied text can never produce an FTS syntax error.
    """
    parts: list[str] = []
    for phrase in re.findall(r'"([^"]+)"', text):
        words = _TOKEN.findall(phrase)
        if words:
            parts.append('"' + " ".join(w.replace('"', "") for w in words) + '"')
    remainder = re.sub(r'"[^"]*"', " ", text)
    for word in _TOKEN.findall(remainder):
        if word.upper() in ("AND", "OR", "NOT", "NEAR"):
            continue
        parts.append('"' + word.replace('"', "") + '"')
    return " ".join(parts)


POSTS_MATCH_SQL = "p.rowid IN (SELECT rowid FROM posts_fts WHERE posts_fts MATCH ?)"
COMMENTS_MATCH_SQL = "c.rowid IN (SELECT rowid FROM comments_fts WHERE comments_fts MATCH ?)"
