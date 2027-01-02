"""HTTP endpoints for safe automatic refactoring with apply and rollback."""

from __future__ import annotations

from typing import Any, Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer.refactoring import (
    ApplyResult,
    Confidence,
    ConflictResolution,
    ConflictStrategy,
    RefactoringPatch,
    Safety,
    SnapshotStore,
    apply_refactorings,
    default_snapshot_store,
    detect_and_resolve_conflicts,
    propose_refactorings,
    rollback_refactoring,
)

Language = Literal["python", "javascript", "typescript", "java", "cpp", "go"]


class RefactoringPatchModel(BaseModel):
    """Serializable refactoring patch."""

    patch_id: str
    rule_id: str
    title: str
    description: str = ""
    language: str = "python"
    start_line: int = Field(..., ge=1)
    end_line: int = Field(..., ge=1)
    original_text: str
    replacement_text: str
    confidence: Confidence = "high"
    safety: Safety = "safe"


class ConflictRecordModel(BaseModel):
    patch_ids: list[str]
    start_line: int
    end_line: int
    resolution: ConflictResolution
    selected_patch_id: Optional[str] = None
    reason: str


class SkippedPatchModel(BaseModel):
    patch_id: str
    rule_id: str
    reason: str


class SnapshotMetadataModel(BaseModel):
    snapshot_id: str
    language: str
    original_hash: str
    result_hash: str
    applied_patch_ids: list[str]
    created_at: str


class ProposeRefactoringsRequest(BaseModel):
    code: str = Field(..., description="Source code to inspect for automatic refactorings")
    language: Language = Field("python", description="Source language")
    safe_only: bool = Field(False, description="Only return high-safety automatic patches")

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class ProposeRefactoringsResponse(BaseModel):
    language: str
    patches: list[RefactoringPatchModel]
    conflicts: list[ConflictRecordModel]
    count: int


class ApplyRefactoringsRequest(BaseModel):
    code: str = Field(..., description="Source code to refactor")
    language: Language = Field("python", description="Source language")
    patches: Optional[list[RefactoringPatchModel]] = Field(
        None,
        description="Optional explicit patches; if omitted, all safe proposed patches are applied",
    )
    patch_ids: Optional[list[str]] = Field(
        None,
        description="Optional subset of proposed patch IDs to apply when `patches` is omitted",
    )
    safe_only: bool = Field(
        True,
        description="When auto-proposing patches, apply only `safe` patches by default",
    )
    conflict_strategy: ConflictStrategy = Field(
        "highest_confidence",
        description="How to resolve overlapping line-range patches",
    )
    dry_run: bool = Field(False, description="Preview diff without storing a rollback snapshot")

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class ApplyRefactoringsResponse(BaseModel):
    applied: bool
    rolled_back: bool
    rollback_reason: Optional[str] = None
    validation_error: Optional[str] = None
    dry_run: bool
    code: str
    diff: str
    applied_patches: list[RefactoringPatchModel]
    skipped_patches: list[SkippedPatchModel]
    conflicts: list[ConflictRecordModel]
    snapshot: SnapshotMetadataModel


class RollbackRequest(BaseModel):
    snapshot_id: str = Field(..., min_length=1, description="Snapshot ID returned by apply")


class RollbackResponse(BaseModel):
    restored: bool
    snapshot_id: str
    language: str
    code: str
    restored_hash: str


def _patch_to_model(patch: RefactoringPatch) -> RefactoringPatchModel:
    return RefactoringPatchModel(
        patch_id=patch.patch_id,
        rule_id=patch.rule_id,
        title=patch.title,
        description=patch.description,
        language=patch.language,
        start_line=patch.start_line,
        end_line=patch.end_line,
        original_text=patch.original_text,
        replacement_text=patch.replacement_text,
        confidence=patch.confidence,
        safety=patch.safety,
    )


def _model_to_patch(item: RefactoringPatchModel) -> RefactoringPatch:
    return RefactoringPatch(
        patch_id=item.patch_id,
        rule_id=item.rule_id,
        title=item.title,
        description=item.description,
        language=item.language,
        start_line=item.start_line,
        end_line=item.end_line,
        original_text=item.original_text,
        replacement_text=item.replacement_text,
        confidence=item.confidence,
        safety=item.safety,
    )


