"""One place that recognises walls, blocks and rate limits.

Why: Reddit (and the archives) fail in odd ways: a 403 block page that is 190 KB of HTML, a
reCAPTCHA page served with HTTP 200, a 429 with an empty body, a 422 "Timeout" from the archive.
Callers must never treat these as "no results". Every response goes through `classify`.
"""
from __future__ import annotations

from dataclasses import dataclass

BLOCK_MARKERS = ("blocked by network security", "you've been blocked", "you have been blocked")
CAPTCHA_MARKERS = ("prove your humanity", "recaptcha/api.js")


@dataclass(frozen=True)
class Wall:
    kind: str           # blocked | captcha | rate_limit | slow_down | upstream | bad_content
    message: str
    retry_after_s: float | None = None

    @property
    def counts_for_breaker(self) -> bool:
        # rate limits / slow-downs are pacing problems, not source failures
        return self.kind in ("blocked", "captcha", "upstream", "bad_content")


def _retry_after(headers: dict[str, str]) -> float | None:
    lower = {k.lower(): v for k, v in headers.items()}
    for key in ("retry-after", "x-ratelimit-reset"):
        raw = lower.get(key)
        if raw:
            try:
                value = float(raw)
                if value > 0:
                    return min(value, 3600.0)
            except ValueError:
                continue
    return None


def classify(status_code: int, headers: dict[str, str], body: bytes | str, expect_json: bool = True) -> Wall | None:
    """Return a Wall if the response is not usable data, else None."""
    text = body if isinstance(body, str) else body[-4000:].decode("utf-8", "ignore")
    tail = text[-4000:].lower()
    ctype = {k.lower(): v for k, v in headers.items()}.get("content-type", "").lower()

    if any(m in tail for m in BLOCK_MARKERS):
        return Wall("blocked", f"HTTP {status_code}: network-security block page")
    if any(m in tail for m in CAPTCHA_MARKERS) and "json" not in ctype:
        return Wall("captcha", f"HTTP {status_code}: captcha / 'prove your humanity' page")
    if status_code == 429:
        return Wall("rate_limit", "HTTP 429 too many requests", _retry_after(headers) or 60.0)
    if status_code == 422 and "timeout" in tail:
        # Arctic Shift answers 422 "Timeout. Maybe slow down a bit" for rate limits and costly queries
        return Wall("slow_down", "HTTP 422 archive timeout (rate limit or too-expensive query)", _retry_after(headers) or 60.0)
    if status_code in (401, 403):
        return Wall("blocked", f"HTTP {status_code}")
    if status_code >= 500:
        return Wall("upstream", f"HTTP {status_code} upstream error")
    if status_code >= 400:
        return Wall("bad_content", f"HTTP {status_code}: {text[:160]!r}")
    if expect_json and "json" not in ctype and text.lstrip()[:1] in ("<",):
        return Wall("bad_content", "HTML returned where JSON was expected")
    return None
