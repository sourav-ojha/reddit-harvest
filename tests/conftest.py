import json
from pathlib import Path

import httpx
import pytest

from harvest.config import Settings
from harvest.service import HarvestService
from harvest.store.repo import Repo

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text())


@pytest.fixture
def repo():
    return Repo(":memory:")


class FakeWeb:
    """Programmable httpx transport; records every request."""

    def __init__(self):
        self.calls = []
        self.handlers = []  # (predicate, response_factory)

    def on(self, predicate, response):
        self.handlers.append((predicate, response))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        for pred, resp in self.handlers:
            if pred(request):
                return resp(request) if callable(resp) else resp
        return httpx.Response(404, json={"error": "no handler"})

    def count(self, substr=""):
        return sum(1 for c in self.calls if substr in str(c.url))


def json_resp(data, status=200, headers=None):
    return httpx.Response(status, json=data, headers=headers)


BLOCK_PAGE = "<html><body>" + ("x" * 5000) + "You've been blocked by network security.</body></html>"


@pytest.fixture
def web():
    return FakeWeb()


@pytest.fixture
def svc(repo, web):
    settings = Settings(arctic_min_interval_s=0.0, pullpush_min_interval_s=0.0)
    client = httpx.Client(transport=httpx.MockTransport(web), headers={"User-Agent": "test"})
    now = [1797600000.0]  # 2026-12-18 ~14:00 UTC, fixed clock
    service = HarvestService(settings, repo=repo, client=client, clock=lambda: now[0])
    service.now = now
    return service
