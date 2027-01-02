"""HTTP endpoints for A/B testing analysis rule sets."""

from __future__ import annotations

from typing import Any, Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer.ab_testing import (
    ExperimentStatus,
    ExperimentStore,
    ExperimentSummary,
    OutcomeType,
    RuleVariantSpec,
    SampleInput,
    VariantMetrics,
    Winner,
    default_experiment_store,
    summarize_experiment,
)
from backend.analyzer.custom_rules import RuleFormatError

Language = Literal["python", "javascript", "typescript", "java", "cpp", "go"]


class VariantSpecInput(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: str = Field("", max_length=500)
    include_rule_ids: Optional[list[str]] = None
    exclude_rule_ids: list[str] = Field(default_factory=list)
    custom_rules: Optional[dict[str, Any]] = None
    include_builtin: bool = True


class CreateExperimentRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field("", max_length=500)
    variant_a: VariantSpecInput
    variant_b: VariantSpecInput
    traffic_split: float = Field(0.5, ge=0.0, le=1.0, description="Fraction assigned to variant B")


class AssignRequest(BaseModel):
    subject_key: str = Field(..., min_length=1, max_length=200, description="Stable key (user, file, or PR ID)")
    code: str = Field(..., description="Source code to analyze")
    language: Language = Field("python")

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class SampleInputModel(BaseModel):
    sample_id: str = Field(..., min_length=1, max_length=100)
    code: str
    language: Language = "python"

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class CompareRequest(BaseModel):
    samples: list[SampleInputModel] = Field(..., min_length=1, max_length=50)


class OutcomeRequest(BaseModel):
    variant: Literal["A", "B"]
    outcome: OutcomeType
    count: int = Field(1, ge=1, le=1000)


class FindingModel(BaseModel):
    rule_id: str
    severity: str
    message: str
    line: Optional[int] = None
    suggestion: str = ""


class VariantMetricsModel(BaseModel):
    variant_name: str
    exposures: int
    total_findings: int
    errors: int
    warnings: int
    info: int
    avg_findings_per_sample: float
    avg_duration_ms: float
    accepted: int
    dismissed: int
    fixed: int
    acceptance_rate: float
    dismissal_rate: float
    quality_score: float
    rule_counts: dict[str, int]


class ExperimentSummaryResponse(BaseModel):
    experiment_id: str
    name: str
    description: str
    status: ExperimentStatus
    traffic_split: float
    variant_a: VariantMetricsModel
    variant_b: VariantMetricsModel
    winner: Winner
    lift_pct: float
    z_score: float
    confidence: float
    recommendation: str
    created_at: str


def _metrics_to_model(m: VariantMetrics) -> VariantMetricsModel:
    return VariantMetricsModel(
        variant_name=m.variant_name,
        exposures=m.exposures,
        total_findings=m.total_findings,
        errors=m.errors,
        warnings=m.warnings,
        info=m.info,
        avg_findings_per_sample=m.avg_findings_per_sample,
        avg_duration_ms=m.avg_duration_ms,
        accepted=m.accepted,
        dismissed=m.dismissed,
        fixed=m.fixed,
        acceptance_rate=m.acceptance_rate,
        dismissal_rate=m.dismissal_rate,
        quality_score=m.quality_score,
        rule_counts=dict(m.rule_counts),
    )


def _summary_to_response(s: ExperimentSummary) -> ExperimentSummaryResponse:
    return ExperimentSummaryResponse(
        experiment_id=s.experiment_id,
        name=s.name,
        description=s.description,
        status=s.status,
        traffic_split=s.traffic_split,
        variant_a=_metrics_to_model(s.variant_a),
        variant_b=_metrics_to_model(s.variant_b),
        winner=s.winner,
        lift_pct=s.lift_pct,
        z_score=s.z_score,
        confidence=s.confidence,
        recommendation=s.recommendation,
        created_at=s.created_at,
    )


def _to_spec(inp: VariantSpecInput) -> RuleVariantSpec:
    return RuleVariantSpec(
        name=inp.name,
        description=inp.description,
        include_rule_ids=tuple(inp.include_rule_ids) if inp.include_rule_ids is not None else None,
        exclude_rule_ids=tuple(inp.exclude_rule_ids),
        custom_rules=inp.custom_rules,
        include_builtin=inp.include_builtin,
    )


def create_ab_testing_router(
    *,
    max_code_length: int,
    store: ExperimentStore = default_experiment_store,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the A/B testing router with limits and auth/rate-limit dependencies."""
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/ab-tests", response_model=ExperimentSummaryResponse, status_code=201)
    def create_experiment(request: CreateExperimentRequest) -> ExperimentSummaryResponse:
        try:
            exp = store.create(
                name=request.name,
                description=request.description,
                variant_a=_to_spec(request.variant_a),
                variant_b=_to_spec(request.variant_b),
                traffic_split=request.traffic_split,
            )
        except (RuleFormatError, KeyError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _summary_to_response(summarize_experiment(exp))

    @router.get("/api/ab-tests")
    def list_experiments() -> dict[str, Any]:
        items = store.list_all()
        return {
            "count": len(items),
            "experiments": [
                {
                    "experiment_id": e.experiment_id,
                    "name": e.name,
                    "status": e.status,
                    "traffic_split": e.traffic_split,
                    "exposures_a": e.metrics_a.exposures,
                    "exposures_b": e.metrics_b.exposures,
                    "created_at": e.created_at,
                }
                for e in items
            ],
        }

    @router.get("/api/ab-tests/{experiment_id}", response_model=ExperimentSummaryResponse)
    def get_experiment(experiment_id: str) -> ExperimentSummaryResponse:
        exp = store.get(experiment_id)
        if exp is None:
            raise HTTPException(status_code=404, detail=f"Experiment '{experiment_id}' not found.")
        return _summary_to_response(summarize_experiment(exp))

    @router.delete("/api/ab-tests/{experiment_id}")
    def delete_experiment(experiment_id: str) -> dict[str, Any]:
        deleted = store.delete(experiment_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Experiment '{experiment_id}' not found.")
        return {"deleted": True, "experiment_id": experiment_id}

    @router.post("/api/ab-tests/{experiment_id}/assign")
    def assign_and_analyze(experiment_id: str, request: AssignRequest) -> dict[str, Any]:
        if not request.code.strip():
            raise HTTPException(status_code=422, detail="Code must not be empty.")
        if len(request.code) > max_code_length:
            raise HTTPException(
                status_code=422,
                detail=f"Code exceeds the maximum of {max_code_length} characters.",
            )
        try:
            variant_key, variant_name, findings = store.assign_and_run(
                experiment_id,
                subject_key=request.subject_key,
                code=request.code,
                language=request.language,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        return {
            "experiment_id": experiment_id,
            "subject_key": request.subject_key,
            "variant": variant_key,
            "variant_name": variant_name,
            "count": len(findings),
            "findings": [
                FindingModel(
                    rule_id=f.rule_id,
                    severity=f.severity,
                    message=f.message,
                    line=f.line,
                    suggestion=f.suggestion,
                ).model_dump()
                for f in findings
            ],
        }

    @router.post("/api/ab-tests/{experiment_id}/compare")
    def compare_variants(experiment_id: str, request: CompareRequest) -> dict[str, Any]:
        for sample in request.samples:
            if len(sample.code) > max_code_length:
                raise HTTPException(
                    status_code=422,
                    detail=f"Sample '{sample.sample_id}' exceeds {max_code_length} characters.",
                )
        try:
            result = store.compare_samples(
                experiment_id,
                [SampleInput(s.sample_id, s.code, s.language) for s in request.samples],
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        return {
            "experiment_id": result.experiment_id,
            "sample_count": result.sample_count,
            "findings_a": result.findings_a,
            "findings_b": result.findings_b,
            "shared_count": result.shared_count,
            "unique_to_a": [
                FindingModel(
                    rule_id=f.rule_id,
                    severity=f.severity,
                    message=f.message,
                    line=f.line,
                    suggestion=f.suggestion,
                ).model_dump()
                for f in result.unique_to_a
            ],
            "unique_to_b": [
                FindingModel(
                    rule_id=f.rule_id,
                    severity=f.severity,
                    message=f.message,
                    line=f.line,
                    suggestion=f.suggestion,
                ).model_dump()
                for f in result.unique_to_b
            ],
            "avg_duration_ms_a": result.avg_duration_ms_a,
            "avg_duration_ms_b": result.avg_duration_ms_b,
        }

    @router.post(
        "/api/ab-tests/{experiment_id}/outcome",
        response_model=ExperimentSummaryResponse,
    )
    def record_outcome(experiment_id: str, request: OutcomeRequest) -> ExperimentSummaryResponse:
        try:
            summary = store.record_outcome(
                experiment_id,
                variant=request.variant,
                outcome=request.outcome,
                count=request.count,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _summary_to_response(summary)

    return router
