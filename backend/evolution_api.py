"""HTTP endpoints for code evolution tracking."""

from __future__ import annotations

from typing import Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException, Query
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer import default_registry
from backend.evolution import EvolutionStore, summarize


class SnapshotRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=100)
    path: str = Field(..., min_length=1, max_length=200, description="Project-relative file path")
    code: str = Field(..., min_length=1)
    language: Literal["python", "javascript", "typescript"] = "python"

    @field_validator("project_id", "path", "code")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Value must not be blank.")
        return value


class Snapshot(BaseModel):
    recorded_at: str
    content_hash: str
    line_count: int
    finding_count: int
    debt_score: int
    debt_per_100_lines: float
    rule_counts: dict[str, int]


class EvolutionResponse(BaseModel):
    project_id: str
    path: str
    snapshots: list[Snapshot]
    trend: Literal["insufficient_data", "improving", "stable", "worsening"]
    debt_score_change: int
    debt_density_change: float
    introduced: dict[str, int]
    resolved: dict[str, int]


def create_evolution_router(
    *,
    max_code_length: int,
    dependencies: Sequence[Depends] = (),
    store: Optional[EvolutionStore] = None,
) -> APIRouter:
    """Build the router. The app passes its own code limit, rate limit and API key check."""
    router = APIRouter(prefix="/api/evolution", dependencies=list(dependencies))
    active_store = store or EvolutionStore()

    @router.post("/snapshots", response_model=Snapshot)
    def add_snapshot(request: SnapshotRequest):
        """Analyze a file and add the result to its history."""
        if len(request.code) > max_code_length:
            raise HTTPException(422, f"Code exceeds the maximum of {max_code_length} characters.")
        findings = default_registry.run(request.code, language=request.language)
        # A file that doesn't parse can't be checked, so its score would look falsely low.
        if any(item.rule_id == "python.syntax-error" for item in findings):
            raise HTTPException(422, "Fix the syntax error before recording a snapshot.")
        return active_store.record(request.project_id, request.path, request.code, findings)

    @router.get("", response_model=EvolutionResponse)
    def get_evolution(
        project_id: str = Query(..., min_length=1, max_length=100),
        path: str = Query(..., min_length=1, max_length=200),
    ):
        """Return the history and debt trend of one file."""
        history = active_store.history(project_id, path)
        if not history:
            raise HTTPException(404, "No snapshots recorded for this file.")
        return {"project_id": project_id, "path": path, "snapshots": history, **summarize(history)}

    return router
