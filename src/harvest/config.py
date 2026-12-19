"""Settings. Everything overridable by env vars; defaults are conservative."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    db_path: Path = field(
        default_factory=lambda: Path(os.environ.get("HARVEST_DB", PROJECT_ROOT / "data" / "harvest.db"))
    )
    user_agent: str = "reddit-harvest/0.1 (personal research tool)"
    arctic_base: str = "https://arctic-shift.photon-reddit.com/api"
    pullpush_base: str = "https://api.pullpush.io/reddit/search"
    http_timeout_s: float = 45.0

    # request pacing (seconds between requests, per source)
    arctic_min_interval_s: float = field(default_factory=lambda: _env_float("HARVEST_ARCTIC_INTERVAL", 2.0))
    pullpush_min_interval_s: float = field(default_factory=lambda: _env_float("HARVEST_PULLPUSH_INTERVAL", 4.0))

    # archive lag: data newer than this may be incomplete in the archives
    archive_lag_s: int = 3 * 86400
    # how long a fetched window of recent data stays "fresh"
    default_max_age_s: int = 6 * 3600

    # per-call work budget (protects Claude's context and Reddit-side archives)
    default_max_requests: int = 3
    hard_max_requests: int = 10
    page_size: int = 100

    # breaker
    breaker_threshold: int = 3
    breaker_cooldown_s: int = 300
    breaker_max_cooldown_s: int = 3600

    # preferred source order per request kind
    routes: dict[str, list[str]] = field(
        default_factory=lambda: {
            "posts_search": ["arctic", "pullpush"],
            "posts_ids": ["arctic", "pullpush"],
            "comments_tree": ["arctic"],
            "comments_flat": ["arctic", "pullpush"],
            "subreddits_search": ["arctic"],
        }
    )

    def ensure_dirs(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
