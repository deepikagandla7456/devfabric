"""Tests for the analysis result explainability engine and API."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer.explainability import (
    CodeEvidence,
    analyze_with_explanations,
    explain_finding,
    extract_code_evidence,
    list_rule_explanations,
)
from backend.analyzer.explainability_api import create_explainability_router
from backend.analyzer.registry import Finding


def _make_client(max_code_length: int = 100_000) -> TestClient:
    app = FastAPI()
    app.include_router(create_explainability_router(max_code_length=max_code_length))
    return TestClient(app)


def test_extract_code_evidence_middle_line():
    code = "a = 1\nb = 2\ntry:\n    risky()\nexcept:\n    pass\nc = 3"
    ev = extract_code_evidence(code, 5, context_lines=1, matched_pattern="except:")
    assert isinstance(ev, CodeEvidence)
    assert ev.line == 5
    assert ev.start_line == 4
    assert ev.end_line == 6
    assert ev.highlighted_line == "except:"
    assert "> 5 | except:" in ev.snippet
    assert "  4 |     risky()" in ev.snippet
    assert "  6 |     pass" in ev.snippet


def test_extract_code_evidence_handles_bounds_and_missing_line():
    code = "x = 1\ny = 2"
    ev_first = extract_code_evidence(code, 1, context_lines=3)
    assert ev_first.start_line == 1
    assert ev_first.end_line == 2
    assert "> 1 | x = 1" in ev_first.snippet

    ev_none = extract_code_evidence(code, None)
    assert ev_none.snippet == ""
    assert ev_none.start_line is None

    ev_oob = extract_code_evidence(code, 99)
    assert ev_oob.snippet == ""
    assert ev_oob.highlighted_line == ""

    ev_empty = extract_code_evidence("", 1)
    assert ev_empty.snippet == ""


def test_explain_known_python_rule():
    code = "def add(item, bucket=[]):\n    bucket.append(item)\n    return bucket\n"
    finding = Finding(
        rule_id="python.mutable-default-arg",
        severity="warning",
        message="Mutable default argument detected.",
        line=1,
        suggestion="Use None as the default value.",
    )
    explained = explain_finding(finding, code, "python")
    exp = explained.explanation
    assert exp.rule_id == "python.mutable-default-arg"
    assert exp.category == "correctness"
    assert exp.confidence >= 0.9
    assert "definition time" in exp.reasoning
    assert "leaks state" in exp.impact
    assert "None" in exp.remediation
    assert exp.evidence.line == 1
    assert "def add" in exp.evidence.highlighted_line
    assert len(exp.references) > 0


def test_explain_security_rule_fallback():
    code = 'query = f"SELECT * FROM users WHERE id = {user_id}"\n'
    finding = Finding(
        rule_id="security.sql-injection",
        severity="error",
        message="Possible SQL injection via string formatting.",
        line=1,
        suggestion="Use parameterized queries.",
    )
    explained = explain_finding(finding, code, "python")
    exp = explained.explanation
    assert exp.category == "security"
    assert exp.confidence >= 0.9
    assert "sql injection" in exp.summary.lower()
    assert exp.remediation == "Use parameterized queries."
    assert exp.evidence.line == 1


def test_explain_unknown_custom_rule_fallback():
    code = "do_legacy_thing()\n"
    finding = Finding(
        rule_id="custom.no-legacy-api",
        severity="info",
        message="Legacy API is deprecated.",
        line=1,
        suggestion="Migrate to v2 API.",
    )
    explained = explain_finding(finding, code, "python")
    exp = explained.explanation
    assert exp.category == "maintainability"
    assert exp.reasoning == "Legacy API is deprecated."
    assert exp.remediation == "Migrate to v2 API."
    assert 0.5 <= exp.confidence <= 1.0


def test_analyze_with_explanations_python_and_disabled_rules():
    code = "def f(x=[]):\n    try:\n        return eval(x)\n    except:\n        pass\n"
    explained, summary = analyze_with_explanations(code, "python")
    rule_ids = {item.rule_id for item in explained}
    assert "python.mutable-default-arg" in rule_ids
    assert "python.dangerous-eval-exec" in rule_ids
    assert "python.bare-except" in rule_ids
    assert summary["total"] == len(explained)
    assert summary["average_confidence"] > 0.8

    filtered, _ = analyze_with_explanations(
        code,
        "python",
        disabled_rules=["python.bare-except", "python.silent-except"],
    )
    filtered_ids = {item.rule_id for item in filtered}
    assert "python.bare-except" not in filtered_ids
    assert "python.silent-except" not in filtered_ids


def test_analyze_with_explanations_clean_code():
    code = "def greet(name: str) -> str:\n    return f'Hello, {name}'\n"
    explained, summary = analyze_with_explanations(code, "python")
    assert explained == []
    assert summary["total"] == 0
    assert summary["average_confidence"] == 1.0


def test_list_rule_explanations_catalog():
    rules = list_rule_explanations()
    assert len(rules) >= 10
    ids = {r["rule_id"] for r in rules}
    assert "python.bare-except" in ids
    assert "generic.loose-equality" in ids


def test_api_explain_python_endpoint():
    client = _make_client()
    resp = client.post(
        "/api/analyze/explain",
        json={
            "code": "try:\n    run()\nexcept:\n    pass\n",
            "language": "python",
            "context_lines": 1,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["language"] == "python"
    assert data["count"] >= 1
    assert data["summary"]["total"] == data["count"]
    first = data["findings"][0]
    assert "explanation" in first
    assert first["explanation"]["reasoning"]
    assert first["explanation"]["evidence"]["snippet"]


def test_api_explain_javascript_endpoint():
    client = _make_client()
    resp = client.post(
        "/api/analyze/explain",
        json={
            "code": "if (a == b) { console.log(eval(a)); }\n",
            "language": "javascript",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    ids = {f["rule_id"] for f in data["findings"]}
    assert "generic.loose-equality" in ids or "generic.eval-call" in ids


def test_api_explain_rejects_empty_and_oversized_code():
    client = _make_client(max_code_length=20)
    r_empty = client.post("/api/analyze/explain", json={"code": "   ", "language": "python"})
    assert r_empty.status_code == 422

    r_big = client.post("/api/analyze/explain", json={"code": "x = 1\n" * 10, "language": "python"})
    assert r_big.status_code == 413


def test_api_explain_rules_catalog_endpoint():
    client = _make_client()
    resp = client.get("/api/analyze/explain/rules")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == len(body["rules"])
    assert body["count"] >= 10
