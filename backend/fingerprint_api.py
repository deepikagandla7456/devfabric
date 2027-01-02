"""HTTP endpoints for code fingerprinting and duplicate detection."""

from __future__ import annotations

from typing import Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.fingerprint import (
    DEFAULT_SIMILARITY_THRESHOLD,
    FingerprintRegistry,
)


class FingerprintRequest(BaseModel):
    """Request payload for checking a snippet's fingerprint."""

    code: str = Field(..., description="Source code to fingerprint")
    language: str = Field("python", description="Programming language of the snippet")
    label: str = Field("", max_length=120, description="Optional label or filename")
    similarity_threshold: float = Field(
        DEFAULT_SIMILARITY_THRESHOLD,
        gt=0.0,
        le=1.0,
        description="Jaccard similarity threshold in (0.0, 1.0] for near-duplicates",
    )

    @field_validator("language")
    @classmethod
    def normalize_language(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized:
            raise ValueError("Language must not be empty.")
        return normalized


class FingerprintResponse(BaseModel):
    """Fingerprint and duplicate-detection verdict for a submission."""

    submission_id: str
    fingerprint: str
    language: str
    is_duplicate: bool
    is_near_duplicate: bool
    similarity: float
    matched_id: Optional[str] = None
    matched_label: str = ""
    occurrences: int


def create_fingerprint_router(
    *,
    max_code_length: int,
    registry: Optional[FingerprintRegistry] = None,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the fingerprinting router using the app's limits and auth dependencies."""
    store = registry if registry is not None else FingerprintRegistry()
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/ai/fingerprint", response_model=FingerprintResponse)
    def fingerprint_code(request: FingerprintRequest) -> FingerprintResponse:
        """Compute a normalized fingerprint and flag exact or near-duplicate code."""
        if not request.code or not request.code.strip():
            raise HTTPException(status_code=422, detail="Source code must not be empty.")
        if len(request.code) > max_code_length:
            raise HTTPException(
                status_code=422,
                detail=f"Source code exceeds maximum length of {max_code_length} characters.",
            )

        result = store.check_and_register(
            request.code,
            request.language,
            label=request.label.strip(),
            similarity_threshold=request.similarity_threshold,
        )
        return FingerprintResponse(
            submission_id=result.submission_id,
            fingerprint=result.fingerprint,
            language=result.language,
            is_duplicate=result.is_duplicate,
            is_near_duplicate=result.is_near_duplicate,
            similarity=result.similarity,
            matched_id=result.matched_id,
            matched_label=result.matched_label,
            occurrences=result.occurrences,
        )

    @router.get("/api/ai/fingerprints")
    def list_fingerprints() -> dict[str, object]:
        """List metadata for tracked code fingerprints (without raw source)."""
        entries = store.list_entries()
        return {"count": len(entries), "entries": entries}

    @router.delete("/api/ai/fingerprints")
    def clear_fingerprints() -> dict[str, int]:
        """Clear all stored fingerprints from the in-memory registry."""
        return {"cleared": store.clear()}

    return router
