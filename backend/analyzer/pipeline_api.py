"""FastAPI endpoints for saving, listing, running, and deleting analysis pipelines."""

from __future__ import annotations

from typing import Any, Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException, Query
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer.pipeline import (
    AnalysisPipeline,
    PipelineCapacityError,
    PipelineNotFoundError,
    PipelineRunResult,
    PipelineStep,
    PipelineStore,
    PipelineValidationError,
    run_pipeline,
)
from backend.analyzer.registry import AnalysisContext, RuleRegistry
from backend.analyzer.rules import default_registry

Language = Literal["python", "javascript", "typescript", "java", "cpp", "go"]


class PipelineStepPayload(BaseModel):
    """Serialized pipeline step in HTTP requests and responses."""

    id: Optional[str] = Field(None, description="Optional stable step identifier")
    type: str = Field(
        ...,
        description="Step type: select_rules, filter_severity, filter_rules, filter_line_range, or deduplicate",
    )
    name: Optional[str] = Field(None, description="Optional display label for the step")
    enabled: bool = Field(True, description="Whether the step runs during execution")
    config: dict[str, Any] = Field(default_factory=dict, description="Step-specific configuration")


class PipelineSaveRequest(BaseModel):
    """Payload to create or update a saved analysis pipeline."""

    id: Optional[str] = Field(None, description="Optional pipeline ID to update an existing pipeline")
    name: str = Field(..., description="Human-readable pipeline name")
    description: str = Field("", description="Optional description of what the pipeline checks")
    steps: list[PipelineStepPayload] = Field(..., description="Ordered list of analysis and filter steps")


class PipelineResponse(BaseModel):
    """Saved pipeline representation."""

    id: str
    name: str
    description: str = ""
    steps: list[PipelineStepPayload]
    created_at: str
    updated_at: str

    @classmethod
    def from_pipeline(cls, pipeline: AnalysisPipeline) -> PipelineResponse:
        return cls(
            id=pipeline.id,
            name=pipeline.name,
            description=pipeline.description,
            steps=[PipelineStepPayload(**step.to_dict()) for step in pipeline.steps],
            created_at=pipeline.created_at,
            updated_at=pipeline.updated_at,
        )


class PipelineListResponse(BaseModel):
    """List of saved analysis pipelines."""

    pipelines: list[PipelineResponse]
    count: int


class PipelineFindingResponse(BaseModel):
    """Serialized Finding produced by a pipeline step."""

    rule_id: str
    severity: str
    message: str
    line: Optional[int] = None
    suggestion: str = ""


class PipelineStepTraceResponse(BaseModel):
    """Findings snapshot and counts for a single executed step."""

    step_id: str
    step_type: str
    step_name: str
    enabled: bool
    input_count: int
    output_count: int
    findings: list[PipelineFindingResponse]


class PipelineRunRequest(BaseModel):
    """Source code payload to run against a saved pipeline."""

    code: str = Field(..., description="Source code to analyze")
    language: Language = Field("python", description="Programming language of the source code")
    context: str = Field("", description="Optional additional context")

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class AdHocPipelineRunRequest(PipelineRunRequest):
    """Source code plus an inline pipeline definition to run without saving."""

    name: str = Field("Ad-hoc Pipeline", description="Display name for validation")
    steps: list[PipelineStepPayload] = Field(..., description="Ordered list of pipeline steps")


class PipelineRunResponse(BaseModel):
    """Result of executing an analysis pipeline."""

    pipeline_id: Optional[str] = None
    pipeline_name: str
    language: str
    rules_checked: int
    count: int
    findings: list[PipelineFindingResponse]
    steps: list[PipelineStepTraceResponse]


class RuleMetadataResponse(BaseModel):
    """Metadata for a registered analyzer rule exposed to the builder UI."""

    rule_id: str
    name: str
    description: str
    languages: list[str]
    severity: str
    enabled_by_default: bool


class RuleListResponse(BaseModel):
    """Available rules from the RuleRegistry."""

    rules: list[RuleMetadataResponse]
    count: int


def _to_pipeline(payload: PipelineSaveRequest) -> AnalysisPipeline:
    return AnalysisPipeline(
        id=payload.id or "",
        name=payload.name,
        description=payload.description,
        steps=tuple(
            PipelineStep(
                id=step.id or "",
                type=step.type,  # type: ignore[arg-type]
                name=step.name or "",
                enabled=step.enabled,
                config=dict(step.config),
            )
            for step in payload.steps
        ),
    )


