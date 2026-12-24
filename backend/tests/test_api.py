"""Focused automated tests for the DevFabric FastAPI backend.

All tests run deterministically without external credentials or network access.
"""

import json

import pytest
from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def test_root_endpoint():
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "running"
    assert "endpoints" in data
    assert data["endpoints"]["refactor"] == "/api/ai/refactor"
    assert "program" not in data


def test_health_endpoint():
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "timestamp" in data


def test_explain_python_code_locally():
    code = '''
def add(a, b):
    """Add two numbers."""
    return a + b
'''
    response = client.post(
        "/api/ai/explain",
        json={"code": code, "query": "explain", "context": "unit test", "language": "python"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "add" in data["analysis"]
    assert data["metadata"]["provider"] == "local-analyzer"
    assert isinstance(data["suggestions"], list)
    assert len(data["suggestions"]) > 0


def test_explain_rejects_empty_code():
    response = client.post(
        "/api/ai/explain",
        json={"code": "   ", "query": "explain"},
    )
    assert response.status_code == 422


def test_generate_tests_for_python_function():
    code = "def multiply(x, y):\n    return x * y\n"
    response = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "python", "framework": "pytest"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 1
    assert "test_multiply_happy_path" in data["tests"][0]
    assert "test_multiply_edge_case" in data["tests"][0]


def test_debug_detects_syntax_error():
    code = "def broken(:\n    return 1\n"
    response = client.post(
        "/api/ai/debug",
        json={"code": code, "query": "debug", "language": "python"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["count"] >= 1
    assert any(item["severity"] == "error" for item in data["details"])


def test_debug_detects_common_python_pitfalls():
    code = (
        "def bad(items=[]):\n"
        "    try:\n"
        "        return eval(items[0])\n"
        "    except:\n"
        "        pass\n"
    )
    response = client.post(
        "/api/ai/debug",
        json={"code": code, "query": "debug", "language": "python"},
    )
    assert response.status_code == 200
    data = response.json()
    messages = " ".join(data["issues"])
    assert "Mutable default" in messages
    assert "eval()" in messages
    assert "Bare `except:`" in messages


def test_debug_javascript_loose_equality():
    code = "if (x == 1) { console.log('hi'); }"
    response = client.post(
        "/api/ai/debug",
        json={"code": code, "query": "debug", "language": "javascript"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["count"] >= 2


def test_refactor_python_locally(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    code = "def add(a, b):\n    return a + b"

    response = client.post(
        "/api/ai/refactor",
        json={"code": code, "language": "python"},
    )

    assert response.status_code == 200
    data = response.json()
    assert any("type hints" in item for item in data["suggestions"])
    assert data["refactored_code"] is None
    assert data["metadata"]["provider"] == "local-analyzer"
    assert data["metadata"]["language"] == "python"
    assert data["metadata"]["code_length"] == len(code)


@pytest.mark.parametrize("language", ["javascript", "typescript"])
def test_refactor_javascript_and_typescript(monkeypatch, language):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    response = client.post(
        "/api/ai/refactor",
        json={"code": "var result = 42;", "language": language},
    )

    assert response.status_code == 200
    data = response.json()
    assert any("const" in item for item in data["suggestions"])
    assert data["refactored_code"] is None
    assert data["metadata"]["language"] == language


@pytest.mark.parametrize("code", ["", "   ", "x" * 50001])
def test_refactor_rejects_invalid_code(code):
    response = client.post(
        "/api/ai/refactor",
        json={"code": code},
    )
    assert response.status_code == 422


def test_refactor_with_llm_provider(monkeypatch):
    rewritten = "def add(a: int, b: int) -> int:\n    return a + b"
    result = json.dumps({
        "suggestions": ["Add type annotations."],
        "refactored_code": rewritten,
    })

    def mock_provider(prompt):
        assert "def add(a, b)" in prompt
        assert "Improve readability" in prompt
        return result, None

    monkeypatch.setattr("app._call_llm_provider", mock_provider)

    response = client.post(
        "/api/ai/refactor",
        json={
            "code": "def add(a, b):\n    return a + b",
            "context": "Improve readability",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["suggestions"] == ["Add type annotations."]
    assert data["refactored_code"] == rewritten
    assert data["metadata"]["provider"] == "openai-compatible"


@pytest.mark.parametrize(
    "result,error",
    [
        (None, "Provider unavailable"),
        ("invalid JSON", None),
        ("[]", None),
        ('{"suggestions": "invalid"}', None),
        ('{"suggestions": [], "refactored_code": ""}', None),
    ],
)
def test_refactor_provider_fallback(monkeypatch, result, error):
    monkeypatch.setattr(
        "app._call_llm_provider",
        lambda prompt: (result, error),
    )

    response = client.post(
        "/api/ai/refactor",
        json={"code": "def add(a, b):\n    return a + b"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["suggestions"]
    assert data["refactored_code"] is None
    assert data["metadata"]["provider"] == "local-analyzer"
    assert data["metadata"]["fallback"] is True
