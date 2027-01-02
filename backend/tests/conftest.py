"""Shared fixtures for the backend tests."""

import pytest

from backend.rate_limit import reset_rate_limiter


@pytest.fixture(autouse=True)
def _fresh_rate_limiter():
    """Start each test with an empty limiter, since all tests share one client address."""
    reset_rate_limiter()
    yield
    reset_rate_limiter()
