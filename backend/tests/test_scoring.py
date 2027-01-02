"""Tests for custom scoring models and analysis result evaluation."""

import pytest

from backend.scoring import ScoringRegistry


def test_builtin_models_and_custom_model_creation():
    registry = ScoringRegistry()
    builtin_ids = {m.id for m in registry.list_models()}
    assert {"balanced", "security-strict"}.issubset(builtin_ids)

    custom = registry.create_model(
        model_id="ci-gate",
        name="CI Quality Gate",
        description="Strict gate for production services",
        base_score=100.0,
        pass_threshold=80.0,
        severity_weights={"error": 30.0, "warning": 10.0, "info": 1.0},
        keyword_penalties={"eval": 25.0},
        suggestion_penalty=2.5,
    )
    assert custom.id == "ci-gate"
    assert registry.get_model("ci-gate") is not None


def test_applying_different_models_produces_distinct_scores_and_verdicts():
    registry = ScoringRegistry()
    registry.create_model(
        model_id="lenient",
        name="Lenient",
        pass_threshold=60.0,
        severity_weights={"error": 15.0, "warning": 5.0, "info": 0.0},
    )

    findings = [
        {"severity": "error", "message": "Use of eval() introduces security risks."},
        {"severity": "warning", "message": "Bare except clause."},
    ]

    lenient_res = registry.evaluate(model_id="lenient", findings=findings)
    strict_res = registry.evaluate(model_id="security-strict", findings=findings)

    # Lenient: 100 - 15 - 5 = 80 (B, passed)
    assert lenient_res["score"] == 80.0
    assert lenient_res["grade"] == "B"
    assert lenient_res["passed"] is True

    # Security-strict: 100 - 40 - 15 - 20(eval) = 25 (F, failed)
    assert strict_res["score"] == 25.0
    assert strict_res["grade"] == "F"
    assert strict_res["passed"] is False
    assert len(strict_res["breakdown"]) == 3


def test_score_clamping_and_builtin_deletion_protection():
    registry = ScoringRegistry()
    many_errors = [{"severity": "error", "message": "Syntax error"} for _ in range(10)]
    res = registry.evaluate(model_id="balanced", findings=many_errors)
    assert res["score"] == 0.0
    assert res["grade"] == "F"

    with pytest.raises(ValueError, match="Cannot delete built-in"):
        registry.delete_model("balanced")

    registry.create_model(model_id="temp-model", name="Temp")
    assert registry.delete_model("temp-model") is True
    assert registry.delete_model("temp-model") is False
