"""Deterministic anomaly detection for static analysis findings and source code."""

from __future__ import annotations

import ast
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import math
from typing import Any, Iterable, Literal, Mapping, Optional, Sequence

from backend.analyzer.registry import Finding
from backend.analyzer.rules import default_registry

AnomalySeverity = Literal["critical", "high", "medium", "low"]
AnomalyKind = Literal[
    "security_spike",
    "finding_density",
    "repeated_pattern",
    "error_cluster",
    "complexity_outlier",
    "severity_outlier",
]

_SEVERITY_ORDER: dict[str, int] = {"critical": 4, "high": 3, "medium": 2, "low": 1}
_SECURITY_KEYWORDS: tuple[str, ...] = (
    "eval(",
    "exec(",
    "arbitrary code",
    "injection",
    "sql",
    "xss",
    "secret",
    "password",
    "hardcoded",
)
_SUPPRESSION_RULE_IDS: frozenset[str] = frozenset(
    {"python.bare-except", "python.silent-except"}
)


@dataclass(frozen=True)
class Anomaly:
    """An unusual pattern, outlier, or risk cluster detected during analysis."""

    kind: AnomalyKind
    severity: AnomalySeverity
    score: float
    message: str
    path: Optional[str] = None
    lines: tuple[int, ...] = ()
    rule_ids: tuple[str, ...] = ()
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the anomaly into a JSON-compatible dictionary."""
        return {
            "kind": self.kind,
            "severity": self.severity,
            "score": self.score,
            "message": self.message,
            "path": self.path,
            "lines": list(self.lines),
            "rule_ids": list(self.rule_ids),
            "evidence": dict(self.evidence),
        }


def _is_security_finding(finding: Any) -> bool:
    rule_id = str(getattr(finding, "rule_id", "") or "").lower()
    message = str(getattr(finding, "message", "") or "").lower()
    if "eval" in rule_id or "exec" in rule_id or "security" in rule_id:
        return True
    return any(keyword in message for keyword in _SECURITY_KEYWORDS)


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _python_function_metrics(tree: ast.AST) -> list[dict[str, Any]]:
    """Measure branch count and max nesting depth for Python functions."""
    branch_nodes = (
        ast.If,
        ast.For,
        ast.AsyncFor,
        ast.While,
        ast.Try,
        ast.ExceptHandler,
        ast.With,
        ast.AsyncWith,
        ast.IfExp,
        ast.BoolOp,
    )
    metrics: list[dict[str, Any]] = []

    def max_depth(node: ast.AST, depth: int = 0) -> int:
        best = depth
        for child in ast.iter_child_nodes(node):
            next_depth = depth + 1 if isinstance(child, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try)) else depth
            best = max(best, max_depth(child, next_depth))
        return best

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            branches = 1 + sum(1 for child in ast.walk(node) if isinstance(child, branch_nodes))
            depth = max_depth(node)
            span = (getattr(node, "end_lineno", node.lineno) or node.lineno) - node.lineno + 1
            metrics.append(
                {
                    "name": node.name,
                    "line": node.lineno,
                    "branches": branches,
                    "nesting_depth": depth,
                    "length": span,
                }
            )
    return metrics


class AnomalyDetector:
    """Detect statistical outliers, risk clusters, and unusual code patterns."""

    def __init__(
        self,
        *,
        density_threshold: float = 0.15,
        min_findings_for_density: int = 3,
        repeat_threshold: int = 3,
        cluster_window_lines: int = 10,
        branch_outlier_threshold: int = 10,
        nesting_outlier_threshold: int = 4,
        z_score_threshold: float = 2.0,
    ) -> None:
        if density_threshold <= 0:
            raise ValueError("density_threshold must be greater than zero.")
        if min_findings_for_density < 1:
            raise ValueError("min_findings_for_density must be at least 1.")
        if repeat_threshold < 2:
            raise ValueError("repeat_threshold must be at least 2.")
        if cluster_window_lines < 1:
            raise ValueError("cluster_window_lines must be at least 1.")
        if branch_outlier_threshold < 2:
            raise ValueError("branch_outlier_threshold must be at least 2.")
        if nesting_outlier_threshold < 2:
            raise ValueError("nesting_outlier_threshold must be at least 2.")
        if z_score_threshold <= 0:
            raise ValueError("z_score_threshold must be greater than zero.")

        self.density_threshold = density_threshold
        self.min_findings_for_density = min_findings_for_density
        self.repeat_threshold = repeat_threshold
        self.cluster_window_lines = cluster_window_lines
        self.branch_outlier_threshold = branch_outlier_threshold
        self.nesting_outlier_threshold = nesting_outlier_threshold
        self.z_score_threshold = z_score_threshold

    def analyze_findings(
        self,
        findings: Iterable[Finding | Any],
        *,
        line_count: Optional[int] = None,
        path: Optional[str] = None,
        baseline_density: Optional[float] = None,
    ) -> list[Anomaly]:
        """Inspect analyzer findings for security spikes, density anomalies, and clusters."""
        items = list(findings)
        if not items:
            return []

        anomalies: list[Anomaly] = []

        # 1. Security risk spike (escalated when paired with error suppression).
        security_items = [item for item in items if _is_security_finding(item)]
        suppression_items = [
            item
            for item in items
            if str(getattr(item, "rule_id", "") or "") in _SUPPRESSION_RULE_IDS
        ]
        if security_items:
            lines = tuple(sorted({int(line) for item in security_items if (line := getattr(item, "line", None)) is not None}))
            rule_ids = tuple(sorted({str(getattr(item, "rule_id", "") or "unknown") for item in security_items}))
            paired_with_suppression = bool(suppression_items)
            score = _clamp(75.0 + 10.0 * min(len(security_items) - 1, 2) + (15.0 if paired_with_suppression else 0.0))
            severity: AnomalySeverity = "critical" if (paired_with_suppression or len(security_items) >= 2) else "high"
            message = (
                f"Detected {len(security_items)} high-risk security finding(s) alongside error suppression."
                if paired_with_suppression
                else f"Detected {len(security_items)} high-risk security finding(s)."
            )
            anomalies.append(
                Anomaly(
                    kind="security_spike",
                    severity=severity,
                    score=round(score, 2),
                    message=message,
                    path=path,
                    lines=lines,
                    rule_ids=rule_ids,
                    evidence={
                        "security_count": len(security_items),
                        "suppression_count": len(suppression_items),
                    },
                )
            )

        # 2. Finding density spike relative to baseline or configured threshold.
        if line_count is not None and line_count > 0 and len(items) >= self.min_findings_for_density:
            density = len(items) / line_count
            threshold = (
                max(self.density_threshold, baseline_density * 2.0)
                if baseline_density is not None and baseline_density > 0
                else self.density_threshold
            )
            if density >= threshold:
                ratio = density / threshold
                severity = "high" if ratio >= 2.0 else "medium"
                score = _clamp(50.0 + min(ratio, 3.0) * 15.0)
                anomalies.append(
                    Anomaly(
                        kind="finding_density",
                        severity=severity,
                        score=round(score, 2),
                        message=f"Finding density ({density:.2f}/line) exceeds expected threshold ({threshold:.2f}/line).",
                        path=path,
                        evidence={
                            "finding_count": len(items),
                            "line_count": line_count,
                            "density": round(density, 4),
                            "threshold": round(threshold, 4),
                        },
                    )
                )

        # 3. Repeated identical rule pattern.
        by_rule: dict[str, list[Any]] = defaultdict(list)
        for item in items:
            rule_id = str(getattr(item, "rule_id", "") or "")
            if rule_id:
                by_rule[rule_id].append(item)
        for rule_id, group in sorted(by_rule.items()):
            if len(group) >= self.repeat_threshold:
                lines = tuple(sorted({int(line) for item in group if (line := getattr(item, "line", None)) is not None}))
                severity = "high" if any(getattr(item, "severity", "") == "error" for item in group) else "medium"
                score = _clamp(45.0 + min(len(group) - self.repeat_threshold, 5) * 8.0)
                anomalies.append(
                    Anomaly(
                        kind="repeated_pattern",
                        severity=severity,
                        score=round(score, 2),
                        message=f"Rule '{rule_id}' triggered {len(group)} times.",
                        path=path,
                        lines=lines,
                        rule_ids=(rule_id,),
                        evidence={"count": len(group), "threshold": self.repeat_threshold},
                    )
                )

        # 4. Tight cluster of error-severity findings.
        error_items = sorted(
            (item for item in items if getattr(item, "severity", "") == "error" and getattr(item, "line", None) is not None),
            key=lambda item: int(getattr(item, "line")),
        )
        if len(error_items) >= 2:
            window_lines: list[int] = [int(getattr(error_items[0], "line"))]
            window_rules: list[str] = [str(getattr(error_items[0], "rule_id", "") or "unknown")]
            best_cluster: tuple[list[int], list[str]] = ([], [])
            for item in error_items[1:]:
                ln = int(getattr(item, "line"))
                if ln - window_lines[0] <= self.cluster_window_lines:
                    window_lines.append(ln)
                    window_rules.append(str(getattr(item, "rule_id", "") or "unknown"))
                else:
                    if len(window_lines) > len(best_cluster[0]):
                        best_cluster = (list(window_lines), list(window_rules))
                    window_lines = [ln]
                    window_rules = [str(getattr(item, "rule_id", "") or "unknown")]
            if len(window_lines) > len(best_cluster[0]):
                best_cluster = (list(window_lines), list(window_rules))
            if len(best_cluster[0]) >= 2:
                cluster_lines, cluster_rules = best_cluster
                anomalies.append(
                    Anomaly(
                        kind="error_cluster",
                        severity="high",
                        score=round(_clamp(65.0 + 7.0 * min(len(cluster_lines) - 2, 4)), 2),
                        message=f"Cluster of {len(cluster_lines)} error-severity findings within {self.cluster_window_lines} lines.",
                        path=path,
                        lines=tuple(cluster_lines),
                        rule_ids=tuple(sorted(set(cluster_rules))),
                        evidence={
                            "cluster_size": len(cluster_lines),
                            "window_lines": self.cluster_window_lines,
                        },
                    )
                )

        anomalies.sort(key=lambda a: (-_SEVERITY_ORDER[a.severity], -a.score, a.kind, a.path or ""))
        return anomalies

    def analyze_code(
        self,
        code: str,
        *,
        language: str = "python",
        path: Optional[str] = None,
        baseline_density: Optional[float] = None,
    ) -> list[Anomaly]:
        """Run static rules and structural complexity checks on raw source code."""
        findings = default_registry.run(code, language=language)
        line_count = len(code.splitlines())
        anomalies = self.analyze_findings(
            findings,
            line_count=line_count,
            path=path,
            baseline_density=baseline_density,
        )

        if language.strip().lower() == "python":
            try:
                tree = ast.parse(code)
            except SyntaxError:
                tree = None
            if tree is not None:
                for fn in _python_function_metrics(tree):
                    if fn["branches"] >= self.branch_outlier_threshold or fn["nesting_depth"] >= self.nesting_outlier_threshold:
                        severity: AnomalySeverity = (
                            "high"
                            if fn["branches"] >= self.branch_outlier_threshold + 5
                            or fn["nesting_depth"] >= self.nesting_outlier_threshold + 2
                            else "medium"
                        )
                        score = _clamp(
                            45.0
                            + max(0, fn["branches"] - self.branch_outlier_threshold) * 5.0
                            + max(0, fn["nesting_depth"] - self.nesting_outlier_threshold) * 10.0
                        )
                        anomalies.append(
                            Anomaly(
                                kind="complexity_outlier",
                                severity=severity,
                                score=round(score, 2),
                                message=(
                                    f"Function '{fn['name']}' is unusually complex "
                                    f"({fn['branches']} branches, nesting depth {fn['nesting_depth']})."
                                ),
                                path=path,
                                lines=(fn["line"],),
                                evidence=fn,
                            )
                        )

        anomalies.sort(key=lambda a: (-_SEVERITY_ORDER[a.severity], -a.score, a.kind, a.path or ""))
        return anomalies

    def detect_severity_outliers(
        self,
        counts_by_path: Mapping[str, int],
    ) -> list[Anomaly]:
        """Flag project files whose finding count is a statistical outlier vs. peers."""
        if len(counts_by_path) < 3:
            return []
        values = list(counts_by_path.values())
        mean = sum(values) / len(values)
        variance = sum((val - mean) ** 2 for val in values) / len(values)
        std_dev = math.sqrt(variance)
        if std_dev == 0.0:
            return []

        anomalies: list[Anomaly] = []
        for path, count in sorted(counts_by_path.items()):
            z_score = (count - mean) / std_dev
            if z_score >= self.z_score_threshold:
                severity: AnomalySeverity = "high" if z_score >= self.z_score_threshold + 1.0 else "medium"
                score = _clamp(55.0 + (z_score - self.z_score_threshold) * 20.0)
                anomalies.append(
                    Anomaly(
                        kind="severity_outlier",
                        severity=severity,
                        score=round(score, 2),
                        message=f"File '{path}' has {count} findings (z-score {z_score:.2f} above mean {mean:.2f}).",
                        path=path,
                        evidence={
                            "count": count,
                            "mean": round(mean, 2),
                            "std_dev": round(std_dev, 2),
                            "z_score": round(z_score, 2),
                        },
                    )
                )
        anomalies.sort(key=lambda a: (-_SEVERITY_ORDER[a.severity], -a.score, a.path or ""))
        return anomalies

    @staticmethod
    def summarize(anomalies: Sequence[Anomaly]) -> dict[str, Any]:
        """Aggregate anomaly counts by severity and kind."""
        by_severity = Counter(a.severity for a in anomalies)
        by_kind = Counter(a.kind for a in anomalies)
        return {
            "total": len(anomalies),
            "by_severity": {
                level: by_severity.get(level, 0)
                for level in ("critical", "high", "medium", "low")
            },
            "by_kind": dict(sorted(by_kind.items())),
            "max_score": max((a.score for a in anomalies), default=0.0),
        }


default_anomaly_detector = AnomalyDetector()


def detect_anomalies(
    findings: Iterable[Finding | Any],
    *,
    line_count: Optional[int] = None,
    path: Optional[str] = None,
    baseline_density: Optional[float] = None,
) -> list[Anomaly]:
    """Detect anomalies in findings using the default detector."""
    return default_anomaly_detector.analyze_findings(
        findings,
        line_count=line_count,
        path=path,
        baseline_density=baseline_density,
    )


def detect_code_anomalies(
    code: str,
    *,
    language: str = "python",
    path: Optional[str] = None,
    baseline_density: Optional[float] = None,
) -> list[Anomaly]:
    """Detect finding and structural anomalies in source code using the default detector."""
    return default_anomaly_detector.analyze_code(
        code,
        language=language,
        path=path,
        baseline_density=baseline_density,
    )
