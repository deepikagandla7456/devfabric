"""Tests for optional API key authentication in public and protected modes."""

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)

SAMPLE_PAYLOADS = {
    "/api/ai/explain": {
        "code": "def add(a, b):\n    return a + b\n",
        "query": "explain",
        "language": "python",
    },
    "/api/ai/generate-tests": {
        "code": "def add(a, b):\n    return a + b\n",
        "language": "python",
        "framework": "pytest",
    },
    "/api/ai/debug": {
        "code": "def add(a, b):\n    return a + b\n",
        "query": "debug",
        "language": "python",
    },
}


def test_public_mode_when_no_keys_configured(monkeypatch):
    monkeypatch.delenv("DEVFABRIC_API_KEYS", raising=False)
    monkeypatch.delenv("DEVFABRIC_API_KEY", raising=False)

    root_res = client.get("/")
    assert root_res.status_code == 200
    assert root_res.json()["auth_required"] is False

    health_res = client.get("/api/health")
    assert health_res.status_code == 200
    assert health_res.json()["auth_required"] is False

    for endpoint, payload in SAMPLE_PAYLOADS.items():
        res = client.post(endpoint, json=payload)
        assert res.status_code == 200, f"Expected 200 for {endpoint} in public mode"


def test_public_mode_when_keys_are_whitespace_only(monkeypatch):
    monkeypatch.setenv("DEVFABRIC_API_KEYS", "  ,  ")
    monkeypatch.setenv("DEVFABRIC_API_KEY", "   ")

    health_res = client.get("/api/health")
    assert health_res.status_code == 200
    assert health_res.json()["auth_required"] is False

    res = client.post("/api/ai/explain", json=SAMPLE_PAYLOADS["/api/ai/explain"])
    assert res.status_code == 200


def test_protected_mode_keeps_overview_and_health_public(monkeypatch):
    monkeypatch.setenv("DEVFABRIC_API_KEYS", "secret-token-1")
    monkeypatch.delenv("DEVFABRIC_API_KEY", raising=False)

    root_res = client.get("/")
    assert root_res.status_code == 200
    assert root_res.json()["auth_required"] is True

    health_res = client.get("/api/health")
    assert health_res.status_code == 200
    assert health_res.json()["auth_required"] is True


@pytest.mark.parametrize("endpoint", list(SAMPLE_PAYLOADS.keys()))
def test_protected_mode_rejects_missing_credentials(monkeypatch, endpoint):
    monkeypatch.setenv("DEVFABRIC_API_KEYS", "secret-token-1")
    monkeypatch.delenv("DEVFABRIC_API_KEY", raising=False)

    res = client.post(endpoint, json=SAMPLE_PAYLOADS[endpoint])
    assert res.status_code == 401
    assert res.headers.get("www-authenticate") == "Bearer"
    assert "Authentication required" in res.json()["detail"]


@pytest.mark.parametrize(
    "headers",
    [
        {"Authorization": "Basic dXNlcjpwYXNz"},
        {"Authorization": "Bearer   "},
        {"Authorization": "Bearer wrong-token"},
        {"X-API-Key": "wrong-token"},
        {"X-API-Key": "   "},
    ],
)
def test_protected_mode_rejects_invalid_or_malformed_credentials(monkeypatch, headers):
    monkeypatch.setenv("DEVFABRIC_API_KEYS", "secret-token-1")
    monkeypatch.delenv("DEVFABRIC_API_KEY", raising=False)

    res = client.post(
        "/api/ai/explain",
        json=SAMPLE_PAYLOADS["/api/ai/explain"],
        headers=headers,
    )
    assert res.status_code == 401
    assert res.headers.get("www-authenticate") == "Bearer"


@pytest.mark.parametrize("endpoint", list(SAMPLE_PAYLOADS.keys()))
def test_protected_mode_accepts_bearer_and_api_key_headers(monkeypatch, endpoint):
    monkeypatch.setenv("DEVFABRIC_API_KEYS", "primary-key, rotated-key")
    monkeypatch.delenv("DEVFABRIC_API_KEY", raising=False)

    bearer_res = client.post(
        endpoint,
        json=SAMPLE_PAYLOADS[endpoint],
        headers={"Authorization": "Bearer primary-key"},
    )
    assert bearer_res.status_code == 200

    api_key_res = client.post(
        endpoint,
        json=SAMPLE_PAYLOADS[endpoint],
        headers={"X-API-Key": "rotated-key"},
    )
    assert api_key_res.status_code == 200


def test_protected_mode_supports_single_api_key_env_var(monkeypatch):
    monkeypatch.delenv("DEVFABRIC_API_KEYS", raising=False)
    monkeypatch.setenv("DEVFABRIC_API_KEY", "single-secret")

    res = client.post(
        "/api/ai/debug",
        json=SAMPLE_PAYLOADS["/api/ai/debug"],
        headers={"X-API-Key": "single-secret"},
    )
    assert res.status_code == 200


def test_protected_mode_covers_every_analysis_route(monkeypatch):
    monkeypatch.setenv("DEVFABRIC_API_KEYS", "secret-token")
    public = {"/api/health", "/api/ai/capabilities"}
    checked = 0
    for path, methods in app.openapi()["paths"].items():
        if not path.startswith("/api/") or path in public:
            continue
        for method in methods:
            response = client.request(method, path.replace("{job_id}", "unknown"), json={})
            assert response.status_code == 401, f"{method.upper()} {path} is not protected"
            checked += 1
    assert checked >= 14