def _format_run_response(
    result: PipelineRunResult,
    *,
    pipeline_id: Optional[str],
    pipeline_name: str,
) -> PipelineRunResponse:
    return PipelineRunResponse(
        pipeline_id=pipeline_id,
        pipeline_name=pipeline_name,
        language=result.language,
        rules_checked=result.rules_checked,
        count=len(result.findings),
        findings=[
            PipelineFindingResponse(
                rule_id=f.rule_id,
                severity=f.severity,
                message=f.message,
                line=f.line,
                suggestion=f.suggestion,
            )
            for f in result.findings
        ],
        steps=[
            PipelineStepTraceResponse(
                step_id=s.step_id,
                step_type=s.step_type,
                step_name=s.step_name,
                enabled=s.enabled,
                input_count=s.input_count,
                output_count=s.output_count,
                findings=[
                    PipelineFindingResponse(
                        rule_id=f.rule_id,
                        severity=f.severity,
                        message=f.message,
                        line=f.line,
                        suggestion=f.suggestion,
                    )
                    for f in s.findings
                ],
            )
            for s in result.step_results
        ],
    )


def _validate_code_input(code: str, max_code_length: int) -> None:
    if not code.strip():
        raise HTTPException(status_code=422, detail="Code must not be empty.")
    if len(code) > max_code_length:
        raise HTTPException(
            status_code=422,
            detail=f"Code exceeds the maximum of {max_code_length} characters.",
        )


def create_pipeline_router(
    *,
    max_code_length: int,
    store: Optional[PipelineStore] = None,
    registry: RuleRegistry = default_registry,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the custom analysis pipelines router."""
    pipeline_store = store if store is not None else PipelineStore()
    router = APIRouter(dependencies=list(dependencies))

    @router.get("/api/ai/pipelines/rules", response_model=RuleListResponse)
    def list_pipeline_rules(
        language: Optional[str] = Query(None, description="Optional language filter"),
    ) -> RuleListResponse:
        rules = registry.list_rules(language=language, include_disabled=True)
        return RuleListResponse(
            rules=[
                RuleMetadataResponse(
                    rule_id=rule.rule_id,
                    name=rule.name,
                    description=rule.description,
                    languages=sorted(rule.languages),
                    severity=rule.severity,
                    enabled_by_default=rule.enabled_by_default,
                )
                for rule in rules
            ],
            count=len(rules),
        )

    @router.get("/api/ai/pipelines", response_model=PipelineListResponse)
    def list_pipelines() -> PipelineListResponse:
        saved = pipeline_store.list()
        return PipelineListResponse(
            pipelines=[PipelineResponse.from_pipeline(p) for p in saved],
            count=len(saved),
        )

    @router.post("/api/ai/pipelines", response_model=PipelineResponse, status_code=201)
    def save_pipeline(request: PipelineSaveRequest) -> PipelineResponse:
        pipeline = _to_pipeline(request)
        try:
            stored = pipeline_store.save(pipeline, registry=registry)
        except PipelineValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.errors) from exc
        except PipelineCapacityError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        return PipelineResponse.from_pipeline(stored)

    @router.post("/api/ai/pipelines/run", response_model=PipelineRunResponse)
    def run_adhoc_pipeline(request: AdHocPipelineRunRequest) -> PipelineRunResponse:
        _validate_code_input(request.code, max_code_length)
        pipeline = AnalysisPipeline(
            name=request.name or "Ad-hoc Pipeline",
            steps=tuple(
                PipelineStep(
                    id=step.id or "",
                    type=step.type,  # type: ignore[arg-type]
                    name=step.name or "",
                    enabled=step.enabled,
                    config=dict(step.config),
                )
                for step in request.steps
            ),
        )
        ctx = AnalysisContext.from_code(request.code, language=request.language, context=request.context)
        try:
            result = run_pipeline(pipeline, ctx, registry=registry)
        except PipelineValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.errors) from exc
        return _format_run_response(result, pipeline_id=None, pipeline_name=pipeline.name)

    @router.get("/api/ai/pipelines/{pipeline_id}", response_model=PipelineResponse)
    def get_pipeline(pipeline_id: str) -> PipelineResponse:
        try:
            pipeline = pipeline_store.get(pipeline_id)
        except PipelineNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return PipelineResponse.from_pipeline(pipeline)

    @router.post("/api/ai/pipelines/{pipeline_id}/run", response_model=PipelineRunResponse)
    def run_saved_pipeline(pipeline_id: str, request: PipelineRunRequest) -> PipelineRunResponse:
        _validate_code_input(request.code, max_code_length)
        try:
            pipeline = pipeline_store.get(pipeline_id)
        except PipelineNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        ctx = AnalysisContext.from_code(request.code, language=request.language, context=request.context)
        try:
            result = run_pipeline(pipeline, ctx, registry=registry)
        except PipelineValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.errors) from exc
        return _format_run_response(result, pipeline_id=pipeline.id, pipeline_name=pipeline.name)

    @router.delete("/api/ai/pipelines/{pipeline_id}")
    def delete_pipeline(pipeline_id: str) -> dict[str, Any]:
        if not pipeline_store.delete(pipeline_id):
            raise HTTPException(status_code=404, detail=f"Pipeline {pipeline_id!r} not found.")
        return {"deleted": True, "pipeline_id": pipeline_id}

    return router
