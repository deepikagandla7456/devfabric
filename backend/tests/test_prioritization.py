"""Tests for deterministic finding prioritization scoring."""

import pytest

from backend.analyzer import (
    Finding,
    FindingPrioritizer,
    PriorityWeights,
    RuleProfile,
    default_registry,
    prioritize_findings,
    score_finding,
)


def test_ranks_security_and_syntax_findings_ahead_of_style_and_logging():
    code = (
        "def f(items=[]):\n"
        "    if items == None:\n"
        "        print(items)\n"
        "    try:\n"
        "        return eval('1')\n"
        "    except:\n"
        "        pass\n"
    )
    findings = default_registry.run(code, language="python")
    ranked = prioritize_findings(findings)

    assert len(ranked) == len(findings)
    assert [item.rank for item in ranked] == list(range(1, len(ranked) + 1))
    assert ranked[0].rule_id == "python.dangerous-eval-exec"
    assert ranked[0].tier == "critical"
    assert ranked[0].category == "security"
    assert ranked[-1].rule_id in {"python.print-call", "python.none-comparison"}
    assert ranked[-1].tier == "low"
    # Scores are monotonically non-increasing.
    scores = [item.score for item in ranked]
    assert scores == sorted(scores, reverse=True)


def test_lower_effort_wins_tie_when_impact_risk_and_value_match():
    prioritizer = FindingPrioritizer(
        rule_profiles={
            "custom.quick": RuleProfile(
                impact=70.0, effort=10.0, risk=70.0, business_value=70.0
            ),
            "custom.slow": RuleProfile(
                impact=70.0, effort=80.0, risk=70.0, business_value=70.0
            ),
        }
    )
    slow = Finding(rule_id="custom.slow", severity="warning", message="Slow fix", line=1)
    quick = Finding(rule_id="custom.quick", severity="warning", message="Quick fix", line=2)

    ranked = prioritizer.prioritize([slow, quick])
    assert [item.rule_id for item in ranked] == ["custom.quick", "custom.slow"]
    assert ranked[0].score > ranked[1].score
    assert "quick win" in ranked[0].reason.lower()


def test_path_business_value_boosts_critical_modules():
    finding = Finding(
        rule_id="python.bare-except",
        severity="warning",
        message="Bare except clause.",
        line=10,
    )
    normal = score_finding(finding, path="scripts/helper.py")
    auth = score_finding(finding, path="backend/auth/login.py")

    assert auth.business_value > normal.business_value
    assert auth.risk > normal.risk
    assert auth.score > normal.score
    assert "auth" in auth.reason.lower()


def test_custom_weights_and_weight_validation():
    effort_heavy = PriorityWeights(impact=0.1, risk=0.1, business_value=0.1, effort=0.7)
    quick_style = Finding(rule_id="python.none-comparison", severity="info", message="None", line=1)
    hard_eval = Finding(rule_id="python.dangerous-eval-exec", severity="error", message="eval", line=2)

    ranked = prioritize_findings([hard_eval, quick_style], weights=effort_heavy)
    assert ranked[0].rule_id == "python.none-comparison"

    with pytest.raises(ValueError, match="non-negative"):
        PriorityWeights(impact=-1.0)
    with pytest.raises(ValueError, match="greater than zero"):
        PriorityWeights(impact=0.0, risk=0.0, business_value=0.0, effort=0.0)


def test_min_tier_limit_and_summary():
    findings = [
        Finding(rule_id="python.dangerous-eval-exec", severity="error", message="eval", line=1),
        Finding(rule_id="python.mutable-default-arg", severity="warning", message="mutable", line=2),
        Finding(rule_id="python.print-call", severity="info", message="print", line=3),
    ]
    prioritizer = FindingPrioritizer()
    high_only = prioritizer.prioritize(findings, min_tier="high")
    assert all(item.tier in {"critical", "high"} for item in high_only)

    top_one = prioritizer.prioritize(findings, limit=1)
    assert len(top_one) == 1
    assert top_one[0].rank == 1

    all_ranked = prioritizer.prioritize(findings)
    summary = prioritizer.summarize(all_ranked)
    assert summary["total"] == 3
    assert summary["by_tier"]["critical"] == 1
    assert summary["by_category"]["security"] == 1
    assert summary["quick_win_count"] >= 1
    assert summary["average_score"] > 0


def test_handles_project_finding_style_objects_without_rule_id():
    class DuckFinding:
        def __init__(self, path, severity, message, line=None, suggestion=""):
            self.path = path
            self.severity = severity
            self.message = message
            self.line = line
            self.suggestion = suggestion

    items = [
        DuckFinding("src/a.js", "info", "Found console.log() statement.", 2),
        DuckFinding("src/security.js", "error", "Use of eval() introduces security risks.", 5),
    ]
    ranked = prioritize_findings(items)
    assert ranked[0].path == "src/security.js"
    assert ranked[0].category == "security"
    assert ranked[0].tier == "critical"
    serialized = ranked[0].to_dict()
    assert serialized["rank"] == 1
    assert serialized["path"] == "src/security.js"
    assert serialized["score"] == ranked[0].score


def test_deterministic_ordering_for_identical_scores():
    a = Finding(rule_id="python.bare-except", severity="warning", message="second", line=20)
    b = Finding(rule_id="python.bare-except", severity="warning", message="first", line=5)
    run_one = prioritize_findings([a, b])
    run_two = prioritize_findings([b, a])
    assert [item.finding.line for item in run_one] == [5, 20]
    assert [item.finding.line for item in run_two] == [5, 20]


def test_validation_errors():
    prioritizer = FindingPrioritizer()
    finding = Finding(rule_id="python.print-call", severity="info", message="print", line=1)

    with pytest.raises(ValueError, match="paths length"):
        prioritizer.prioritize([finding], paths=[])
    with pytest.raises(ValueError, match="limit"):
        prioritizer.prioritize([finding], limit=-1)
    with pytest.raises(ValueError, match="Thresholds"):
        FindingPrioritizer(critical_threshold=30.0, high_threshold=50.0)
    with pytest.raises(ValueError, match="between 0 and 100"):
        RuleProfile(impact=120.0, effort=10.0, risk=10.0, business_value=10.0)
