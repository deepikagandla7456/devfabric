"""Tests for analysis result forecasting engine and API endpoint."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer import HistoricalSnapshot, TeamVelocity, forecast_issues
from backend.analyzer.forecasting_api import create_forecasting_router


def _make_client() -> TestClient:
    app = FastAPI()
    app.include_router(create_forecasting_router(max_code_length=50_000))
    return TestClient(app)


def test_degrading_trend_with_high_velocity_and_low_review() -> None:
    code = (
        "def run(data):\n"
        "    # FIXME: validate schema\n"
        "    # TODO: handle timeouts\n"
        "    return eval(data)\n"
    )
    history = [
        HistoricalSnapshot(period="W1", findings_total=1, errors=0, warnings=1),
        HistoricalSnapshot(
            period="W2",
            findings_total=3,
            errors=1,
            warnings=2,
            rule_counts={"python.dangerous-eval-exec": 2},
        ),
        HistoricalSnapshot(
            period="W3",
            findings_total=5,
            errors=1,
            warnings=4,
            rule_counts={"python.dangerous-eval-exec": 2},
        ),
        HistoricalSnapshot(period="W4", findings_total=7, errors=2, warnings=5),
    ]
    velocity = TeamVelocity(
        commits_per_period=20,
        avg_files_changed_per_commit=3.0,
        fix_rate_per_period=0.2,
        review_coverage=0.4,
        contributors=5,
    )

    report = forecast_issues(
        code,
        "python",
        history=history,
        velocity=velocity,
        horizon_periods=4,
    )
    assert report.metadata["provider"] == "local-forecasting-engine"
    assert report.velocity_factor > 1.2
    assert len(report.projections) == 4
    assert report.projections[0].lower_bound <= report.projections[0].predicted_findings <= report.projections[0].upper_bound

    categories = {issue.category for issue in report.predicted_issues}
    assert "recurring-hotspot" in categories
    assert "review-gap-regression" in categories
    assert "latent-marker-debt" in categories
    assert "complexity-defect-risk" in categories
    assert len(report.recommendations) >= 2


def test_improving_trend_reduces_projected_findings() -> None:
    code = "def add(a: int, b: int) -> int:\n    return a + b\n"
    history = [
        HistoricalSnapshot(period="W1", findings_total=10, errors=2, warnings=8),
        HistoricalSnapshot(period="W2", findings_total=7, errors=1, warnings=6),
        HistoricalSnapshot(period="W3", findings_total=4, errors=0, warnings=4),
        HistoricalSnapshot(period="W4", findings_total=2, errors=0, warnings=2),
    ]

    report = forecast_issues(code, "python", history=history, horizon_periods=3)
    assert report.trend.direction == "improving"
    assert report.trend.slope_per_period < 0
    assert report.trend.confidence == "high"
    assert report.projections[-1].predicted_findings == 0.0


def test_code_only_forecast_works() -> None:
    report = forecast_issues("x = 1\n", "python", horizon_periods=2)
    assert report.trend.direction == "stable"
    assert report.trend.confidence == "low"
    assert len(report.projections) == 2
    assert report.overall_risk == "low"
    assert len(report.recommendations) >= 1


def test_api_forecast_endpoint_and_validation() -> None:
    client = _make_client()

    ok = client.post(
        "/api/ai/forecast",
        json={
            "code": "def f(x):\n    # FIXME: fix\n    return eval(x)\n",
            "language": "PYTHON",
            "history": [
                {"period": "W1", "findings_total": 1},
                {"period": "W2", "findings_total": 3},
                {"period": "W3", "findings_total": 5},
            ],
            "velocity": {
                "commits_per_period": 12,
                "avg_files_changed_per_commit": 2.5,
                "fix_rate_per_period": 0.5,
                "review_coverage": 0.5,
                "contributors": 3,
            },
            "horizon_periods": 3,
        },
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["language"] == "python"
    assert len(body["projections"]) == 3
    assert body["metadata"]["provider"] == "local-forecasting-engine"

    empty = client.post("/api/ai/forecast", json={"code": "   ", "language": "python"})
    assert empty.status_code == 422

    bad_horizon = client.post(
        "/api/ai/forecast",
        json={"code": "x = 1\n", "language": "python", "horizon_periods": 50},
    )
    assert bad_horizon.status_code == 422
