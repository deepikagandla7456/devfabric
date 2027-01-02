"""HTTP endpoint for semantic code understanding."""

from __future__ import annotations

from typing import Any, Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer.semantic import (
    BusinessRuleType,
    IntentKind,
    SemanticReport,
    SideEffectKind,
    analyze_semantics,
)

Language = Literal["python", "javascript", "typescript", "java", "cpp", "go"]


class SemanticRequest(BaseModel):
    code: str = Field(..., description="Source code to analyze semantically")
    language: Language = Field("python", description="Source language")
    context: str = Field("", description="Optional domain or business context hint")

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class DomainTagModel(BaseModel):
    domain: str
    confidence: float
    signals: list[str]


class BusinessRuleModel(BaseModel):
    rule_type: BusinessRuleType
    line: int
    expression: str
    description: str
    symbol: str = ""


class SideEffectModel(BaseModel):
    kind: SideEffectKind
    line: int
    target: str
    description: str


class SymbolSemanticsModel(BaseModel):
    name: str
    kind: Literal["function", "method", "class"]
    line: int
    intent: IntentKind
    summary: str
    inputs: list[str]
    returns: str
    calls: list[str]
    is_pure: bool


class SemanticPatternModel(BaseModel):
    pattern_id: str
    name: str
    category: Literal["architectural", "domain", "reliability", "security"]
    line: Optional[int] = None
    description: str
    evidence: list[str]


class SemanticResponse(BaseModel):
    language: str
    primary_intent: IntentKind
    summary: str
    domains: list[DomainTagModel]
    entities: list[str]
    symbols: list[SymbolSemanticsModel]
    business_rules: list[BusinessRuleModel]
    side_effects: list[SideEffectModel]
    patterns: list[SemanticPatternModel]
    purity_ratio: float
    metadata: dict[str, Any]


def _to_response(report: SemanticReport) -> SemanticResponse:
    return SemanticResponse(
        language=report.language,
        primary_intent=report.primary_intent,
        summary=report.summary,
        domains=[
            DomainTagModel(domain=d.domain, confidence=d.confidence, signals=list(d.signals))
            for d in report.domains
        ],
        entities=list(report.entities),
        symbols=[
            SymbolSemanticsModel(
                name=s.name,
                kind=s.kind,
                line=s.line,
                intent=s.intent,
                summary=s.summary,
                inputs=list(s.inputs),
                returns=s.returns,
                calls=list(s.calls),
                is_pure=s.is_pure,
            )
            for s in report.symbols
        ],
        business_rules=[
            BusinessRuleModel(
                rule_type=r.rule_type,
                line=r.line,
                expression=r.expression,
                description=r.description,
                symbol=r.symbol,
            )
            for r in report.business_rules
        ],
        side_effects=[
            SideEffectModel(
                kind=e.kind,
                line=e.line,
                target=e.target,
                description=e.description,
            )
            for e in report.side_effects
        ],
        patterns=[
            SemanticPatternModel(
                pattern_id=p.pattern_id,
                name=p.name,
                category=p.category,
                line=p.line,
                description=p.description,
                evidence=list(p.evidence),
            )
            for p in report.patterns
        ],
        purity_ratio=report.purity_ratio,
        metadata=dict(report.metadata),
    )


def create_semantic_router(
    *,
    max_code_length: int,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the semantic code understanding router with limits and dependencies."""
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/ai/semantic", response_model=SemanticResponse)
    def semantic_endpoint(request: SemanticRequest) -> SemanticResponse:
        """Analyze code intent, domain, business rules, side effects, and patterns."""
        if not request.code.strip():
            raise HTTPException(status_code=422, detail="Code must not be empty.")
        if len(request.code) > max_code_length:
            raise HTTPException(
                status_code=422,
                detail=f"Code exceeds maximum length of {max_code_length} characters.",
            )
        return _to_response(
            analyze_semantics(request.code, request.language, context=request.context)
        )

    return router
