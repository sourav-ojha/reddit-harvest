from __future__ import annotations

import re
import time
from datetime import datetime, timezone

_REL = re.compile(r"^(\d+)\s*([smhdwy])$", re.I)
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 7 * 86400, "y": 365 * 86400}


def parse_when(value, default: int | None = None, now: int | None = None) -> int | None:
    """None | epoch (int/float/str) | 'YYYY-MM-DD' | ISO datetime | relative like '7d', '48h' -> epoch seconds (UTC)."""
    if value is None or value == "":
        return default
    now = now or int(time.time())
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).strip()
    if re.fullmatch(r"\d{9,11}(\.\d+)?", s):
        return int(float(s))
    m = _REL.match(s)
    if m:
        return now - int(m.group(1)) * _UNITS[m.group(2).lower()]
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError as e:
        raise ValueError(f"cannot parse time {value!r}; use epoch, YYYY-MM-DD, ISO datetime or like '7d'") from e
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def iso(ts: int | float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
