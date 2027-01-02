"""Focused automated tests for the DevFabric FastAPI backend.

All tests run deterministically without external credentials or network access.
"""

from datetime import datetime, timedelta
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID

import pytest
import httpx
from fastapi.testclient import TestClient

from app import APP_VERSION, app
from unittest.mock import patch

client = TestClient(app)


@pytest.mark.parametrize(
    "method, path, body, status",
    [
        ("GET", "/api/health", None, 200),
        ("POST", "/api/ai/explain", {"code": " "}, 422),
        ("GET", "/missing", None, 404),
    ],
)
def test_request_id_on_api_responses(method, path, body, status):
    response = client.request(
        method, path, json=body,
        headers={"Origin": "https://example.org", "X-Request-ID": "client-value"},
    )
    assert response.status_code == status
    assert UUID(response.headers["X-Request-ID"]).version == 4
    assert "X-Request-ID" in response.headers["access-control-expose-headers"]


def test_handled_error_logs_response_id_without_source(monkeypatch, caplog):
    def fail_analysis(**kwargs):
        raise RuntimeError("test failure")

    monkeypatch.setattr("app.analyze_snippet", fail_analysis)
    with caplog.at_level(logging.INFO):
        response = client.post("/api/ai/explain?private=value", json={"code": "secret_code()"})

    assert response.status_code == 500
    assert response.json() == {"detail": "Analysis failed: test failure"}
    request_id = response.headers["X-Request-ID"]
    assert UUID(request_id).version == 4
    assert f"request_id={request_id} POST /api/ai/explain 500" in caplog.messages
    assert "secret_code" not in caplog.text


def test_uncaught_error_exposes_and_logs_request_id(monkeypatch, caplog):
    def fail_capabilities(**kwargs):
        raise RuntimeError("private error details")

    monkeypatch.setattr("app.CapabilitiesResponse", fail_capabilities)
    with TestClient(app, raise_server_exceptions=False) as browser, caplog.at_level(logging.INFO):
        response = browser.get("/api/ai/capabilities", headers={"Origin": "https://example.org"})

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert response.headers["content-type"].startswith("text/plain")
    request_id = response.headers["X-Request-ID"]
    assert UUID(request_id).version == 4
    assert response.headers["access-control-allow-origin"] in ("*", "https://example.org")
    assert "X-Request-ID" in response.headers["access-control-expose-headers"]
    assert f"request_id={request_id} GET /api/ai/capabilities 500 error=RuntimeError" in caplog.messages
    assert "private error details" not in caplog.text


def test_cors_preflight_keeps_request_id():
    response = client.options(
        "/api/ai/explain",
        headers={"Origin": "https://example.org", "Access-Control-Request-Method": "POST"},
    )
    assert response.status_code == 200
    assert UUID(response.headers["X-Request-ID"]).version == 4


def test_concurrent_requests_have_distinct_ids(monkeypatch):
    # Hold both requests inside the endpoint until their IDs have been assigned.
    barrier = Barrier(2, timeout=5)

    def analyze(**kwargs):
        barrier.wait()
        return "ok", [], {}

    monkeypatch.setattr("app.analyze_snippet", analyze)
    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(client.post, "/api/ai/explain", json={"code": "pass"}) for _ in range(2)]
        responses = [request.result() for request in requests]

    assert all(response.status_code == 200 for response in responses)
    assert len({response.headers["X-Request-ID"] for response in responses}) == 2
def test_explain_returns_complete_provider_revision():
    report = "Summary of the change.\n\n```python\ndef f():\n    return 2\n```"
    with patch("app._call_llm_provider", return_value=(report, None)):
        response = client.post("/api/ai/explain", json={"code": "def f():\n    return 1"})
    assert response.status_code == 200
    assert response.json()["revised_code"] == "def f():\n    return 2"
    assert "```" not in response.json()["analysis"]


def test_local_explanation_has_no_invented_revision():
    with patch("app._call_llm_provider", return_value=(None, None)):
        response = client.post("/api/ai/explain", json={"code": "x = 1"})
    assert response.status_code == 200
    assert response.json()["revised_code"] is None


def test_root_endpoint():
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "running"
    assert "endpoints" in data
    assert data["endpoints"]["refactor"] == "/api/ai/refactor"
    assert data["endpoints"]["docstring"] == "/api/ai/docstring"
    assert "program" not in data


