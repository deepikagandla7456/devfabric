"""Contract and integration tests for the backend model provider boundary."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app import app
from backend.providers import (
    _PROVIDER_REGISTRY,
    DEFAULT_SYSTEM_PROMPT,
    ModelProvider,
    OpenAICompatibleProvider,
    ProviderConfig,
    ProviderError,
    ProviderResponse,
    get_model_provider,
    register_provider,
)

client = TestClient(app)


class _DummyResponse:
    """Minimal mock for httpx.Response."""

    def __init__(self, payload: Any, status_code: int = 200, json_error: Exception | None = None) -> None:
        self._payload = payload
        self.status_code = status_code
        self._json_error = json_error

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
            response = httpx.Response(self.status_code, request=request)
            raise httpx.HTTPStatusError(f"HTTP {self.status_code}", request=request, response=response)

    def json(self) -> Any:
        if self._json_error is not None:
            raise self._json_error
        return self._payload


def test_missing_configuration_returns_none_without_calling_http(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    def fail_if_called(*args, **kwargs):
        raise AssertionError("HTTP client should not be called when unconfigured")

    monkeypatch.setattr(httpx, "post", fail_if_called)

    provider = OpenAICompatibleProvider()
    assert provider.is_configured() is False
    assert provider.try_complete("hello") == (None, None)

    with pytest.raises(ProviderError, match="not configured"):
        provider.complete("hello")


def test_openai_compatible_request_construction():
    config = ProviderConfig(
        api_key="test-key",
        base_url="https://api.example.com/v1/",
        model="custom-model",
        timeout_seconds=12.5,
        max_tokens=500,
        temperature=0.1,
    )
    provider = OpenAICompatibleProvider(config=config)

    assert provider.build_endpoint() == "https://api.example.com/v1/chat/completions"
    assert provider.build_headers() == {
        "Authorization": "Bearer test-key",
        "Content-Type": "application/json",
    }
    payload = provider.build_request("Explain x", system_prompt="System")
    assert payload == {
        "model": "custom-model",
        "messages": [
            {"role": "system", "content": "System"},
            {"role": "user", "content": "Explain x"},
        ],
        "max_tokens": 500,
        "temperature": 0.1,
    }


def test_openai_compatible_successful_response(monkeypatch):
    captured: dict[str, Any] = {}

    def fake_post(url: str, *, headers: dict[str, str], json: dict[str, Any], timeout: float):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        captured["timeout"] = timeout
        return _DummyResponse({"choices": [{"message": {"content": "  Clear explanation.  "}}]})

    monkeypatch.setattr(httpx, "post", fake_post)

    provider = OpenAICompatibleProvider(
        ProviderConfig(api_key="sk-test", base_url="https://llm.local/v1", model="test-model")
    )
    result = provider.complete("Explain this")

    assert result == ProviderResponse(
        content="Clear explanation.",
        provider="openai-compatible",
        model="test-model",
    )
    assert captured["url"] == "https://llm.local/v1/chat/completions"
    assert captured["timeout"] == 20.0
    assert captured["json"]["messages"][0]["content"] == DEFAULT_SYSTEM_PROMPT


@pytest.mark.parametrize(
    "bad_payload",
    [
        ["not-a-dict"],
        {},
        {"choices": []},
        {"choices": ["not-a-dict"]},
        {"choices": [{}]},
        {"choices": [{"message": "not-a-dict"}]},
        {"choices": [{"message": {}}]},
        {"choices": [{"message": {"content": 123}}]},
        {"choices": [{"message": {"content": "   "}}]},
    ],
)
def test_openai_compatible_malformed_output_raises_provider_error(monkeypatch, bad_payload):
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: _DummyResponse(bad_payload))
    provider = OpenAICompatibleProvider(ProviderConfig(api_key="sk-test"))

    with pytest.raises(ProviderError, match="Malformed provider response"):
        provider.complete("Explain")

    response, error = provider.try_complete("Explain")
    assert response is None
    assert error is not None and "Malformed provider response" in error


def test_openai_compatible_invalid_json_raises_provider_error(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: _DummyResponse(None, json_error=ValueError("Expecting value")),
    )
    provider = OpenAICompatibleProvider(ProviderConfig(api_key="sk-test"))

    with pytest.raises(ProviderError, match="invalid JSON"):
        provider.complete("Explain")


def test_openai_compatible_http_error_raises_provider_error(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: _DummyResponse({}, status_code=429))
    provider = OpenAICompatibleProvider(ProviderConfig(api_key="sk-test"))

    with pytest.raises(ProviderError, match="HTTP 429"):
        provider.complete("Explain")


def test_openai_compatible_timeout_raises_provider_error(monkeypatch):
    def fake_post(*args, **kwargs):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(httpx, "post", fake_post)
    provider = OpenAICompatibleProvider(ProviderConfig(api_key="sk-test", timeout_seconds=5.0))

    with pytest.raises(ProviderError, match="timed out after 5.0s"):
        provider.complete("Explain")


def test_api_explain_uses_provider_and_falls_back_on_error(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_MODEL", "mock-gpt")

    health_resp = client.get("/api/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["llm_configured"] is True

    monkeypatch.setattr(
        httpx,
        "post",
        lambda *args, **kwargs: _DummyResponse({"choices": [{"message": {"content": "AI summary"}}]}),
    )
    ok_resp = client.post(
        "/api/ai/explain",
        json={"code": "def add(a, b):\n    return a + b\n", "query": "explain", "language": "python"},
    )
    assert ok_resp.status_code == 200
    ok_data = ok_resp.json()
    assert ok_data["analysis"] == "AI summary"
    assert ok_data["metadata"]["provider"] == "openai-compatible"
    assert ok_data["metadata"]["model"] == "mock-gpt"

    def raise_timeout(*args, **kwargs):
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(httpx, "post", raise_timeout)
    fallback_resp = client.post(
        "/api/ai/explain",
        json={"code": "def add(a, b):\n    return a + b\n", "query": "explain", "language": "python"},
    )
    assert fallback_resp.status_code == 200
    fb_data = fallback_resp.json()
    assert fb_data["metadata"]["provider"] == "local-analyzer"
    assert "timed out" in fb_data["metadata"]["provider_error"]
    assert "fell back to the local static analyzer" in fb_data["analysis"]


def test_custom_provider_registration_and_unknown_provider(monkeypatch):
    class CustomProvider(ModelProvider):
        provider_name = "custom-mock"

        def is_configured(self) -> bool:
            return True

        @property
        def model_name(self) -> str:
            return "custom-v1"

        def build_request(self, prompt: str, system_prompt: str = DEFAULT_SYSTEM_PROMPT) -> dict[str, Any]:
            return {"prompt": prompt, "system": system_prompt}

        def parse_response(self, payload: Any) -> str:
            return str(payload["text"])

        def complete(self, prompt: str, system_prompt: str = DEFAULT_SYSTEM_PROMPT) -> ProviderResponse:
            return ProviderResponse(content="Custom response", provider=self.provider_name, model=self.model_name)

    try:
        register_provider("custom-mock", CustomProvider)
        monkeypatch.setenv("DEVFABRIC_PROVIDER", "custom-mock")

        provider = get_model_provider()
        assert provider.provider_name == "custom-mock"

        resp = client.post(
            "/api/ai/generate-tests",
            json={"code": "def fn():\n    return 1\n", "language": "python", "framework": "pytest"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["tests"] == ["Custom response"]
        assert data["metadata"]["provider"] == "custom-mock"
        assert data["metadata"]["model"] == "custom-v1"

        monkeypatch.setenv("DEVFABRIC_PROVIDER", "nonexistent")
        with pytest.raises(ProviderError, match="Unsupported model provider"):
            get_model_provider()
    finally:
        _PROVIDER_REGISTRY.pop("custom-mock", None)


def test_unconfigured_provider_uses_local_analyzer_without_network(monkeypatch):
    """No provider key should mean local analysis, regardless of host settings."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("DEVFABRIC_PROVIDER", raising=False)

    def fail_network(*args, **kwargs):
        pytest.fail("Local analysis must not call the remote provider")

    monkeypatch.setattr(httpx, "post", fail_network)

    response = client.post(
        "/api/ai/explain",
        json={
            "code": "def add(a, b):\n    return a + b\n",
            "query": "explain",
            "language": "python",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["metadata"]["provider"] == "local-analyzer"
    assert "add" in data["analysis"]
    assert "provider_error" not in data["metadata"]
