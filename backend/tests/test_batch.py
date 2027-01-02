"""Deterministic unit and API tests for batch multi-file analysis."""

from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.batch import BatchFileInput, detect_language, run_batch_analysis
from backend.batch_api import create_batch_router


def _fake_explain(code: str, query: str, context: str, language: str):
    return f"Explained {language} ({len(code)} chars)", ["Add docstring"], {"provider": "local"}


def _fake_debug(code: str, query: str, context: str, language: str):
    if "boom" in code:
        raise RuntimeError("parser error")
    return [SimpleNamespace(severity="warning", line=1, message="Avoid eval()")], {"provider": "local"}


def _fake_tests(code: str, language: str, framework: str):
    return [f"# {framework} test for {language}"], {"provider": "local"}


def test_detect_language_from_extension_and_override():
    assert detect_language("app.py") == "python"
    assert detect_language("src/view.tsx") == "typescript"
    assert detect_language("notes.txt") is None
    assert detect_language("script", "JavaScript") == "javascript"


def test_run_batch_analysis_isolates_per_file_failures():
    report = run_batch_analysis(
        [
            BatchFileInput(filename="ok.py", code="x = eval('1')"),
            BatchFileInput(filename="empty.py", code="   "),
            BatchFileInput(filename="bad.unknown", code="hello"),
            BatchFileInput(filename="crash.js", code="boom"),
        ],
        operation="debug",
        debug_fn=_fake_debug,
    )
    assert report.total_files == 4
    assert report.succeeded == 1
    assert report.failed == 3
    assert report.total_issues == 1
    assert report.languages == {"python": 1, "javascript": 1}
    assert report.results[0].status == "ok"
    assert report.results[1].status == "error"
    assert "empty" in report.results[1].error.lower()
    assert report.results[2].status == "error"
    assert report.results[3].error == "parser error"


def test_batch_api_supports_explain_and_generate_tests():
    test_app = FastAPI()
    test_app.include_router(
        create_batch_router(
            max_files=5,
            max_file_length=500,
            max_total_length=1000,
            supported_languages=("python", "javascript", "typescript"),
            explain_fn=_fake_explain,
            debug_fn=_fake_debug,
            generate_tests_fn=_fake_tests,
        )
    )
    client = TestClient(test_app)

    explain_res = client.post(
        "/api/ai/batch",
        json={
            "operation": "explain",
            "files": [
                {"filename": "a.py", "code": "def a(): pass"},
                {"filename": "b.ts", "code": "export const b = 1;"},
            ],
        },
    )
    assert explain_res.status_code == 200
    body = explain_res.json()
    assert body["succeeded"] == 2
    assert body["failed"] == 0
    assert body["languages"] == {"python": 1, "typescript": 1}

    tests_res = client.post(
        "/api/ai/batch",
        json={
            "operation": "generate-tests",
            "files": [{"filename": "c.py", "code": "def c(): return 1"}],
        },
    )
    assert tests_res.status_code == 200
    assert tests_res.json()["total_tests"] == 1
    assert tests_res.json()["results"][0]["metadata"]["framework"] == "pytest"
