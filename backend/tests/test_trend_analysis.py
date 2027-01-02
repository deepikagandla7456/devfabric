"""Tests for code quality trend analysis and actionable insights."""

from backend.trend_analysis import TrendAnalyzer


def test_improving_trend_reports_positive_delta_and_insight():
    analyzer = TrendAnalyzer()
    analyzer.record_snapshot(project="api", error_count=2, warning_count=2, label="v1")
    analyzer.record_snapshot(project="api", error_count=1, warning_count=1, label="v2")
    analyzer.record_snapshot(project="api", error_count=0, warning_count=0, label="v3")

    report = analyzer.analyze_trend(project="api")
    assert report["direction"] == "improving"
    assert report["snapshot_count"] == 3
    assert report["summary"]["latest_score"] == 100.0
    assert report["summary"]["score_delta"] > 0
    assert report["summary"]["issue_delta"] == -4
    assert any(item["kind"] == "improvement" for item in report["insights"])


def test_degrading_trend_and_persistent_errors_generate_alerts():
    analyzer = TrendAnalyzer()
    analyzer.record_snapshot(project="web", error_count=1, warning_count=0, label="c1")
    analyzer.record_snapshot(project="web", error_count=1, warning_count=1, label="c2")
    analyzer.record_snapshot(project="web", error_count=3, warning_count=2, label="c3")

    report = analyzer.analyze_trend(project="web")
    assert report["direction"] == "degrading"
    assert report["summary"]["score_delta"] < 0
    insight_kinds = {item["kind"] for item in report["insights"]}
    assert "regression" in insight_kinds
    assert "recent_spike" in insight_kinds
    assert "persistent_errors" in insight_kinds


def test_language_filter_and_empty_project_onboarding():
    analyzer = TrendAnalyzer()
    empty_report = analyzer.analyze_trend(project="unknown")
    assert empty_report["direction"] == "insufficient_data"
    assert empty_report["insights"][0]["kind"] == "onboarding"

    analyzer.record_snapshot(project="mono", language="python", error_count=1)
    analyzer.record_snapshot(project="mono", language="typescript", error_count=0)

    ts_report = analyzer.analyze_trend(project="mono", language="typescript")
    assert ts_report["snapshot_count"] == 1
    assert ts_report["summary"]["latest_score"] == 100.0
    assert analyzer.clear_project("mono") == 2
