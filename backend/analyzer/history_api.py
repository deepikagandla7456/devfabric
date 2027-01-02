"""HTTP endpoints for searching, filtering, and managing analysis history."""

from __future__ import annotations

from typing import Any, Optional, Sequence

from fastapi import APIRouter, HTTPException, Query
from fastapi.params import Depends
from pydantic import BaseModel, Field

from backend.analyzer.history import (
    HistoryEntry,
    HistoryStore,
    Operation,
    default_history_store,
)


class RecordHistoryRequest(BaseModel):
    operation: Operation = "debug"
    language: str = Field("python", max_length=32)
    summary: str = Field(..., min_length=1, max_length=500)
    finding_count: int = Field(0, ge=0)
    error_count: int = Field(0, ge=0)
    warning_count: int = Field(0, ge=0)
    info_count: int = Field(0, ge=0)
    file_path: str = Field("", max_length=250)
    tags: list[str] = Field(default_factory=list)
    code_preview: str = Field("", max_length=500)
    payload: dict[str, Any] = Field(default_factory=dict)


def _serialize(entry: HistoryEntry) -> dict[str, Any]:
    return {
        "entry_id": entry.entry_id,
        "operation": entry.operation,
        "language": entry.language,
        "summary": entry.summary,
        "finding_count": entry.finding_count,
        "error_count": entry.error_count,
        "warning_count": entry.warning_count,
        "info_count": entry.info_count,
        "file_path": entry.file_path,
        "tags": list(entry.tags),
        "code_preview": entry.code_preview,
        "payload": entry.payload,
        "created_at": entry.created_at,
    }


def create_history_router(
    *,
    store: HistoryStore = default_history_store,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/history", status_code=201)
    def record_history(request: RecordHistoryRequest) -> dict[str, Any]:
        try:
            entry = store.record(
                operation=request.operation,
                language=request.language,
                summary=request.summary,
                finding_count=request.finding_count,
                error_count=request.error_count,
                warning_count=request.warning_count,
                info_count=request.info_count,
                file_path=request.file_path,
                tags=request.tags,
                code_preview=request.code_preview,
                payload=request.payload,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _serialize(entry)

    @router.get("/api/history")
    def search_history(
        q: Optional[str] = Query(None, description="Full-text search across summary, file path, code preview, and tags"),
        language: Optional[str] = Query(None),
        operation: Optional[Operation] = Query(None),
        tag: Optional[str] = Query(None),
        min_findings: Optional[int] = Query(None, ge=0),
        has_errors: Optional[bool] = Query(None),
        since: Optional[str] = Query(None, description="ISO-8601 lower bound"),
        until: Optional[str] = Query(None, description="ISO-8601 upper bound"),
        offset: int = Query(0, ge=0),
        limit: int = Query(25, ge=1, le=100),
    ) -> dict[str, Any]:
        items, total = store.search(
            q=q,
            language=language,
            operation=operation,
            tag=tag,
            min_findings=min_findings,
            has_errors=has_errors,
            since=since,
            until=until,
            offset=offset,
            limit=limit,
        )
        return {
            "total": total,
            "count": len(items),
            "offset": offset,
            "limit": limit,
            "entries": [_serialize(e) for e in items],
        }

    @router.get("/api/history/{entry_id}")
    def get_history_entry(entry_id: str) -> dict[str, Any]:
        entry = store.get(entry_id)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"History entry '{entry_id}' not found.")
        return _serialize(entry)

    @router.delete("/api/history/{entry_id}")
    def delete_history_entry(entry_id: str) -> dict[str, Any]:
        if not store.delete(entry_id):
            raise HTTPException(status_code=404, detail=f"History entry '{entry_id}' not found.")
        return {"deleted": True, "entry_id": entry_id}

    @router.delete("/api/history")
    def clear_history() -> dict[str, Any]:
        store.clear()
        return {"cleared": True}

    return router
