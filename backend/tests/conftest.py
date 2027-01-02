"""Shared test isolation: reset rate-limiter and model-list cache state per test."""

import pytest

import backend.providers as providers_module
from backend.rate_limit import reset_rate_limiter


@pytest.fixture(autouse=True)
def _isolate_shared_state(monkeypatch):
    # The suite makes far more than 60 requests/minute against one TestClient;
    # without isolation the shared limiter 429s unrelated tests. Rate-limit
    # tests opt back in by setting DEVFABRIC_RATE_LIMIT_ENABLED themselves.
    monkeypatch.setenv("DEVFABRIC_RATE_LIMIT_ENABLED", "false")
    reset_rate_limiter()
    providers_module._models_cache.clear()
    yield
    reset_rate_limiter()
    providers_module._models_cache.clear()
