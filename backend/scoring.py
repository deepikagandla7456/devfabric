"""Custom scoring models for evaluating DevFabric analysis results."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

DEFAULT_GRADE_THRESHOLDS: dict[str, float] = {
    "A": 90.0,
    "B": 80.0,
    "C": 70.0,
    "D": 60.0,
}


@dataclass
class ScoringModel:
    """Configurable scoring model for analysis findings and suggestions."""

    id: str
    name: str
    description: str = ""
    base_score: float = 100.0
    min_score: float = 0.0
    pass_threshold: float = 70.0
    severity_weights: dict[str, float] = field(
        default_factory=lambda: {"error": 25.0, "warning": 10.0, "info": 2.0}
    )
    keyword_penalties: dict[str, float] = field(default_factory=dict)
    suggestion_penalty: float = 2.0
    grade_thresholds: dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_GRADE_THRESHOLDS)
    )
    builtin: bool = False
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "base_score": self.base_score,
            "min_score": self.min_score,
            "pass_threshold": self.pass_threshold,
            "severity_weights": dict(self.severity_weights),
            "keyword_penalties": dict(self.keyword_penalties),
            "suggestion_penalty": self.suggestion_penalty,
            "grade_thresholds": dict(self.grade_thresholds),
            "builtin": self.builtin,
            "created_at": self.created_at,
        }


def _builtin_models() -> list[ScoringModel]:
    return [
        ScoringModel(
            id="balanced",
            name="Balanced Quality",
            description="Standard weighting across errors, warnings, and info findings.",
            base_score=100.0,
            min_score=0.0,
            pass_threshold=70.0,
            severity_weights={"error": 25.0, "warning": 10.0, "info": 2.0},
            suggestion_penalty=2.0,
            builtin=True,
        ),
        ScoringModel(
            id="security-strict",
            name="Security Strict",
            description="Heavy penalties for security-related findings and errors.",
            base_score=100.0,
            min_score=0.0,
            pass_threshold=85.0,
            severity_weights={"error": 40.0, "warning": 15.0, "info": 3.0},
            keyword_penalties={"eval": 20.0, "exec": 20.0, "secret": 25.0, "sql": 20.0},
            suggestion_penalty=3.0,
            builtin=True,
        ),
    ]


class ScoringRegistry:
    """Registry for built-in and user-created custom scoring models."""

    def __init__(self) -> None:
        self._models: dict[str, ScoringModel] = {
            m.id: m for m in _builtin_models()
        }

    def list_models(self) -> list[ScoringModel]:
        return list(self._models.values())

    def get_model(self, model_id: str) -> Optional[ScoringModel]:
        return self._models.get(model_id.strip())

    def create_model(
        self,
        *,
        name: str,
        description: str = "",
        model_id: Optional[str] = None,
        base_score: float = 100.0,
        min_score: float = 0.0,
        pass_threshold: float = 70.0,
        severity_weights: Optional[dict[str, float]] = None,
        keyword_penalties: Optional[dict[str, float]] = None,
        suggestion_penalty: float = 2.0,
    ) -> ScoringModel:
        if min_score > base_score:
            raise ValueError("min_score must be less than or equal to base_score.")

        resolved_id = (model_id or f"model-{uuid.uuid4().hex[:8]}").strip()
        if resolved_id in self._models and self._models[resolved_id].builtin:
            raise ValueError(f"Cannot overwrite built-in scoring model '{resolved_id}'.")

        weights = {
            k.strip().lower(): max(float(v), 0.0)
            for k, v in (severity_weights or {"error": 25.0, "warning": 10.0, "info": 2.0}).items()
        }
        keywords = {
            k.strip().lower(): max(float(v), 0.0)
            for k, v in (keyword_penalties or {}).items()
            if k.strip()
        }

        model = ScoringModel(
            id=resolved_id,
            name=name.strip(),
            description=description.strip(),
            base_score=float(base_score),
            min_score=float(min_score),
            pass_threshold=float(pass_threshold),
            severity_weights=weights,
            keyword_penalties=keywords,
            suggestion_penalty=max(float(suggestion_penalty), 0.0),
            builtin=False,
        )
        self._models[model.id] = model
        return model

    def delete_model(self, model_id: str) -> bool:
        existing = self._models.get(model_id)
        if existing is None:
            return False
        if existing.builtin:
            raise ValueError(f"Cannot delete built-in scoring model '{model_id}'.")
        del self._models[model_id]
        return True

    def evaluate(
        self,
        *,
        model_id: str,
        findings: Optional[list[Any]] = None,
        suggestions: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        model = self.get_model(model_id)
        if model is None:
            raise KeyError(f"Scoring model '{model_id}' not found.")

        score = model.base_score
        breakdown: list[dict[str, Any]] = []

        for item in findings or []:
            sev = (
                item["severity"] if isinstance(item, dict) else getattr(item, "severity", "info")
            ).strip().lower()
            msg = item["message"] if isinstance(item, dict) else getattr(item, "message", "")

            sev_penalty = model.severity_weights.get(sev, 0.0)
            if sev_penalty > 0:
                score -= sev_penalty
                breakdown.append(
                    {"reason": f"severity:{sev}", "message": msg, "penalty": sev_penalty}
                )

            lower_msg = msg.lower()
            for kw, kw_penalty in model.keyword_penalties.items():
                if kw in lower_msg and kw_penalty > 0:
                    score -= kw_penalty
                    breakdown.append(
                        {"reason": f"keyword:{kw}", "message": msg, "penalty": kw_penalty}
                    )

        suggestion_count = len(suggestions or [])
        if suggestion_count > 0 and model.suggestion_penalty > 0:
            total_sugg_penalty = suggestion_count * model.suggestion_penalty
            score -= total_sugg_penalty
            breakdown.append(
                {
                    "reason": "suggestions",
                    "message": f"{suggestion_count} quality suggestion(s)",
                    "penalty": total_sugg_penalty,
                }
            )

        final_score = round(max(model.min_score, min(model.base_score, score)), 2)
        grade = _compute_grade(final_score, model.grade_thresholds)
        passed = final_score >= model.pass_threshold

        return {
            "model_id": model.id,
            "model_name": model.name,
            "score": final_score,
            "max_score": model.base_score,
            "grade": grade,
            "passed": passed,
            "pass_threshold": model.pass_threshold,
            "breakdown": breakdown,
        }


def _compute_grade(score: float, thresholds: dict[str, float]) -> str:
    for grade, cutoff in sorted(thresholds.items(), key=lambda kv: -kv[1]):
        if score >= cutoff:
            return grade
    return "F"
