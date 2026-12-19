"""Hits the real archives. Opt-in: HARVEST_LIVE=1 uv run pytest -m live"""
import os

import pytest

from harvest.config import Settings
from harvest.service import HarvestService
from harvest.store.repo import Repo

pytestmark = [pytest.mark.live, pytest.mark.skipif(os.environ.get("HARVEST_LIVE") != "1", reason="set HARVEST_LIVE=1")]


def test_arctic_roundtrip_posts_and_comments():
    svc = HarvestService(Settings(), repo=Repo(":memory:"))
    r = svc.search_posts(subreddit="SideProject", after="2026-11-01", before="2026-11-03", max_requests=1, limit=5)
    assert r["count"] > 0 and r["provenance"]["sources_used"] == ["arctic"]
    top = svc.search_posts(subreddit="SideProject", after="2026-11-01", before="2026-11-03", sort="comments", limit=1, local_only=True)
    c = svc.fetch_comments(top["items"][0]["id"])
    assert "error" not in c and c["comments_stored"] >= 0
