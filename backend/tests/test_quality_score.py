"""Tests for deterministic code quality scoring and REST endpoint."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer.quality_score import score_code_quality
from backend.analyzer.quality_score_api import create_quality_score_router
from backend.analyzer.registry import Finding


def test_clean_documented_code_scores_a() -> None:
    code = (
        "def add(a: int, b: int) -> int:\n"
        '    """Add two integers."""\n'
        "    return a + b\n"
    )
    report = score_code_quality(code, "python", findings_override=[])
    assert report.overall_score >= 90
    assert report.grade == "A"
    assert len(report.dimensions) == 5


def test_risky_code_scores_lower_with_recommendations() -> None:
    code = (
        "def run(data):\n"
        "    # FIXME: sanitize\n"
        "    # HACK: temporary\n"
        "    return eval(data)\n"
    )
    findings = [
        Finding("python.dangerous-eval-exec", "error", "Unsafe eval().", 4, "Avoid eval()."),
        Finding("python.missing-type-hints", "info", "Missing type hints.", 1, "Add types."),
    ]
    report = score_code_quality(code, "python", findings_override=findings)
    assert report.overall_score < 85
    assert report.grade != "A"
    assert len(report.recommendations) >= 2


def test_api_quality_score_validation() -> None:
    app = FastAPI()
    app.include_router(create_quality_score_router(max_code_length=50_000))
    client = TestClient(app)

    assert client.post("/api/ai/quality-score", json={"code": "   "}).status_code == 422
    assert client.post("/api/ai/quality-score", json={"code": "x = 1", "language": "ruby"}).status_code == 422
