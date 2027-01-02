"""Tests for deterministic anomaly detection over findings and code."""

import pytest

from backend.analyzer.anomaly import (
    AnomalyDetector,
    detect_anomalies,
    detect_code_anomalies,
)
from backend.analyzer.registry import Finding


def test_security_spike_escalates_when_paired_with_silent_except():
    findings = [
        Finding(rule_id="python.dangerous-eval-exec", severity="error", message="Use of eval()", line=4),
        Finding(rule_id="python.silent-except", severity="warning", message="Silent except", line=6),
    ]
    anomalies = detect_anomalies(findings, line_count=20, path="api/exec.py")
    assert anomalies
    top = anomalies[0]
    assert top.kind == "security_spike"
    assert top.severity == "critical"
    assert top.evidence["suppression_count"] == 1
    assert top.to_dict()["path"] == "api/exec.py"


def test_finding_density_and_repeated_pattern_detection():
    findings = [
        Finding(rule_id="python.print-call", severity="info", message="print()", line=1),
        Finding(rule_id="python.print-call", severity="info", message="print()", line=2),
        Finding(rule_id="python.print-call", severity="info", message="print()", line=3),
        Finding(rule_id="python.print-call", severity="info", message="print()", line=4),
    ]
    anomalies = detect_anomalies(findings, line_count=8, path="scripts/noisy.py")
    kinds = {a.kind for a in anomalies}
    assert "finding_density" in kinds
    assert "repeated_pattern" in kinds


def test_error_cluster_detects_nearby_errors():
    findings = [
        Finding(rule_id="python.dangerous-eval-exec", severity="error", message="eval 1", line=10),
        Finding(rule_id="python.syntax-error", severity="error", message="syntax", line=14),
        Finding(rule_id="python.print-call", severity="info", message="print", line=40),
    ]
    anomalies = detect_anomalies(findings, line_count=50)
    kinds = {a.kind for a in anomalies}
    assert "error_cluster" in kinds
    cluster = next(a for a in anomalies if a.kind == "error_cluster")
    assert cluster.lines == (10, 14)


def test_analyze_code_flags_deeply_nested_and_branchy_python_function():
    code = (
        "def messy(a, b, c, d, e):\n"
        "    if a:\n"
        "        for i in range(10):\n"
        "            if b and i > 1:\n"
        "                while c:\n"
        "                    if d:\n"
        "                        if e:\n"
        "                            return i\n"
        "    return 0\n"
    )
    anomalies = detect_code_anomalies(code, language="python", path="core/messy.py")
    complexity = [a for a in anomalies if a.kind == "complexity_outlier"]
    assert len(complexity) == 1
    assert complexity[0].evidence["name"] == "messy"
    assert complexity[0].evidence["nesting_depth"] >= 4


def test_detect_severity_outliers_and_summary():
    detector = AnomalyDetector(z_score_threshold=1.8)
    counts = {
        "a.py": 1,
        "b.py": 1,
        "c.py": 2,
        "d.py": 1,
        "e.py": 2,
        "hotspot.py": 20,
    }
    anomalies = detector.detect_severity_outliers(counts)
    assert len(anomalies) == 1
    assert anomalies[0].path == "hotspot.py"
    assert anomalies[0].kind == "severity_outlier"

    summary = detector.summarize(anomalies)
    assert summary["total"] == 1
    assert summary["by_kind"]["severity_outlier"] == 1
    assert summary["max_score"] == anomalies[0].score


def test_clean_findings_and_invalid_config():
    assert detect_anomalies([]) == []
    assert AnomalyDetector.summarize([])["total"] == 0
    with pytest.raises(ValueError, match="density_threshold"):
        AnomalyDetector(density_threshold=0)
    with pytest.raises(ValueError, match="repeat_threshold"):
        AnomalyDetector(repeat_threshold=1)
