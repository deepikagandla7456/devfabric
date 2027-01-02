"""Tests for analysis result personalization and feedback learning."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer import (
    Finding,
    ProfileStore,
    analyze_with_personalization,
    personalize_findings,
)
from backend.analyzer.personalization_api import create_personalization_router


def _make_client(store: ProfileStore | None = None) -> tuple[TestClient, ProfileStore]:
    backing = store or ProfileStore(max_users=50)
    app = FastAPI()
    app.include_router(create_personalization_router(max_code_length=50_000, profile_store=backing))
    return TestClient(app), backing


def test_feedback_boost_demote_and_auto_suppress() -> None:
    store = ProfileStore()
    findings = [
        Finding(rule_id="rule.a", severity="warning", message="Issue A", line=1, suggestion="Fix A. Extra detail."),
        Finding(rule_id="rule.b", severity="warning", message="Issue B", line=2, suggestion="Fix B. Extra detail."),
        Finding(rule_id="rule.c", severity="warning", message="Issue C", line=3, suggestion="Fix C."),
    ]

    store.record_feedback("alice", "rule.b", "accept")
    store.record_feedback("alice", "rule.b", "helpful")
    store.record_feedback("alice", "rule.a", "dismiss")
    for _ in range(3):
        store.record_feedback("alice", "rule.c", "dismiss")

    res = personalize_findings("alice", findings, profile_store=store, include_suppressed=True)
    assert [f.rule_id for f in res.findings] == ["rule.b", "rule.a"]
    assert res.findings[0].disposition == "boosted"
    assert res.findings[1].disposition == "demoted"
    assert res.suppressed_count == 1
    assert res.suppressed[0].rule_id == "rule.c"
    assert "auto-suppressed" in res.suppressed[0].reason.lower()

    # Restore brings rule.c back into active results.
    store.record_feedback("alice", "rule.c", "restore")
    restored = personalize_findings("alice", findings, profile_store=store)
    assert restored.suppressed_count == 0
    assert {f.rule_id for f in restored.findings} == {"rule.a", "rule.b", "rule.c"}


def test_explicit_preferences_verbosity_and_severity_filtering() -> None:
    store = ProfileStore()
    store.update_preferences(
        "bob",
        preferred_verbosity="concise",
        min_severity="warning",
        muted_rules=["rule.muted"],
        boosted_rules=["rule.boost"],
    )
    findings = [
        Finding(rule_id="rule.info", severity="info", message="Minor note", line=1, suggestion="Ignore."),
        Finding(rule_id="rule.muted", severity="error", message="Muted error", line=2, suggestion="Fix."),
        Finding(
            rule_id="rule.boost",
            severity="warning",
            message="Important warning",
            line=3,
            suggestion="First sentence. Second verbose sentence.",
        ),
    ]

    res = personalize_findings("bob", findings, profile_store=store, include_suppressed=True)
    assert res.returned_count == 1
    assert res.findings[0].rule_id == "rule.boost"
    assert res.findings[0].suggestion == "First sentence."
    assert res.findings[0].disposition == "boosted"
    assert res.suppressed_count == 2


def test_coding_style_learning_python_and_js() -> None:
    store = ProfileStore()
    py_code = (
        "def greet(name: str) -> str:\n"
        '    """Greet user."""\n'
        "    return 'hi ' + 'there'\n"
    )
    store.update_preferences("carol", preferred_verbosity="detailed")
    result = analyze_with_personalization(
        "carol",
        py_code + "x = eval('1')\n",
        "python",
        profile_store=store,
    )
    assert result.detected_style.samples_observed == 1
    assert result.detected_style.quote_style == "single"
    assert result.detected_style.indent_style == "spaces"
    assert result.detected_style.indent_width == 4
    assert result.detected_style.type_hint_ratio == 1.0
    assert result.detected_style.docstring_ratio == 1.0
    assert any("observed style" in f.suggestion for f in result.findings)

    js_style = store.learn_style_from_code(
        "dave",
        "function f() {\n  const a = 'one';\n  const b = 'two';\n  return a + b;\n}\n",
        "javascript",
    )
    assert js_style.indent_width == 2
    assert js_style.quote_style == "single"
    assert js_style.semicolon_ratio >= 0.8


def test_api_feedback_preferences_profile_and_analyze_flow() -> None:
    client, _ = _make_client()

    fb = client.post(
        "/api/ai/personalization/feedback",
        json={"user_id": "u1", "rule_id": "python.dangerous-eval-exec", "action": "helpful"},
    )
    assert fb.status_code == 200
    assert fb.json()["rule_stats"]["python.dangerous-eval-exec"]["helpful"] == 1

    prefs = client.put(
        "/api/ai/personalization/preferences",
        json={"user_id": "u1", "min_severity": "warning", "preferred_verbosity": "concise"},
    )
    assert prefs.status_code == 200
    assert prefs.json()["preferences"]["min_severity"] == "warning"

    analyzed = client.post(
        "/api/ai/personalization/analyze",
        json={
            "user_id": "u1",
            "code": "def f(x):\n    return eval(x)\n",
            "language": "python",
            "include_suppressed": True,
        },
    )
    assert analyzed.status_code == 200
    body = analyzed.json()
    assert body["returned_count"] >= 1
    assert body["findings"][0]["rule_id"] == "python.dangerous-eval-exec"
    assert body["findings"][0]["disposition"] == "boosted"

    profile = client.get("/api/ai/personalization/profile/u1")
    assert profile.status_code == 200
    assert profile.json()["total_feedback"] == 1

    deleted = client.delete("/api/ai/personalization/profile/u1")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True


def test_api_validation_errors() -> None:
    client, _ = _make_client()
    empty = client.post(
        "/api/ai/personalization/analyze",
        json={"user_id": "u1", "code": "   ", "language": "python"},
    )
    assert empty.status_code == 422

    bad_action = client.post(
        "/api/ai/personalization/feedback",
        json={"user_id": "u1", "rule_id": "r1", "action": "invalid"},
    )
    assert bad_action.status_code == 422
