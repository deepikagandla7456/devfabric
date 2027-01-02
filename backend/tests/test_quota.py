"""Tests for API quota tracking, threshold notifications, and GET /api/quota."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import app
from backend.rate_limit import QuotaConfig, QuotaManager, reset_rate_limiter

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clean_limits():
    reset_rate_limiter()
    yield
    reset_rate_limiter()


def test_quota_manager_tracks_usage_warns_and_resets_window():
    now = [100.0]
    manager = QuotaManager(time_fn=lambda: now[0])
    config = QuotaConfig(enabled=True, max_requests=5, window_seconds=60, warning_threshold=0.8)

    for expected_used in (1, 2, 3):
        status = manager.consume("ip:1.2.3.4", config)
        assert status.allowed is True
        assert status.used == expected_used
        assert status.remaining == 5 - expected_used
        assert status.warning is False
        assert status.notification is None

    # 4/5 = 80% triggers warning notification
    s4 = manager.consume("ip:1.2.3.4", config)
    assert s4.allowed is True
    assert s4.warning is True
    assert s4.exceeded is False
    assert s4.notification is not None
    assert "80%" in s4.notification

    # 5/5 consumes final slot
    s5 = manager.consume("ip:1.2.3.4", config)
    assert s5.allowed is True
    assert s5.remaining == 0
    assert s5.exceeded is True

    # 6th request is rejected with retry_after
    s6 = manager.consume("ip:1.2.3.4", config)
    assert s6.allowed is False
    assert s6.retry_after == 60
    assert s6.notification is not None
    assert "quota exceeded" in s6.notification.lower()

    # Different client key has its own independent quota
    other = manager.inspect("ip:9.9.9.9", config)
    assert other.used == 0
    assert other.remaining == 5

    # After window expires, quota resets cleanly
    now[0] = 161.0
    after_reset = manager.consume("ip:1.2.3.4", config)
    assert after_reset.allowed is True
    assert after_reset.used == 1
    assert after_reset.remaining == 4


def test_quota_headers_warning_and_429_via_api(monkeypatch):
    monkeypatch.setenv("DEVFABRIC_RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("DEVFABRIC_RATE_LIMIT_REQUESTS", "10")
    monkeypatch.setenv("DEVFABRIC_QUOTA_ENABLED", "true")
    monkeypatch.setenv("DEVFABRIC_QUOTA_REQUESTS", "2")
    monkeypatch.setenv("DEVFABRIC_QUOTA_WINDOW_SECONDS", "120")
    monkeypatch.setenv("DEVFABRIC_QUOTA_WARNING_THRESHOLD", "0.5")

    payload = {"code": "def add(a, b):\n    return a + b\n", "query": "explain", "language": "python"}

    # First call hits 1/2 = 50% warning threshold
    r1 = client.post("/api/ai/explain", json=payload)
    assert r1.status_code == 200
    assert r1.headers["X-Quota-Limit"] == "2"
    assert r1.headers["X-Quota-Used"] == "1"
    assert r1.headers["X-Quota-Remaining"] == "1"
    assert "50%" in r1.headers["X-Quota-Warning"]

    # GET /api/quota is read-only and does not consume a quota slot
    q_resp = client.get("/api/quota")
    assert q_resp.status_code == 200
    q_data = q_resp.json()
    assert q_data["quota"]["used"] == 1
    assert q_data["quota"]["remaining"] == 1
    assert q_data["quota"]["warning"] is True
    assert "50%" in q_data["quota"]["notification"]

    # Second call uses final slot
    r2 = client.post("/api/ai/explain", json=payload)
    assert r2.status_code == 200
    assert r2.headers["X-Quota-Remaining"] == "0"

    # Third call is rejected with 429 and Retry-After
    r3 = client.post("/api/ai/explain", json=payload)
    assert r3.status_code == 429
    assert int(r3.headers["Retry-After"]) >= 1
    assert r3.headers["X-Quota-Remaining"] == "0"
    assert "quota exceeded" in r3.json()["detail"].lower()


def test_quota_can_be_disabled(monkeypatch):
    monkeypatch.setenv("DEVFABRIC_RATE_LIMIT_ENABLED", "false")
    monkeypatch.setenv("DEVFABRIC_QUOTA_ENABLED", "false")
    monkeypatch.setenv("DEVFABRIC_QUOTA_REQUESTS", "1")

    payload = {"code": "def f():\n    return 1\n", "query": "explain", "language": "python"}
    for _ in range(3):
        resp = client.post("/api/ai/explain", json=payload)
        assert resp.status_code == 200
        assert "X-Quota-Limit" not in resp.headers


def test_quota_config_handles_invalid_env_values(monkeypatch):
    monkeypatch.setenv("DEVFABRIC_QUOTA_REQUESTS", "not-an-int")
    monkeypatch.setenv("DEVFABRIC_QUOTA_WINDOW_SECONDS", "-5")
    monkeypatch.setenv("DEVFABRIC_QUOTA_WARNING_THRESHOLD", "1.5")

    cfg = QuotaConfig.from_env()
    assert cfg.max_requests == 1000
    assert cfg.window_seconds == 86_400
    assert cfg.warning_threshold == 0.8
