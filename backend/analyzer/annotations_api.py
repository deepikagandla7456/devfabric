"""HTTP endpoints for analysis result annotations."""

from __future__ import annotations

from typing import Any, Optional, Sequence

from fastapi import APIRouter, HTTPException, Query
from fastapi.params import Depends
from pydantic import BaseModel, Field

from backend.analyzer.annotations import (
    AnnotationStatus,
    AnnotationStore,
    ResultAnnotation,
    SeverityOverride,
    default_annotation_store,
)


class CreateAnnotationRequest(BaseModel):
    analysis_id: str = Field(..., min_length=1, max_length=128)
    note: str = Field(..., min_length=1, max_length=4000)
    author: str = Field("anonymous", max_length=100)
    finding_key: str = Field("", max_length=200)
    line: Optional[int] = Field(None, ge=1)
    rule_id: str = Field("", max_length=128)
    status: AnnotationStatus = "open"
    severity_override: Optional[SeverityOverride] = None
    tags: list[str] = Field(default_factory=list)


class UpdateAnnotationRequest(BaseModel):
    note: Optional[str] = Field(None, max_length=4000)
    status: Optional[AnnotationStatus] = None
    severity_override: Optional[SeverityOverride] = None
    tags: Optional[list[str]] = None


class ReplyRequest(BaseModel):
    author: str = Field("anonymous", max_length=100)
    body: str = Field(..., min_length=1, max_length=2000)


def _serialize(item: ResultAnnotation) -> dict[str, Any]:
    return {
        "annotation_id": item.annotation_id,
        "analysis_id": item.analysis_id,
        "finding_key": item.finding_key,
        "author": item.author,
        "note": item.note,
        "line": item.line,
        "rule_id": item.rule_id,
        "status": item.status,
        "severity_override": item.severity_override,
        "tags": list(item.tags),
        "replies": [
            {
                "reply_id": r.reply_id,
                "author": r.author,
                "body": r.body,
                "created_at": r.created_at,
            }
            for r in item.replies
        ],
        "created_at": item.created_at,
        "updated_at": item.updated_at,
    }


def create_annotations_router(
    *,
    store: AnnotationStore = default_annotation_store,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the annotations router with shared app dependencies."""
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/annotations", status_code=201)
    def create_annotation(request: CreateAnnotationRequest) -> dict[str, Any]:
        try:
            item = store.create(
                analysis_id=request.analysis_id,
                note=request.note,
                author=request.author,
                finding_key=request.finding_key,
                line=request.line,
                rule_id=request.rule_id,
                status=request.status,
                severity_override=request.severity_override,
                tags=request.tags,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _serialize(item)

    @router.get("/api/annotations")
    def list_annotations(
        analysis_id: Optional[str] = Query(None),
        status: Optional[AnnotationStatus] = Query(None),
        tag: Optional[str] = Query(None),
        rule_id: Optional[str] = Query(None),
    ) -> dict[str, Any]:
        items = store.list(
            analysis_id=analysis_id,
            status=status,
            tag=tag,
            rule_id=rule_id,
        )
        return {"count": len(items), "annotations": [_serialize(i) for i in items]}

    @router.get("/api/annotations/{annotation_id}")
    def get_annotation(annotation_id: str) -> dict[str, Any]:
        item = store.get(annotation_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Annotation '{annotation_id}' not found.")
        return _serialize(item)

    @router.patch("/api/annotations/{annotation_id}")
    def update_annotation(
        annotation_id: str, request: UpdateAnnotationRequest
    ) -> dict[str, Any]:
        try:
            item = store.update(
                annotation_id,
                note=request.note,
                status=request.status,
                severity_override=request.severity_override,
                tags=request.tags,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if item is None:
            raise HTTPException(status_code=404, detail=f"Annotation '{annotation_id}' not found.")
        return _serialize(item)

    @router.post("/api/annotations/{annotation_id}/replies", status_code=201)
    def add_reply(annotation_id: str, request: ReplyRequest) -> dict[str, Any]:
        try:
            reply = store.add_reply(
                annotation_id, author=request.author, body=request.body
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if reply is None:
            raise HTTPException(status_code=404, detail=f"Annotation '{annotation_id}' not found.")
        return {
            "reply_id": reply.reply_id,
            "author": reply.author,
            "body": reply.body,
            "created_at": reply.created_at,
        }

    @router.delete("/api/annotations/{annotation_id}")
    def delete_annotation(annotation_id: str) -> dict[str, Any]:
        if not store.delete(annotation_id):
            raise HTTPException(status_code=404, detail=f"Annotation '{annotation_id}' not found.")
        return {"deleted": True, "annotation_id": annotation_id}

    return router
