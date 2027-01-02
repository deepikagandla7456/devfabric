import json

import httpx
import pytest
from fastapi.testclient import TestClient

import app as app_module


def events(response):
    return [
        (lines[0][7:], json.loads(lines[1][6:]))
        for frame in response.text.strip().split("\n\n")
        if (lines := frame.splitlines())
    ]


def mock_provider(monkeypatch, body, status=200):
    client_class = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(status, text=body))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(app_module.httpx, "AsyncClient", lambda **kwargs: client_class(transport=transport, **kwargs))


def test_stream_returns_deltas_and_complete_response(monkeypatch):
    mock_provider(monkeypatch, 'data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n'
                  'data: {"choices":[{"delta":{"content":"world"}}]}\n\n'
                  'data: [DONE]\n\n')
    response = TestClient(app_module.app).post("/api/ai/explain/stream", json={"code": "x = 1"})
    assert response.status_code == 200
    frames = events(response)
    assert frames[:2] == [("delta", {"text": "Hello "}), ("delta", {"text": "world"})]
    assert frames[-1][0] == "result"
    assert frames[-1][1]["analysis"] == "Hello world"
    assert frames[-1][1]["metadata"]["provider"] == "openai-compatible"


def test_incomplete_stream_replaces_partial_with_local_result(monkeypatch):
    mock_provider(monkeypatch, 'data: {"choices":[{"delta":{"content":"Partial"}}]}\n\n')
    response = TestClient(app_module.app).post("/api/ai/explain/stream", json={"code": "x = 1"})
    frames = events(response)
    assert frames[0] == ("delta", {"text": "Partial"})
    assert frames[-1][1]["metadata"]["provider"] == "local-analyzer"
    assert "fell back" in frames[-1][1]["analysis"]


def test_unconfigured_stream_returns_local_result(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    response = TestClient(app_module.app).post("/api/ai/explain/stream", json={"code": "x = 1"})
    assert events(response)[-1][1]["metadata"]["provider"] == "local-analyzer"


def test_provider_error_falls_back(monkeypatch):
    mock_provider(monkeypatch, "Unavailable", status=503)
    response = TestClient(app_module.app).post("/api/ai/explain/stream", json={"code": "x = 1"})
    assert events(response)[-1][1]["metadata"]["provider"] == "local-analyzer"


@pytest.mark.parametrize("body,status,category", [
    ("denied", 401, "authentication"),
    ("unavailable", 503, "http_error"),
    ("data: not-json\n\n", 200, "invalid_response"),
    ("data: [DONE]\n\n", 200, "invalid_response"),
])
def test_stream_reports_failure_category(monkeypatch, body, status, category):
    mock_provider(monkeypatch, body, status=status)
    response = TestClient(app_module.app).post("/api/ai/explain/stream", json={"code": "x = 1"})
    assert events(response)[-1][1]["metadata"]["provider_error_category"] == category
