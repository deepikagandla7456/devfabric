"""Tests for analysis result comparison engine and REST endpoint."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer.comparison import compare_findings
from backend.analyzer.comparison_api import create_comparison_router
from backend.analyzer.registry import Finding


def test_compare_findings_improved_and_regressed() -> None:
    f1 = Finding("r.eval", "error", "Avoid eval().", 1)
    f2 = Finding("r.print", "warning", "Avoid print().", 2)
    f3 = Finding("r.none", "info", "Use is None.", 3)

    improved = compare_findings([f1, f2], [f2])
    assert improved.status == "improved"
    assert improved.net_delta == -1
    assert improved.unchanged_count == 1
    assert improved.resolved == (f1,)
    assert improved.severity_deltas["error"] == -1

    regressed = compare_findings([f2], [f2, f1, f3])
    assert regressed.status == "regressed"
    assert regressed.net_delta == 2
    assert len(regressed.added) == 2


def test_api_compare_findings_and_validation() -> None:
    app = FastAPI()
    app.include_router(create_comparison_router(max_code_length=50_000))
    client = TestClient(app)

    res = client.post(
        "/api/ai/compare",
        json={
            "baseline_findings": [{"rule_id": "r.eval", "severity": "error", "message": "Unsafe eval"}],
            "target_findings": [],
        },
    )
    assert res.status_code == 200
    assert res.json()["status"] == "improved"
    assert len(res.json()["resolved"]) == 1

    bad = client.post("/api/ai/compare", json={"language": "python"})
    assert bad.status_code == 422
