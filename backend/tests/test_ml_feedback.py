"""Tests for the online ML feedback loop and API endpoints."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer import Finding, MLFeedbackLoop, OnlineLogisticModel
from backend.analyzer.ml_feedback_api import create_ml_feedback_router


def test_model_learns_and_auto_retrains_from_feedback() -> None:
    loop = MLFeedbackLoop(retrain_interval=6, learning_rate=0.35)
    f_good = Finding(
        rule_id="python.dangerous-eval-exec",
        severity="warning",
        message="Avoid eval() on untrusted input.",
        line=2,
        suggestion="Use ast.literal_eval().",
    )
    f_noisy = Finding(
        rule_id="python.print-call",
        severity="warning",
        message="Avoid print() call.",
        line=3,
        suggestion="Use logging.",
    )

    # Cold-start: both are warnings with similar baseline scores.
    before = {s.rule_id: s.acceptance_probability for s in loop.score_findings([f_good, f_noisy])}

    retrained_flags = []
    for _ in range(3):
        _, r1, _ = loop.record_feedback(f_good, "accepted")
        _, r2, _ = loop.record_feedback(f_noisy, "rejected")
        retrained_flags.extend([r1, r2])

    assert any(retrained_flags)
    after = {s.rule_id: s.acceptance_probability for s in loop.score_findings([f_good, f_noisy])}
    assert after[f_good.rule_id] > before[f_good.rule_id]
    assert after[f_noisy.rule_id] < before[f_noisy.rule_id]
    assert after[f_good.rule_id] > after[f_noisy.rule_id]

    metrics = loop.get_metrics()
    assert metrics.model_version >= 2
    assert metrics.accuracy >= 0.85
    assert metrics.total_examples == 6
    assert len(metrics.training_runs) >= 1


def test_model_serialization_round_trip() -> None:
    model = OnlineLogisticModel()
    model.partial_fit({"bias": 1.0, "rule:test.r": 1.0}, 1)
    restored = OnlineLogisticModel.from_dict(model.to_dict())
    assert restored.predict_proba({"bias": 1.0, "rule:test.r": 1.0}) == model.predict_proba(
        {"bias": 1.0, "rule:test.r": 1.0}
    )


def test_api_ml_feedback_lifecycle_and_validation() -> None:
    loop = MLFeedbackLoop(retrain_interval=4)
    app = FastAPI()
    app.include_router(create_ml_feedback_router(max_code_length=50_000, loop=loop))
    client = TestClient(app)

    for _ in range(2):
        fb1 = client.post(
            "/api/ml/feedback",
            json={
                "finding": {
                    "rule_id": "python.dangerous-eval-exec",
                    "severity": "error",
                    "message": "Use of eval()",
                    "line": 1,
                },
                "label": "accepted",
                "language": "python",
            },
        )
        assert fb1.status_code == 200

        fb2 = client.post(
            "/api/ml/feedback",
            json={
                "finding": {
                    "rule_id": "python.print-call",
                    "severity": "info",
                    "message": "print() call",
                    "line": 2,
                },
                "label": "rejected",
                "language": "python",
            },
        )
        assert fb2.status_code == 200

    retrain = client.post("/api/ml/retrain", json={"epochs": 3})
    assert retrain.status_code == 200
    assert retrain.json()["examples_used"] == 4

    scored = client.post(
        "/api/ml/score",
        json={"code": "def f(x):\n    print(x)\n    return eval(x)\n", "language": "python"},
    )
    assert scored.status_code == 200
    assert scored.json()["count"] >= 1
    assert scored.json()["findings"][0]["rule_id"] == "python.dangerous-eval-exec"

    metrics = client.get("/api/ml/metrics")
    assert metrics.status_code == 200
    assert metrics.json()["total_examples"] == 4

    bad = client.post("/api/ml/score", json={"code": "   ", "language": "python"})
    assert bad.status_code == 422

    reset = client.post("/api/ml/reset")
    assert reset.status_code == 200
    assert reset.json()["model_version"] == 1
