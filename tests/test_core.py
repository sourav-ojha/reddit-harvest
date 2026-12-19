import pytest

from harvest.core import detect
from harvest.core.breaker import Breakers
from harvest.core.limiter import Pacer
from tests.conftest import BLOCK_PAGE


def test_detect_block_page_even_with_200():
    w = detect.classify(403, {"content-type": "text/html"}, BLOCK_PAGE)
    assert w and w.kind == "blocked" and w.counts_for_breaker


def test_detect_captcha_page_served_as_200():
    html = "<html><title>Reddit - Prove your humanity</title><script src='https://www.google.com/recaptcha/api.js'></script></html>"
    w = detect.classify(200, {"content-type": "text/html"}, html)
    assert w and w.kind == "captcha"


def test_detect_429_and_arctic_timeout_are_pacing_not_breaker():
    w = detect.classify(429, {"retry-after": "30"}, "")
    assert w.kind == "rate_limit" and w.retry_after_s == 30 and not w.counts_for_breaker
    w = detect.classify(422, {"x-ratelimit-reset": "55"}, '{"data":null,"error":"Timeout. Maybe slow down a bit"}')
    assert w.kind == "slow_down" and w.retry_after_s == 55 and not w.counts_for_breaker


def test_detect_ok_json_and_html_where_json_expected():
    assert detect.classify(200, {"content-type": "application/json"}, '{"data": []}') is None
    w = detect.classify(200, {"content-type": "text/html"}, "<html>hello</html>")
    assert w and w.kind == "bad_content"


def test_pacer_enforces_interval_and_penalty():
    t = [0.0]
    slept = []

    def sleep(s):
        slept.append(s)
        t[0] += s

    p = Pacer(2.0, clock=lambda: t[0], sleep=sleep)
    assert p.acquire() and slept == []
    assert p.acquire() and slept == [2.0]
    p.penalize(30)
    assert not p.acquire(max_wait_s=5)  # would wait too long -> refused, no sleeping
    assert p.acquire(max_wait_s=60)


def test_breaker_opens_half_opens_and_closes(repo):
    t = [1000.0]
    b = Breakers(repo, threshold=3, cooldown_s=100, clock=lambda: t[0])
    key = "arctic:posts_search"
    assert b.allow(key)[0]
    b.failure(key, "wall", hard=True)
    assert b.allow(key)[0]            # 1 hard failure: still closed
    b.failure(key, "wall", hard=True)
    ok, why = b.allow(key)
    assert not ok and "open" in why   # 2 hard failures: open
    t[0] += 101
    ok, why = b.allow(key)
    assert ok and "half-open" in why
    b.failure(key, "still walled", hard=True)   # probe fails -> reopen with doubled cooldown
    assert repo.get_health(key)["cooldown_s"] == 200
    t[0] += 201
    assert b.allow(key)[0]
    b.success(key)
    assert repo.get_health(key)["state"] == "closed"
