"""Tests for AI model selection: live model listing and per-request override."""

import time

import httpx
import pytest
from fastapi.testclient import TestClient

import app as app_module
import backend.providers as providers_module
from backend.providers import OpenAICompatibleProvider, ProviderConfig

client = TestClient(app_module.app)

SAMPLE_CODE = "def add(a, b):\n    return a + b\n"


@pytest.fixture(autouse=True)
def _clean_models(monkeypatch):
    monkeypatch.setenv("DEVFABRIC_RATE_LIMIT_ENABLED", "false")
    providers_module._models_cache.clear()
    yield
    providers_module._models_cache.clear()


def _mock_models_get(monkeypatch, ids):
    def fake_get(url, *, headers=None, timeout=None):
        assert url == "https://provider.example/v1/models"
        assert headers["Authorization"] == "Bearer test-key"
        request = httpx.Request("GET", url)
        return httpx.Response(
            200, request=request, json={"data": [{"id": model_id} for model_id in ids]}
        )

    monkeypatch.setattr(httpx, "get", fake_get)


def _configure(monkeypatch, model="gpt-4o-mini"):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://provider.example/v1")
    monkeypatch.setenv("OPENAI_MODEL", model)


def test_models_endpoint_unconfigured_returns_default_only(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4o-mini")

    response = client.get("/api/ai/models")

    assert response.status_code == 200
    assert response.json() == {
        "models": ["gpt-4o-mini"],
        "default_model": "gpt-4o-mini",
        "llm_configured": False,
    }


def test_models_endpoint_lists_live_models_default_first(monkeypatch):
    _configure(monkeypatch)
    _mock_models_get(monkeypatch, ["gpt-4o", "gpt-4o-mini", "custom-model", "custom-model"])

    response = client.get("/api/ai/models")

    assert response.status_code == 200
    data = response.json()
    assert data["models"] == ["gpt-4o-mini", "gpt-4o", "custom-model"]
    assert data["default_model"] == "gpt-4o-mini"
    assert data["llm_configured"] is True


def test_models_endpoint_falls_back_when_provider_down(monkeypatch):
    _configure(monkeypatch, model="env-model")

    def fake_get(url, *, headers=None, timeout=None):
        raise httpx.ConnectError("down", request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", fake_get)

    response = client.get("/api/ai/models")

    assert response.status_code == 200
    assert response.json()["models"] == ["env-model"]
    assert response.json()["llm_configured"] is True


def test_explain_uses_selected_model(monkeypatch):
    _configure(monkeypatch)
    _mock_models_get(monkeypatch, ["gpt-4o-mini", "custom-model"])
    captured = {}

    def fake_post(url, *, headers=None, json=None, timeout=None):
        captured["json"] = json
        request = httpx.Request("POST", url)
        return httpx.Response(
            200,
            request=request,
            json={"choices": [{"message": {"content": "Adds numbers."}}]},
        )

    monkeypatch.setattr(httpx, "post", fake_post)

    response = client.post(
        "/api/ai/explain",
        json={"code": SAMPLE_CODE, "language": "python", "model": "custom-model"},
    )

    assert response.status_code == 200
    assert captured["json"]["model"] == "custom-model"
    data = response.json()
    assert data["analysis"] == "Adds numbers."
    assert data["metadata"]["model"] == "custom-model"


def test_generate_tests_uses_selected_model(monkeypatch):
    _configure(monkeypatch)
    _mock_models_get(monkeypatch, ["gpt-4o-mini", "custom-model"])
    captured = {}

    def fake_post(url, *, headers=None, json=None, timeout=None):
        captured["json"] = json
        request = httpx.Request("POST", url)
        return httpx.Response(
            200,
            request=request,
            json={"choices": [{"message": {"content": "def test_add(): pass"}}]},
        )

    monkeypatch.setattr(httpx, "post", fake_post)

    response = client.post(
        "/api/ai/generate-tests",
        json={"code": SAMPLE_CODE, "language": "python", "model": "custom-model"},
    )

    assert response.status_code == 200
    assert captured["json"]["model"] == "custom-model"
    assert response.json()["metadata"]["model"] == "custom-model"


def test_unknown_model_rejected_against_live_list(monkeypatch):
    _configure(monkeypatch)
    _mock_models_get(monkeypatch, ["gpt-4o-mini"])

    response = client.post(
        "/api/ai/explain",
        json={"code": SAMPLE_CODE, "language": "python", "model": "no-such-model"},
    )

    assert response.status_code == 422
    assert "no-such-model" in response.json()["detail"]


def test_omitted_model_uses_env_default(monkeypatch):
    _configure(monkeypatch, model="env-default-model")

    def fake_post(url, *, headers=None, json=None, timeout=None):
        request = httpx.Request("POST", url)
        return httpx.Response(
            200,
            request=request,
            json={"choices": [{"message": {"content": "Summary."}}]},
        )

    monkeypatch.setattr(httpx, "post", fake_post)

    response = client.post("/api/ai/explain", json={"code": SAMPLE_CODE, "language": "python"})

    assert response.status_code == 200
    assert response.json()["metadata"]["model"] == "env-default-model"


def test_blank_and_overlong_models(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    blank = client.post(
        "/api/ai/explain",
        json={"code": SAMPLE_CODE, "language": "python", "model": "   "},
    )
    assert blank.status_code == 200

    overlong = client.post(
        "/api/ai/explain",
        json={"code": SAMPLE_CODE, "language": "python", "model": "x" * 201},
    )
    assert overlong.status_code == 422


def test_job_submission_carries_model(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    response = client.post(
        "/api/jobs/analyze",
        json={"operation": "explain", "code": SAMPLE_CODE, "language": "python", "model": "gpt-4o-mini"},
    )
    assert response.status_code == 202
    job_id = response.json()["job_id"]

    deadline = time.time() + 10
    data = {}
    while time.time() < deadline:
        data = client.get(f"/api/jobs/{job_id}").json()
        if data.get("status") in ("completed", "failed"):
            break
        time.sleep(0.1)

    assert data["status"] == "completed"
    assert data["result"]["metadata"]["provider"] == "local-analyzer"


def test_provider_build_request_model_override():
    provider = OpenAICompatibleProvider(
        ProviderConfig(api_key="sk-test", base_url="https://provider.example/v1", model="env-model")
    )
    payload = provider.build_request("Explain", model="picked-model")
    assert payload["model"] == "picked-model"
    assert provider.build_request("Explain")["model"] == "env-model"


def test_provider_list_models_fallback(monkeypatch):
    provider = OpenAICompatibleProvider(
        ProviderConfig(api_key="sk-test", base_url="https://provider.example/v1", model="env-model")
    )

    def fake_get(url, *, headers=None, timeout=None):
        raise httpx.ConnectError("down", request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", fake_get)
    assert provider.list_models() == ["env-model"]
    models, live = providers_module.list_provider_models(provider.config)
    assert (models, live) == (["env-model"], False)