def test_health_endpoint():
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["version"] == APP_VERSION
    assert isinstance(data["llm_configured"], bool)

    timestamp = data["timestamp"]
    assert isinstance(timestamp, str)
    # Normalize trailing "Z" for Python 3.10 compatibility before parsing ISO 8601.
    normalized_timestamp = f"{timestamp[:-1]}+00:00" if timestamp.endswith("Z") else timestamp
    parsed_timestamp = datetime.fromisoformat(normalized_timestamp)
    assert parsed_timestamp.tzinfo is not None
    assert parsed_timestamp.utcoffset() is not None
    assert parsed_timestamp.utcoffset() == timedelta(0)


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


@pytest.mark.parametrize(
    "endpoint",
    ["/api/ai/explain", "/api/ai/debug", "/api/ai/generate-tests"],
    ids=["explain", "debug", "generate-tests"],
)
@pytest.mark.parametrize(
    "code",
    ["", "   ", "\t", "\n", " \t\r\n "],
    ids=["empty", "spaces", "tab", "newline", "mixed-whitespace"],
)
def test_api_rejects_blank_code(endpoint, code):
    response = client.post(
        endpoint,
        json={"code": code, "language": "python"},
    )

    assert response.status_code == 422
    errors = response.json()["detail"]

    assert any(
        error["loc"] == ["body", "code"]
        and error["type"] == "value_error"
        and "Source code must not be empty." in error["msg"]
        for error in errors
    )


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
def test_explain_java_code_locally():
    code = (
        'import java.util.List;\n'
        'public class Greeter {\n'
        '    public static String greet(String name) {\n'
        '        if (name == "admin") {\n'
        '            System.out.println("hi");\n'
        '        }\n'
        '        return name;\n'
        '    }\n'
        '}\n'
    )
    response = client.post(
        "/api/ai/explain",
        json={"code": code, "query": "explain", "language": "java"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "Local Java Analyzer" in data["analysis"]
    assert "Greeter" in data["analysis"]
    assert "greet()" in data["analysis"]


def test_generate_tests_and_debug_java():
    code = (
        'public class Calculator {\n'
        '    public int add(int a, int b) { return a + b; }\n'
        '}\n'
    )
    gen_res = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "java", "framework": "junit"},
    )
    assert gen_res.status_code == 200
    gen_data = gen_res.json()
    assert gen_data["count"] == 1
    assert "@Test" in gen_data["tests"][0]
    assert "add_happyPath" in gen_data["tests"][0]

    dbg_res = client.post(
        "/api/ai/debug",
        json={
            "code": 'if (name == "admin") { System.out.println(name); }',
            "query": "debug",
            "language": "java",
        },
    )
    assert dbg_res.status_code == 200
    dbg_data = dbg_res.json()
    assert dbg_data["count"] >= 2


def test_explain_generate_tests_and_debug_cpp():
    code = (
        "#include <iostream>\n"
        "using namespace std;\n"
        "int* makeBuffer(const char* src) {\n"
        "    char dst[16];\n"
        "    strcpy(dst, src);\n"
        "    return new int[4];\n"
        "}\n"
    )
    exp_res = client.post(
        "/api/ai/explain",
        json={"code": code, "query": "explain", "language": "cpp"},
    )
    assert exp_res.status_code == 200
    assert "Local C++ Analyzer" in exp_res.json()["analysis"]
    assert "makeBuffer()" in exp_res.json()["analysis"]

    gen_res = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "cpp", "framework": "googletest"},
    )
    assert gen_res.status_code == 200
    assert "TEST(MakeBufferTest, HappyPath)" in gen_res.json()["tests"][0]

    dbg_res = client.post(
        "/api/ai/debug",
        json={"code": code, "query": "debug", "language": "cpp"},
    )
    assert dbg_res.status_code == 200
    assert dbg_res.json()["count"] >= 3


def test_explain_generate_tests_and_debug_go():
    code = (
        'package main\n'
        'import "fmt"\n'
        'type Server struct { Port int }\n'
        'func startServer(raw string) int {\n'
        '    n, _ := fmt.Println(raw)\n'
        '    if n == 0 { panic("failed") }\n'
        '    return n\n'
        '}\n'
    )
    exp_res = client.post(
        "/api/ai/explain",
        json={"code": code, "query": "explain", "language": "go"},
    )
    assert exp_res.status_code == 200
    exp_data = exp_res.json()
    assert "Local Go Analyzer" in exp_data["analysis"]
    assert "Server" in exp_data["analysis"]
    assert "startServer()" in exp_data["analysis"]

    gen_res = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "go", "framework": "testing"},
    )
    assert gen_res.status_code == 200
    assert "func TestStartServer(t *testing.T)" in gen_res.json()["tests"][0]

    dbg_res = client.post(
        "/api/ai/debug",
        json={"code": code, "query": "debug", "language": "go"},
    )
    assert dbg_res.status_code == 200
    assert dbg_res.json()["count"] >= 3


