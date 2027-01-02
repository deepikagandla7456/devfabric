"""Code quality trend analysis and actionable insight generation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


def compute_quality_score(
    *,
    error_count: int = 0,
    warning_count: int = 0,
    info_count: int = 0,
    suggestion_count: int = 0,
) -> float:
    """Compute a deterministic 0-100 quality score from analysis counts."""
    penalty = (
        error_count * 20.0
        + warning_count * 8.0
        + info_count * 2.0
        + suggestion_count * 2.0
    )
    return round(max(0.0, min(100.0, 100.0 - penalty)), 2)


@dataclass
class QualitySnapshot:
    """Point-in-time code quality measurement from an analysis run."""

    id: str
    project: str
    operation: str
    language: str
    line_count: int
    error_count: int
    warning_count: int
    info_count: int
    suggestion_count: int
    quality_score: float
    label: str = ""
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @property
    def total_issues(self) -> int:
        return self.error_count + self.warning_count + self.info_count

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "project": self.project,
            "operation": self.operation,
            "language": self.language,
            "line_count": self.line_count,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "info_count": self.info_count,
            "total_issues": self.total_issues,
            "suggestion_count": self.suggestion_count,
            "quality_score": self.quality_score,
            "label": self.label,
            "timestamp": self.timestamp,
        }


class TrendAnalyzer:
    """Tracks quality snapshots over time and generates evolution insights."""

    def __init__(self) -> None:
        self._snapshots: dict[str, list[QualitySnapshot]] = {}

    def record_snapshot(
        self,
        *,
        project: str = "default",
        operation: str = "debug",
        language: str = "python",
        line_count: int = 0,
        error_count: int = 0,
        warning_count: int = 0,
        info_count: int = 0,
        suggestion_count: int = 0,
        label: str = "",
        timestamp: Optional[str] = None,
    ) -> QualitySnapshot:
        proj = project.strip() or "default"
        score = compute_quality_score(
            error_count=error_count,
            warning_count=warning_count,
            info_count=info_count,
            suggestion_count=suggestion_count,
        )
        snap = QualitySnapshot(
            id=f"snap-{uuid.uuid4().hex[:8]}",
            project=proj,
            operation=operation.strip().lower(),
            language=language.strip().lower(),
            line_count=max(line_count, 0),
            error_count=max(error_count, 0),
            warning_count=max(warning_count, 0),
            info_count=max(info_count, 0),
            suggestion_count=max(suggestion_count, 0),
            quality_score=score,
            label=label.strip(),
            timestamp=timestamp or datetime.now(timezone.utc).isoformat(),
        )
        self._snapshots.setdefault(proj, []).append(snap)
        return snap

    def clear_project(self, project: str = "default") -> int:
        removed = len(self._snapshots.get(project, []))
        self._snapshots.pop(project, None)
        return removed

    def analyze_trend(
        self,
        *,
        project: str = "default",
        language: Optional[str] = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        raw = list(self._snapshots.get(project.strip() or "default", []))
        if language:
            lang = language.strip().lower()
            raw = [s for s in raw if s.language == lang]

        series = raw[-max(limit, 1) :]
        if not series:
            return {
                "project": project,
                "direction": "insufficient_data",
                "snapshot_count": 0,
                "summary": {
                    "latest_score": None,
                    "score_delta": 0.0,
                    "recent_delta": 0.0,
                    "issue_delta": 0,
                    "average_score": None,
                },
                "series": [],
                "insights": [
                    {
                        "kind": "onboarding",
                        "severity": "info",
                        "message": "No quality snapshots recorded yet for this project.",
                        "recommendation": "Run debug, explain, or project analysis to start tracking trends.",
                    }
                ],
            }

        scores = [s.quality_score for s in series]
        first = series[0]
        latest = series[-1]
        previous = series[-2] if len(series) >= 2 else first

        score_delta = round(latest.quality_score - first.quality_score, 2)
        recent_delta = round(latest.quality_score - previous.quality_score, 2)
        issue_delta = latest.total_issues - first.total_issues
        avg_score = round(sum(scores) / len(scores), 2)

        if len(series) < 2:
            direction = "insufficient_data"
        elif score_delta >= 3.0:
            direction = "improving"
        elif score_delta <= -3.0:
            direction = "degrading"
        else:
            direction = "stable"

        insights = _build_actionable_insights(series, direction, score_delta, recent_delta, issue_delta)

        return {
            "project": project,
            "direction": direction,
            "snapshot_count": len(series),
            "summary": {
                "latest_score": latest.quality_score,
                "baseline_score": first.quality_score,
                "score_delta": score_delta,
                "recent_delta": recent_delta,
                "issue_delta": issue_delta,
                "average_score": avg_score,
                "min_score": min(scores),
                "max_score": max(scores),
            },
            "series": [s.to_dict() for s in series],
            "insights": insights,
        }


def _build_actionable_insights(
    series: list[QualitySnapshot],
    direction: str,
    score_delta: float,
    recent_delta: float,
    issue_delta: int,
) -> list[dict[str, str]]:
    insights: list[dict[str, str]] = []
    latest = series[-1]

    if direction == "improving":
        insights.append(
            {
                "kind": "improvement",
                "severity": "info",
                "message": f"Code quality improved by +{score_delta} points (issue delta: {issue_delta}).",
                "recommendation": "Keep enforcing current checks in pre-commit or CI to sustain gains.",
            }
        )
    elif direction == "degrading":
        insights.append(
            {
                "kind": "regression",
                "severity": "warning",
                "message": f"Code quality declined by {score_delta} points across recent runs.",
                "recommendation": "Review newly introduced errors/warnings and add targeted unit tests.",
            }
        )
    elif len(series) >= 2:
        insights.append(
            {
                "kind": "steady_state",
                "severity": "info",
                "message": f"Code quality remained stable (latest score: {latest.quality_score}).",
                "recommendation": "Target remaining warnings or suggestions to push quality higher.",
            }
        )

    if len(series) >= 2 and recent_delta <= -10.0:
        insights.append(
            {
                "kind": "recent_spike",
                "severity": "error",
                "message": f"Sharp drop of {recent_delta} points in the latest run.",
                "recommendation": "Inspect the most recent change before merging.",
            }
        )

    if len(series) >= 3 and all(s.error_count > 0 for s in series[-3:]):
        insights.append(
            {
                "kind": "persistent_errors",
                "severity": "error",
                "message": f"Errors persisted across the last 3 runs (latest: {latest.error_count} error(s)).",
                "recommendation": "Prioritize resolving blocking syntax or security errors first.",
            }
        )

    if latest.suggestion_count >= 3:
        insights.append(
            {
                "kind": "maintainability_backlog",
                "severity": "info",
                "message": f"{latest.suggestion_count} code-quality suggestions open in the latest snapshot.",
                "recommendation": "Add missing type hints, docstrings, or split long functions.",
            }
        )

    return insights
