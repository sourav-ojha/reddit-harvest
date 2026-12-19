"""SQLite connection + numbered-migration runner."""
from __future__ import annotations

import re
import sqlite3
import time
from importlib import resources
from pathlib import Path


def connect(path: Path | str, readonly: bool = False) -> sqlite3.Connection:
    if str(path) == ":memory:":
        conn = sqlite3.connect(":memory:", check_same_thread=False)
    elif readonly:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
    else:
        conn = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA foreign_keys = ON")
    if not readonly and str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def _migration_files() -> list[tuple[int, str, str]]:
    out = []
    pkg = resources.files("harvest.store") / "migrations"
    for entry in pkg.iterdir():
        m = re.match(r"^(\d+)_.*\.sql$", entry.name)
        if m:
            out.append((int(m.group(1)), entry.name, entry.read_text(encoding="utf-8")))
    return sorted(out)


def migrate(conn: sqlite3.Connection) -> list[int]:
    """Apply pending migrations in order. Returns versions applied."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at INTEGER)")
    done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    applied = []
    for version, name, sql in _migration_files():
        if version in done:
            continue
        conn.executescript(sql)  # executescript commits implicitly
        conn.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)", (version, int(time.time())))
        conn.commit()
        applied.append(version)
    return applied