def test_explain_typescript_constructs_and_generics():
    code = '''
import type { User } from "./models";

export interface Repository<T extends { id: string }> {
  findById(id: string): Promise<T | null>;
}

export type Result<T, E = Error> = { ok: true; value: T } | { ok: false; error: E };

export enum Role {
  Admin = "ADMIN",
  User = "USER",
}

export class UserService<T extends User> {
  async findById(id: string): Promise<T | null> {
    return null;
  }
}

export const formatUser = <T extends User>(user: T): string => {
  return user.id;
};

export function createTask<T>(title: string, meta?: T): { title: string; meta?: T } {
  return { title, meta };
}
'''
    response = client.post(
        "/api/ai/explain",
        json={"code": code, "query": "explain", "language": "typescript"},
    )
    assert response.status_code == 200
    data = response.json()
    analysis = data["analysis"]
    assert "Local TypeScript AST Analyzer" in analysis
    assert "Interfaces: 1" in analysis
    assert "Type aliases: 1" in analysis
    assert "Enums: 1" in analysis
    assert "Classes: 1" in analysis
    assert "Functions: 2" in analysis
    assert "interface Repository<T extends { id: string }>" in analysis
    assert "type Result<T, E = Error>" in analysis
    assert "class UserService<T extends User>" in analysis
    assert "formatUser<T extends User>(user)" in analysis
    assert "createTask<T>(title, meta)" in analysis
    assert "Asynchronous code (`async`/`await`) detected." in analysis


def test_generate_tests_for_typescript_ignores_type_only_declarations():
    code = '''
export interface Config {
  retries: number;
}

export type Handler<T> = (input: T) => Promise<void>;

export const fetchItem = async <T>(id: string): Promise<T | null> => {
  return null;
};

export class Queue<T> {
  push(item: T): void {}
}
'''
    response = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "typescript", "framework": "jest"},
    )
    assert response.status_code == 200
    data = response.json()
    joined = "\n".join(data["tests"])
    assert "describe('fetchItem'" in joined
    assert "async () =>" in joined
    assert "describe('Queue.push'" in joined
    assert "describe('Config'" not in joined
    assert "describe('Handler'" not in joined


def test_debug_typescript_ignores_comments_and_strings_and_flags_real_issues():
    code = '''
// if (x == 1) { eval("noop"); console.log("comment"); }
const hint = "x == 1 and eval('bad') and console.log('str')";

export function check(value: any): boolean {
  try {
    if (value == null) {
      console.log("missing");
      return false;
    }
  } catch (err) {}
  return true;
}
'''
    response = client.post(
        "/api/ai/debug",
        json={"code": code, "query": "debug", "language": "typescript"},
    )
    assert response.status_code == 200
    data = response.json()
    messages = " ".join(data["issues"])
    assert "Explicit `any` type" in messages
    assert "Loose equality `==`" in messages
    assert "Found `console.log()` statement." in messages
    assert "Empty `catch` block" in messages
    assert "eval()" not in messages


def test_typescript_reports_parser_errors_for_invalid_programs():
    invalid_code = '''
export interface User {
  name: ;
}

export function broken<T extends >(x: T): T {
  return x
'''
    explain_resp = client.post(
        "/api/ai/explain",
        json={"code": invalid_code, "query": "explain", "language": "typescript"},
    )
    assert explain_resp.status_code == 200
    assert "Syntax Error Detected" in explain_resp.json()["analysis"]

    debug_resp = client.post(
        "/api/ai/debug",
        json={"code": invalid_code, "query": "debug", "language": "typescript"},
    )
    assert debug_resp.status_code == 200
    debug_data = debug_resp.json()
    assert debug_data["count"] >= 1
    assert any(item["severity"] == "error" and item["line"] is not None for item in debug_data["details"])

    tests_resp = client.post(
        "/api/ai/generate-tests",
        json={"code": invalid_code, "language": "typescript", "framework": "jest"},
    )
    assert tests_resp.status_code == 200
    assert "Cannot parse TypeScript code due to syntax error" in tests_resp.json()["tests"][0]
