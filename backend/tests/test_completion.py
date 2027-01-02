"""Tests for context-aware code completion suggestions and provider fallback."""

from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer import ContextFileSnippet, generate_completions
from backend.analyzer.completion_api import create_completion_router
from backend.providers import ModelProvider, ProviderError, ProviderResponse


class _StubProvider(ModelProvider):
    provider_name = "stub-llm"

    def __init__(self, *, configured: bool = True, reply: str = "", fail: bool = False) -> None:
        self._configured = configured
        self._reply = reply
        self._fail = fail

    def is_configured(self) -> bool:
        return self._configured

    @property
    def model_name(self) -> str:
        return "stub-model"

    def build_request(self, prompt: str, *, system_prompt: str = "") -> dict:
        return {"prompt": prompt, "system_prompt": system_prompt}

    def parse_response(self, payload: dict) -> ProviderResponse:
        return ProviderResponse(content=self._reply, provider=self.provider_name, model=self.model_name)

    def complete(self, prompt: str, *, system_prompt: str = "") -> ProviderResponse:
        if self._fail:
            raise ProviderError("timeout", provider=self.provider_name)
        return ProviderResponse(content=self._reply, provider=self.provider_name, model=self.model_name)


def test_python_local_pytest_and_except_completions() -> None:
    pytest_report = generate_completions(
        "import pytest\n\ndef test_parse(token: str):\n",
        language="python",
        use_provider=False,
    )
    assert pytest_report.provider == "local-completion-engine"
    assert "pytest" in pytest_report.context.detected_frameworks
    assert pytest_report.suggestions[0].kind == "test"
    assert "assert" in pytest_report.suggestions[0].code

    try_report = generate_completions(
        "def load():\n    try:\n        return 1\n    try:\n",
        language="python",
        use_provider=False,
    )
    assert try_report.suggestions[0].kind == "error_handling"
    assert "except Exception as exc:" in try_report.suggestions[0].code


def test_js_react_and_cross_file_context() -> None:
    report = generate_completions(
        "useEffect(() => {\n",
        language="typescript",
        file_path="src/App.tsx",
        context_files=[ContextFileSnippet(path="src/api.ts", content="import React from 'react';\nexport async function fetchUsers() {}\n")],
        use_provider=False,
    )
    assert "react" in report.context.detected_frameworks
    assert "fetchUsers" in report.context.detected_symbols
    assert report.suggestions[0].kind == "pattern"
    assert "cancelled" in report.suggestions[0].code


def test_llm_provider_success_and_graceful_fallback() -> None:
    payload = json.dumps(
        [
            {
                "title": "Parse JSON safely",
                "kind": "block",
                "code": "    return json.loads(raw)",
                "description": "Parses JSON payload.",
                "confidence": 0.93,
            }
        ]
    )
    ok_provider = _StubProvider(reply=payload)
    ok_report = generate_completions(
        "def parse(raw: str):\n",
        language="python",
        provider=ok_provider,
    )
    assert ok_report.provider == "stub-llm"
    assert ok_report.model == "stub-model"
    assert ok_report.fallback_used is False
    assert ok_report.suggestions[0].source == "llm"
    assert ok_report.suggestions[0].confidence == 0.93

    failing_provider = _StubProvider(fail=True)
    fb_report = generate_completions(
        "def parse(raw: str):\n",
        language="python",
        provider=failing_provider,
    )
    assert fb_report.provider == "local-completion-engine"
    assert fb_report.fallback_used is True
    assert "provider_error" in fb_report.metadata
    assert len(fb_report.suggestions) >= 1


def test_api_completion_endpoint_and_validation() -> None:
    app = FastAPI()
    app.include_router(create_completion_router(max_code_length=50_000))
    client = TestClient(app)

    res = client.post(
        "/api/ai/complete",
        json={
            "prefix": "def greet(name: str):\n",
            "suffix": "",
            "language": "PYTHON",
            "max_suggestions": 2,
            "use_provider": False,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["language"] == "python"
    assert len(body["suggestions"]) >= 1
    assert body["context"]["detected_symbols"] == ["greet"]

    empty = client.post("/api/ai/complete", json={"prefix": "   ", "language": "python"})
    assert empty.status_code == 422

    bad_lang = client.post("/api/ai/complete", json={"prefix": "x = 1", "language": "ruby"})
    assert bad_lang.status_code == 422
