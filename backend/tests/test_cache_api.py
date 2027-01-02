"""Tests for TTL-aware analysis caching HTTP API."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer.cache import AnalysisCache
from backend.analyzer.cache_api import create_cache_router


def test_cache_stats_invalidate_and_clear() -> None:
    now = [100.0]
    cache = AnalysisCache(max_entries=16, ttl_seconds=60.0, clock=lambda: now[0])
    app = FastAPI()
    app.include_router(create_cache_router(max_code_length=50_000, cache=cache))
    client = TestClient(app)

    cache.set("k1", [{"rule_id": "r1"}], content_hash="abc", ttl_seconds=10.0)
    assert cache.get("k1", content_hash="abc") is not None

    stats = client.get("/api/cache/stats")
    assert stats.status_code == 200
    assert stats.json()["hits"] == 1
    assert stats.json()["entries"] == 1

    # Advance past TTL -> entry expires automatically.
    now[0] += 15.0
    assert cache.get("k1", content_hash="abc") is None
    assert client.get("/api/cache/stats").json()["expirations"] == 1

    cache.set("k2", [])
    inv = client.delete("/api/cache/entries/k2")
    assert inv.status_code == 200
    assert inv.json()["count"] == 1

    cleared = client.post("/api/cache/clear")
    assert cleared.status_code == 200
    assert cleared.json()["entries"] == 0