def test_explain_rejects_unsupported_language():
    response = client.post(
        "/api/ai/explain",
        json={"code": "def x(): pass", "language": "ruby"},
    )
    assert response.status_code == 422
    data = response.json()
    assert "Unsupported language" in str(data["detail"])
    assert "ruby" in str(data["detail"]).lower()


def test_debug_rejects_unsupported_language():
    response = client.post(
        "/api/ai/debug",
        json={"code": "def x(): pass", "query": "debug", "language": "ruby"},
    )
    assert response.status_code == 422
    data = response.json()
    assert "Unsupported language" in str(data["detail"])


def test_generate_tests_rejects_unsupported_language():
    response = client.post(
        "/api/ai/generate-tests",
        json={"code": "def x(): pass", "language": "rust", "framework": "pytest"},
    )
    assert response.status_code == 422
    data = response.json()
    assert "Unsupported language" in str(data["detail"])


def test_generate_tests_rejects_unsupported_framework_for_python():
    response = client.post(
        "/api/ai/generate-tests",
        json={"code": "def x(): pass", "language": "python", "framework": "jest"},
    )
    assert response.status_code == 422
    data = response.json()
    assert "Unsupported framework" in str(data["detail"])
    assert "pytest" in str(data["detail"])


def test_generate_tests_rejects_unsupported_framework_for_javascript():
    response = client.post(
        "/api/ai/generate-tests",
        json={"code": "function x() {}", "language": "javascript", "framework": "pytest"},
    )
    assert response.status_code == 422
    data = response.json()
    assert "Unsupported framework" in str(data["detail"])
    assert "jest" in str(data["detail"])


def test_generate_tests_accepts_valid_combinations():
    # Python + pytest
    response = client.post(
        "/api/ai/generate-tests",
        json={"code": "def x(): pass", "language": "python", "framework": "pytest"},
    )
    assert response.status_code == 200

    # JavaScript + jest
    response = client.post(
        "/api/ai/generate-tests",
        json={"code": "function x() {}", "language": "javascript", "framework": "jest"},
    )
    assert response.status_code == 200

    # TypeScript + jest
    response = client.post(
        "/api/ai/generate-tests",
        json={"code": "function x() {}", "language": "typescript", "framework": "jest"},
    )
    assert response.status_code == 200


def test_explain_accepts_all_supported_languages():
    for lang in ["python", "javascript", "typescript"]:
        response = client.post(
            "/api/ai/explain",
            json={"code": "x = 1", "language": lang},
        )
        assert response.status_code == 200, f"Failed for language: {lang}"


def test_debug_accepts_all_supported_languages():
    for lang in ["python", "javascript", "typescript"]:
        response = client.post(
            "/api/ai/debug",
            json={"code": "x = 1", "query": "debug", "language": lang},
        )
        assert response.status_code == 200, f"Failed for language: {lang}"