def _apply_to_response(result: ApplyResult) -> ApplyRefactoringsResponse:
    return ApplyRefactoringsResponse(
        applied=result.applied,
        rolled_back=result.rolled_back,
        rollback_reason=result.rollback_reason,
        validation_error=result.validation_error,
        dry_run=result.dry_run,
        code=result.code,
        diff=result.diff,
        applied_patches=[_patch_to_model(p) for p in result.applied_patches],
        skipped_patches=[
            SkippedPatchModel(patch_id=s.patch_id, rule_id=s.rule_id, reason=s.reason)
            for s in result.skipped_patches
        ],
        conflicts=[
            ConflictRecordModel(
                patch_ids=list(c.patch_ids),
                start_line=c.start_line,
                end_line=c.end_line,
                resolution=c.resolution,
                selected_patch_id=c.selected_patch_id,
                reason=c.reason,
            )
            for c in result.conflicts
        ],
        snapshot=SnapshotMetadataModel(
            snapshot_id=result.snapshot.snapshot_id,
            language=result.snapshot.language,
            original_hash=result.snapshot.original_hash,
            result_hash=result.snapshot.result_hash,
            applied_patch_ids=list(result.snapshot.applied_patch_ids),
            created_at=result.snapshot.created_at,
        ),
    )


def create_refactoring_router(
    *,
    max_code_length: int,
    snapshot_store: SnapshotStore = default_snapshot_store,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the automatic refactoring router with limits and auth/rate-limit dependencies."""
    router = APIRouter(dependencies=list(dependencies))

    def _validate_code_input(code: str) -> None:
        if not code.strip():
            raise HTTPException(status_code=422, detail="Code must not be empty.")
        if len(code) > max_code_length:
            raise HTTPException(
                status_code=422,
                detail=f"Code exceeds the maximum of {max_code_length} characters.",
            )

    @router.post("/api/ai/refactor/propose", response_model=ProposeRefactoringsResponse)
    def propose_endpoint(request: ProposeRefactoringsRequest) -> ProposeRefactoringsResponse:
        """Propose deterministic, line-anchored refactoring patches and report conflicts."""
        _validate_code_input(request.code)
        patches = propose_refactorings(
            request.code, request.language, safe_only=request.safe_only
        )
        _, _, conflicts, _ = detect_and_resolve_conflicts(patches)
        return ProposeRefactoringsResponse(
            language=request.language,
            patches=[_patch_to_model(p) for p in patches],
            conflicts=[
                ConflictRecordModel(
                    patch_ids=list(c.patch_ids),
                    start_line=c.start_line,
                    end_line=c.end_line,
                    resolution=c.resolution,
                    selected_patch_id=c.selected_patch_id,
                    reason=c.reason,
                )
                for c in conflicts
            ],
            count=len(patches),
        )

    @router.post("/api/ai/refactor/apply", response_model=ApplyRefactoringsResponse)
    def apply_endpoint(request: ApplyRefactoringsRequest) -> ApplyRefactoringsResponse:
        """Apply selected or safe refactoring patches with conflict resolution and auto-rollback."""
        _validate_code_input(request.code)

        if request.patches is not None:
            patches = [_model_to_patch(item) for item in request.patches]
        else:
            all_patches = propose_refactorings(
                request.code,
                request.language,
                safe_only=(request.safe_only if request.patch_ids is None else False),
            )
            if request.patch_ids is not None:
                wanted = set(request.patch_ids)
                patches = [p for p in all_patches if p.patch_id in wanted]
            else:
                patches = all_patches

        result = apply_refactorings(
            request.code,
            patches,
            language=request.language,
            conflict_strategy=request.conflict_strategy,
            dry_run=request.dry_run,
            snapshot_store=snapshot_store,
        )
        return _apply_to_response(result)

    @router.post("/api/ai/refactor/rollback", response_model=RollbackResponse)
    def rollback_endpoint(request: RollbackRequest) -> RollbackResponse:
        """Restore original code from a previously captured rollback snapshot."""
        restored = rollback_refactoring(
            request.snapshot_id, snapshot_store=snapshot_store
        )
        if restored is None:
            raise HTTPException(
                status_code=404,
                detail=f"Rollback snapshot '{request.snapshot_id}' not found.",
            )
        return RollbackResponse(
            restored=restored.restored,
            snapshot_id=restored.snapshot_id,
            language=restored.language,
            code=restored.code,
            restored_hash=restored.restored_hash,
        )

    @router.get(
        "/api/ai/refactor/snapshots/{snapshot_id}",
        response_model=SnapshotMetadataModel,
    )
    def get_snapshot_endpoint(snapshot_id: str) -> SnapshotMetadataModel:
        """Inspect metadata for a stored rollback snapshot."""
        snapshot = snapshot_store.get(snapshot_id)
        if snapshot is None:
            raise HTTPException(
                status_code=404,
                detail=f"Rollback snapshot '{snapshot_id}' not found.",
            )
        return SnapshotMetadataModel(
            snapshot_id=snapshot.snapshot_id,
            language=snapshot.language,
            original_hash=snapshot.original_hash,
            result_hash=snapshot.result_hash,
            applied_patch_ids=list(snapshot.applied_patch_ids),
            created_at=snapshot.created_at,
        )

    return router
