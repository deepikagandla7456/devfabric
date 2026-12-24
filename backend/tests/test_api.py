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
    assert data["endpoints"]["docstring"] == "/api/ai/docstring"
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


@pytest.fixture
def local_docstrings(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def test_google_docstring(local_docstrings):
    response = client.post("/api/ai/docstring", json={
        "code": "def add(a: int, b: int) -> int:\n    return a + b",
    })

    assert response.status_code == 200
    data = response.json()
    assert data["style"] == "google"
    assert data["count"] == 1
    assert data["metadata"]["provider"] == "local-analyzer"
    doc = data["docstrings"][0]
    assert doc["name"] == "add"
    assert "Args:" in doc["docstring"]
    assert "a (int)" in doc["docstring"]
    assert "Returns:" in doc["docstring"]


def test_numpy_docstring(local_docstrings):
    response = client.post("/api/ai/docstring", json={
        "code": "def square(x: float) -> float:\n    return x * x",
        "style": "numpy",
    })

    assert response.status_code == 200
    doc = response.json()["docstrings"][0]["docstring"]
    assert "Parameters\n----------" in doc
    assert "x : float" in doc
    assert "Returns\n-------" in doc


def test_python_class_docstring(local_docstrings):
    code = (
        "class User:\n"
        "    def __init__(self, name: str):\n"
        "        self.name = name"
    )
    response = client.post("/api/ai/docstring", json={"code": code})
    doc = response.json()["docstrings"][0]

    assert doc["name"] == "User"
    assert "name (str)" in doc["docstring"]
    assert "self" not in doc["docstring"]


def test_async_function_and_multiple_declarations(local_docstrings):
    code = "async def fetch(url: str):\n    pass\ndef close():\n    pass"
    response = client.post("/api/ai/docstring", json={"code": code})
    data = response.json()

    assert data["count"] == 2
    assert [doc["name"] for doc in data["docstrings"]] == ["fetch", "close"]


@pytest.mark.parametrize("language,code,expected", [
    ("javascript", "function add(a, b) { return a+b; }", "@param {*} a"),
    ("javascript", "const add = (a, b) => a+b;", "@param {*} a"),
    ("typescript", "function add(a: number): number { return a; }", "@param {number} a"),
])
def test_jsdoc_generation(local_docstrings, language, code, expected):
    response = client.post("/api/ai/docstring", json={
        "code": code,
        "language": language,
    })

    assert response.status_code == 200
    data = response.json()
    assert data["style"] == "jsdoc"
    assert expected in data["docstrings"][0]["docstring"]


@pytest.mark.parametrize("payload", [
    {"code": "   "},
    {"code": "x" * 50001},
    {"code": "def broken(:"},
    {"code": "x = 42"},
    {"code": "def f(): pass", "style": "jsdoc"},
    {"code": "function f() {}", "language": "javascript", "style": "numpy"},
    {"code": "fn main() {}", "language": "rust"},
], ids=["blank", "oversize", "syntax", "no-declaration", "python-style", "js-style", "language"])
def test_docstring_invalid_input(local_docstrings, payload):
    response = client.post("/api/ai/docstring", json=payload)
    assert response.status_code == 422


def test_docstring_llm_provider(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    generated = [{
        "name": "add",
        "docstring": '"""Return the sum of two numbers."""',
    }]
    monkeypatch.setattr(
        "app._call_llm_provider",
        lambda prompt: (json.dumps(generated), None),
    )

    response = client.post("/api/ai/docstring", json={
        "code": "def add(a, b):\n    return a + b",
    })

    assert response.status_code == 200
    data = response.json()
    assert data["metadata"]["provider"] == "openai-compatible"
    assert data["docstrings"] == generated


@pytest.mark.parametrize("result,error", [
    (None, "Provider unavailable"),
    ("invalid JSON", None),
    ("[]", None),
    ('[{"name":"wrong","docstring":"incorrect"}]', None),
])
def test_docstring_provider_fallback(monkeypatch, result, error):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setattr(
        "app._call_llm_provider",
        lambda prompt: (result, error),
    )

    response = client.post("/api/ai/docstring", json={
        "code": "def add(a, b):\n    return a + b",
    })

    assert response.status_code == 200
    data = response.json()
    assert data["docstrings"]
    assert data["metadata"]["provider"] == "local-analyzer"
    assert data["metadata"]["fallback"] is True
    assert data["docstrings"][0]["name"] == "add"
