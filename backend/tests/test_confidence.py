"""Tests for calibrated finding confidence scoring and uncertainty intervals."""

import pytest

from backend.analyzer.confidence import (
    ConfidenceProfile,
    ConfidenceScorer,
    score_confidence,
    score_findings_confidence,
)
from backend.analyzer.registry import Finding


def test_ast_rules_score_higher_confidence_than_regex_rules():
    syntax = Finding(rule_id="python.syntax-error", severity="error", message="SyntaxError: bad syntax", line=1)
    loose_eq = Finding(rule_id="generic.loose-equality", severity="warning", message="Loose equality == found", line=2)

    s_syntax = score_confidence(syntax)
    s_loose = score_confidence(loose_eq)

    assert s_syntax.confidence > s_loose.confidence
    assert s_syntax.uncertainty < s_loose.uncertainty
    assert s_syntax.level == "high"
    assert s_syntax.method == "ast"
    assert s_loose.method == "regex"
    assert s_syntax.lower_bound <= s_syntax.confidence <= s_syntax.upper_bound


def test_syntax_error_and_missing_line_widen_uncertainty():
    clean = Finding(rule_id="python.bare-except", severity="warning", message="Bare except clause", line=5)
    no_line = Finding(rule_id="python.bare-except", severity="warning", message="Bare except clause", line=None)

    baseline = score_confidence(clean)
    degraded_line = score_confidence(no_line)
    degraded_syntax = score_confidence(clean, has_syntax_error=True)

    assert degraded_line.confidence < baseline.confidence
    assert degraded_line.uncertainty > baseline.uncertainty
    assert degraded_syntax.confidence < baseline.confidence
    assert degraded_syntax.uncertainty > baseline.uncertainty


def test_corroboration_and_test_file_adjustments():
    finding = Finding(rule_id="python.print-call", severity="info", message="Found print() call", line=3)
    scorer = ConfidenceScorer()

    plain = scorer.score(finding, path="app/service.py")
    corroborated = scorer.score(finding, path="app/service.py", corroborations=2)
    in_tests = scorer.score(finding, path="backend/tests/test_demo.py")

    assert corroborated.confidence > plain.confidence
    assert corroborated.uncertainty <= plain.uncertainty
    assert in_tests.confidence < plain.confidence
    assert in_tests.level in {"medium", "low"}


def test_score_many_filters_sorts_and_summarizes():
    findings = [
        Finding(rule_id="generic.console-log", severity="info", message="console.log() call", line=10),
        Finding(rule_id="python.dangerous-eval-exec", severity="error", message="Use of eval()", line=2),
        Finding(rule_id="python.bare-except", severity="warning", message="Bare except clause", line=2),
    ]
    ranked = score_findings_confidence(findings, min_confidence=0.70)
    assert [item.rule_id for item in ranked] == [
        "python.bare-except",
        "python.dangerous-eval-exec",
    ]
    assert ranked[0].to_dict()["interval"] == [ranked[0].lower_bound, ranked[0].upper_bound]

    summary = ConfidenceScorer.summarize(ranked)
    assert summary["total"] == 2
    assert summary["by_level"]["high"] == 2
    assert 0.0 <= summary["mean_confidence"] <= 1.0


def test_validation_errors_and_empty_summary():
    assert ConfidenceScorer.summarize([])["total"] == 0
    with pytest.raises(ValueError, match="base_confidence"):
        ConfidenceProfile(base_confidence=1.2, uncertainty=0.1)
    with pytest.raises(ValueError, match="uncertainty"):
        ConfidenceProfile(base_confidence=0.5, uncertainty=0.9)
    with pytest.raises(ValueError, match="Thresholds"):
        ConfidenceScorer(high_threshold=0.4, medium_threshold=0.7)
    with pytest.raises(ValueError, match="min_confidence"):
        score_findings_confidence([], min_confidence=1.5)
    with pytest.raises(ValueError, match="corroborations"):
        score_confidence(Finding("x", "info", "msg long enough", 1), corroborations=-1)