def test_explain_provider_http_error_fallback_omits_sensitive_url(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-test-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://private.example.com/v1?token=leak")

    def fake_post(*args, **kwargs):
        request = httpx.Request("POST", "https://private.example.com/v1/chat/completions?token=leak")
        response = httpx.Response(401, request=request)
        raise httpx.HTTPStatusError("Client error", request=request, response=response)

    monkeypatch.setattr(httpx, "post", fake_post)

    response = client.post(
        "/api/ai/explain",
        json={"code": "def f():\n    return 1\n", "query": "explain", "language": "python"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["metadata"]["provider"] == "local-analyzer"
    assert data["metadata"]["fallback"] is True
    assert data["metadata"]["provider_error"] == "Provider rejected the credentials. (HTTP 401)"
    assert "private.example.com" not in data["metadata"]["provider_error"]
    assert "leak" not in data["metadata"]["provider_error"]


def test_generate_tests_provider_timeout_fallback(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-test-key")

    def fake_post(*args, **kwargs):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(httpx, "post", fake_post)

    response = client.post(
        "/api/ai/generate-tests",
        json={"code": "def add(a, b):\n    return a + b\n", "language": "python", "framework": "pytest"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["metadata"]["provider"] == "local-analyzer"
    assert data["metadata"]["fallback"] is True
    assert data["metadata"]["provider_error"] == "Provider request timed out."


def test_explain_without_provider_has_no_fallback_metadata(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    response = client.post(
        "/api/ai/explain",
        json={"code": "def f():\n    return 1\n", "query": "explain", "language": "python"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["metadata"]["provider"] == "local-analyzer"
    assert "fallback" not in data["metadata"]
    assert "provider_error" not in data["metadata"]


def test_explain_provider_empty_content_sets_fallback_metadata(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-test-key")

    def fake_post(*args, **kwargs):
        request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
        return httpx.Response(
            200,
            request=request,
            json={"choices": [{"message": {"content": "   "}}]},
        )

    monkeypatch.setattr(httpx, "post", fake_post)

    response = client.post(
        "/api/ai/explain",
        json={"code": "def f():\n    return 1\n", "query": "explain", "language": "python"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["metadata"]["provider"] == "local-analyzer"
    assert data["metadata"]["fallback"] is True
    assert data["metadata"]["provider_error"] == "Provider returned an invalid response."


def test_explain_provider_http_error_ignores_custom_reason_phrase(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-test-key")

    def fake_post(*args, **kwargs):
        request = httpx.Request("POST", "https://private.example.com/v1/chat/completions")
        response = httpx.Response(
            502,
            request=request,
            extensions={"reason_phrase": b"Leaky upstream detail https://internal.local"},
        )
        raise httpx.HTTPStatusError("Server error", request=request, response=response)

    monkeypatch.setattr(httpx, "post", fake_post)

    response = client.post(
        "/api/ai/explain",
        json={"code": "def f():\n    return 1\n", "query": "explain", "language": "python"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["metadata"]["provider"] == "local-analyzer"
    assert data["metadata"]["fallback"] is True
    assert data["metadata"]["provider_error"] == "Provider returned an unsuccessful response. (HTTP 502)"
    assert "Leaky" not in data["metadata"]["provider_error"]
    assert "internal.local" not in data["metadata"]["provider_error"]
def test_debug_can_disable_selected_python_rules():
    code = (
        "def bad(items=[]):\n"
        "    print(items)\n"
        "    if items == None:\n"
        "        return 1\n"
        "    return 0\n"
    )
    response = client.post(
        "/api/ai/debug",
        json={
            "code": code,
            "query": "debug",
            "language": "python",
            "disabled_rules": [" Print-Call ", "print-call", "none-comparison"],
        },
    )
    assert response.status_code == 200
    data = response.json()
    rules = {item["rule"] for item in data["details"]}
    assert "mutable-default" in rules
    assert "print-call" not in rules
    assert "none-comparison" not in rules
    assert data["metadata"]["disabled_rules"] == ["print-call", "none-comparison"]


def test_debug_can_disable_selected_javascript_rules():
    code = "if (x == 1) { console.log('hi'); eval('1+1'); }"
    response = client.post(
        "/api/ai/debug",
        json={
            "code": code,
            "query": "debug",
            "language": "javascript",
            "disabled_rules": ["console-log", "loose-equality"],
        },
    )
    assert response.status_code == 200
    data = response.json()
    rules = [item["rule"] for item in data["details"]]
    assert rules == ["eval-exec"]


def test_explain_can_disable_selected_suggestion_rules():
    code = "def greet(name):\n    print(name)\n"
    response = client.post(
        "/api/ai/explain",
        json={
            "code": code,
            "query": "explain",
            "language": "python",
            "disabled_rules": [
                "missing-type-hints",
                "missing-docstrings",
                "missing-error-handling",
                "print-call",
            ],
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["suggestions"] == [
        "Structure looks clean! Consider adding unit tests covering edge cases."
    ]
    assert data["metadata"]["disabled_rules"] == [
        "missing-type-hints",
        "missing-docstrings",
        "missing-error-handling",
        "print-call",
    ]


def test_rejects_unknown_local_analysis_rule():
    response = client.post(
        "/api/ai/debug",
        json={
            "code": "x = 1",
            "query": "debug",
            "language": "python",
            "disabled_rules": ["non-existent-rule"],
        },
    )
    assert response.status_code == 422
    detail_text = str(response.json()["detail"])
    assert "non-existent-rule" in detail_text
    assert "Supported rules:" in detail_text


def test_rejects_empty_local_analysis_rule():
    response = client.post(
        "/api/ai/explain",
        json={
            "code": "x = 1",
            "query": "explain",
            "language": "python",
            "disabled_rules": ["   "],
        },
    )
    assert response.status_code == 422


def test_generate_tests_for_javascript_exported_arrow_functions():
    code = """
export const syncAdd = (a, b) => a + b;
export const asyncFetch = async (id) => await getItem(id);
export let doubleValue = x => x * 2;
exports.cjsSync = (x) => x + 1;
module.exports.cjsAsync = async id => await load(id);
export function declaredFn(name) { return name; }
"""
    response = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "javascript", "framework": "jest"},
    )
    assert response.status_code == 200
    data = response.json()
    joined = "\n".join(data["tests"])
    assert data["count"] == 6
    for target in ("syncAdd", "asyncFetch", "doubleValue", "cjsSync", "cjsAsync", "declaredFn"):
        assert f"describe('{target}'" in joined


def test_generate_tests_for_typescript_exported_arrow_functions():
    code = """
export const formatPrice = (amount: number, currency = 'USD'): string => `${currency} ${amount}`;
export const fetchUser = async <T>(id: string): Promise<T> => {
    return await client.get<T>(id);
};
export const typedFn: (x: number) => number = (x) => x * 3;
"""
    response = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "typescript", "framework": "vitest"},
    )
    assert response.status_code == 200
    data = response.json()
    joined = "\n".join(data["tests"])
    assert data["count"] == 3
    for target in ("formatPrice", "fetchUser", "typedFn"):
        assert f"describe('{target}'" in joined


def test_generate_tests_ignores_unrelated_js_identifiers():
    code = """
// export const commentedOut = () => 1;
const fakeInString = "export const fakeFn = () => 2;";
const total = (1 + 2) * 3;
const doubled = items.map(x => x * 2);
export const CONFIG = { timeout: 1000 };
export const { a, b } = CONFIG;
export { total };
export const validTarget = (x) => x + 1;
"""
    response = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "javascript", "framework": "jest"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 1
    assert "describe('validTarget'" in data["tests"][0]
    for non_target in ("commentedOut", "fakeInString", "fakeFn", "total", "doubled", "CONFIG", "items", "x"):
        assert f"describe('{non_target}'" not in data["tests"][0]


def test_capabilities_endpoint_matches_validation_and_routes():
    response = client.get("/api/ai/capabilities")
    assert response.status_code == 200
    data = response.json()

    assert data["languages"] == ["python", "javascript", "typescript", "java", "cpp", "go"]
    assert set(data["test_frameworks"].keys()) == set(data["languages"])
    assert data["max_code_length"] > 0

    operation_ids = {op["id"] for op in data["operations"]}
    assert operation_ids == {"explain", "generate-tests", "debug", "analyze-project"}

    root_endpoints = client.get("/").json()["endpoints"]
    assert root_endpoints["capabilities"] == "/api/ai/capabilities"
    for op in data["operations"]:
        assert op["method"] == "POST"
        assert op["endpoint"] in root_endpoints.values()


def test_validation_accepts_all_reported_capabilities():
    caps = client.get("/api/ai/capabilities").json()
    sample_code = "def ok():\n    return 1\n"

    for lang in caps["languages"]:
        explain_res = client.post(
            "/api/ai/explain",
            json={"code": sample_code, "language": lang},
        )
        assert explain_res.status_code == 200

        for framework in caps["test_frameworks"][lang]:
            test_res = client.post(
                "/api/ai/generate-tests",
                json={"code": sample_code, "language": lang, "framework": framework},
            )
            assert test_res.status_code == 200
            assert test_res.json()["framework"] == framework


def test_validation_rejects_unsupported_language_and_framework():
    bad_lang = client.post(
        "/api/ai/explain",
        json={"code": "print(1)", "language": "ruby"},
    )
    assert bad_lang.status_code == 422

    bad_framework = client.post(
        "/api/ai/generate-tests",
        json={"code": "def f(): return 1", "language": "python", "framework": "jest"},
    )
    assert bad_framework.status_code == 422


def test_generate_tests_defaults_framework_by_language():
    res = client.post(
        "/api/ai/generate-tests",
        json={"code": "function add(a, b) { return a + b; }", "language": "javascript"},
    )
    assert res.status_code == 200
    assert res.json()["framework"] == "jest"


def test_generate_tests_handles_multiline_ts_unicode_class_boundary_and_newlines():
    import time

    code = """
class EmptyClass {}
export const afterClass = () => 1;
export const multilineReturn = (x: number):
number => x;
const multilineVarType:
(x: number) => number = x => x;
export function 加(a, b) { return a + b; }
export const π = (x) => x;
"""
    response = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "typescript", "framework": "vitest"},
    )
    assert response.status_code == 200
    joined = "\n".join(response.json()["tests"])
    for target in ("afterClass", "multilineReturn", "multilineVarType", "加", "π"):
        assert f"describe('{target}'" in joined

    newline_heavy = "/*" + "\n" * 8000 + "*/\nconsole.log(1);"
    start = time.monotonic()
    perf_res = client.post(
        "/api/ai/generate-tests",
        json={"code": newline_heavy, "language": "javascript", "framework": "jest"},
    )
    elapsed = time.monotonic() - start
    assert perf_res.status_code == 200
    assert elapsed < 1.0


def test_generate_tests_handles_grouped_arrows_regex_quotes_and_unfinished_annotations():
    import time

    code = """
export const grouped = ((x) => x);
export const
splitDecl = () => 1;
const quote = /'/;
function afterRegex() { return 1; }
"""
    response = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "javascript", "framework": "jest"},
    )
    assert response.status_code == 200
    joined = "\n".join(response.json()["tests"])
    for target in ("grouped", "splitDecl", "afterRegex"):
        assert f"describe('{target}'" in joined

    for bad_input in ("const a:\n" * 1000, "const a = (): T\n" * 1000):
        start = time.monotonic()
        res = client.post(
            "/api/ai/generate-tests",
            json={"code": bad_input, "language": "typescript", "framework": "vitest"},
        )
        assert res.status_code == 200
        assert (time.monotonic() - start) < 1.0


def test_generate_tests_handles_nested_parens_constraints_nested_decls_and_division():
    import time

    code = """
export const result = ((x) => x)(1);
export const comma = ((x) => x, 123);
export const withConstraint = <T extends (a: number) => void>(x: T) => x;
export const withNestedDefault = (x = (() => { const y = 1; return y; })()) => x;
const of = 10; const ratio = of / 2; const objRatio = {} / 2; export const real = () => 1;
"""
    response = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "typescript", "framework": "vitest"},
    )
    assert response.status_code == 200
    joined = "\n".join(response.json()["tests"])
    for target in ("withConstraint", "withNestedDefault", "real"):
        assert f"describe('{target}'" in joined
    for non_target in ("result", "comma", "ratio", "objRatio"):
        assert f"describe('{non_target}'" not in joined

    nested_parens = "const f = " + "(" * 8000 + "x" + ")" * 8000 + ";"
    start = time.monotonic()
    perf_res = client.post(
        "/api/ai/generate-tests",
        json={"code": nested_parens, "language": "javascript", "framework": "jest"},
    )
    assert perf_res.status_code == 200
    assert (time.monotonic() - start) < 1.0


def test_generate_tests_unittest_emits_testcase_and_isolated_async():
    code = (
        "def sync_fn(x):\n"
        "    return x\n\n"
        "async def async_fn(y):\n"
        "    return y\n\n"
        "class WidgetBox:\n"
        "    pass\n\n"
        "def widget_box():\n"
        "    return None\n"
    )
    res = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "python", "framework": "unittest"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["count"] == 4
    sync_stub, async_stub, class_stub, fn_stub = data["tests"]

    assert "class TestSyncFn(unittest.TestCase):" in sync_stub
    assert "self.assertTrue(True)" in sync_stub
    assert "class TestAsyncFn(unittest.IsolatedAsyncioTestCase):" in async_stub
    assert "async def test_async_fn_happy_path(self):" in async_stub
    assert "class TestWidgetBox(unittest.TestCase):" in class_stub
    assert "class TestWidgetBox_2(unittest.TestCase):" in fn_stub


def test_generate_tests_mocha_uses_node_assert():
    res = client.post(
        "/api/ai/generate-tests",
        json={
            "code": (
                "export function sum(a, b) { return a + b; }\n"
                "export function diff(a, b) { return a - b; }\n"
            ),
            "language": "javascript",
            "framework": "mocha",
        },
    )
    assert res.status_code == 200
    tests = res.json()["tests"]
    assert len(tests) == 2
    assert tests[0].count("import assert from 'node:assert/strict';") == 1
    assert "import assert" not in tests[1]
    assert "assert.ok(true);" in tests[0]
    assert "assert.ok(true);" in tests[1]
    assert "expect(" not in "\n".join(tests)
