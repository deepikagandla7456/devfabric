"""REST and WebSocket endpoints for real-time collaborative code review."""

from __future__ import annotations

import asyncio
from typing import Any, Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.analyzer.collab_review import (
    AnnotationKind,
    ReviewEvent,
    ReviewSessionManager,
    ReviewStatus,
    default_review_manager,
    serialize_annotation,
    serialize_participant,
    serialize_session,
)

Language = Literal["python", "javascript", "typescript", "java", "cpp", "go"]


class CreateReviewRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    code: str = Field(..., description="Shared code snapshot to review")
    language: Language = Field("python", description="Source language")
    created_by: str = Field("anonymous", max_length=100)
    auto_analyze: bool = Field(
        True, description="Seed initial annotations from DevFabric's local analyzer"
    )

    @field_validator("language", mode="before")
    @classmethod
    def normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class JoinReviewRequest(BaseModel):
    reviewer_id: str = Field(..., min_length=1, max_length=100)
    display_name: str = Field("", max_length=100)


class AddAnnotationRequest(BaseModel):
    author_id: str = Field(..., min_length=1, max_length=100)
    author_name: str = Field("", max_length=100)
    body: str = Field(..., min_length=1, max_length=4000)
    line: Optional[int] = Field(None, ge=1)
    kind: AnnotationKind = "comment"


class AddReplyRequest(BaseModel):
    author_id: str = Field(..., min_length=1, max_length=100)
    author_name: str = Field("", max_length=100)
    body: str = Field(..., min_length=1, max_length=4000)


class ResolveAnnotationRequest(BaseModel):
    reviewer_id: str = Field(..., min_length=1, max_length=100)
    resolved: bool = True


class UpdateStatusRequest(BaseModel):
    reviewer_id: str = Field(..., min_length=1, max_length=100)
    status: ReviewStatus


class _ConnectionHub:
    """Tracks live WebSocket connections per review session."""

    def __init__(self) -> None:
        self._connections: dict[str, list[WebSocket]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, session_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections.setdefault(session_id, []).append(websocket)

    async def disconnect(self, session_id: str, websocket: WebSocket) -> None:
        async with self._lock:
            sockets = self._connections.get(session_id)
            if not sockets:
                return
            if websocket in sockets:
                sockets.remove(websocket)
            if not sockets:
                self._connections.pop(session_id, None)

    async def broadcast(self, session_id: str, event: ReviewEvent) -> None:
        async with self._lock:
            sockets = list(self._connections.get(session_id, ()))
        if not sockets:
            return
        payload = event.to_dict()
        stale: list[WebSocket] = []
        for ws in sockets:
            try:
                await ws.send_json(payload)
            except Exception:
                stale.append(ws)
        for ws in stale:
            await self.disconnect(session_id, ws)


def create_collab_review_router(
    *,
    max_code_length: int,
    manager: ReviewSessionManager = default_review_manager,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build REST + WebSocket router for real-time collaborative code review."""
    router = APIRouter()
    hub = _ConnectionHub()
    deps = list(dependencies)

    @router.post("/api/reviews", dependencies=deps, status_code=201)
    async def create_review(request: CreateReviewRequest) -> dict[str, Any]:
        if not request.code.strip():
            raise HTTPException(status_code=422, detail="Code must not be empty.")
        if len(request.code) > max_code_length:
            raise HTTPException(
                status_code=422,
                detail=f"Code exceeds the maximum of {max_code_length} characters.",
            )
        try:
            session = manager.create_session(
                title=request.title,
                code=request.code,
                language=request.language,
                created_by=request.created_by,
                auto_analyze=request.auto_analyze,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return serialize_session(session)

    @router.get("/api/reviews", dependencies=deps)
    async def list_reviews() -> dict[str, Any]:
        sessions = manager.list_sessions()
        return {
            "count": len(sessions),
            "sessions": [
                {
                    "session_id": s.session_id,
                    "title": s.title,
                    "language": s.language,
                    "status": s.status,
                    "created_by": s.created_by,
                    "participant_count": len(s.participants),
                    "annotation_count": len(s.annotations),
                    "unresolved_count": sum(1 for a in s.annotations if not a.resolved),
                    "updated_at": s.updated_at,
                }
                for s in sessions
            ],
        }

    @router.get("/api/reviews/{session_id}", dependencies=deps)
    async def get_review(session_id: str) -> dict[str, Any]:
        session = manager.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail=f"Review session '{session_id}' not found.")
        return serialize_session(session)

    @router.delete("/api/reviews/{session_id}", dependencies=deps)
    async def delete_review(session_id: str) -> dict[str, Any]:
        deleted = manager.delete_session(session_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Review session '{session_id}' not found.")
        return {"deleted": True, "session_id": session_id}

    @router.post("/api/reviews/{session_id}/join", dependencies=deps)
    async def join_review(session_id: str, request: JoinReviewRequest) -> dict[str, Any]:
        try:
            participant, event = manager.join_session(
                session_id, request.reviewer_id, request.display_name
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        await hub.broadcast(session_id, event)
        return serialize_participant(participant)

    @router.post("/api/reviews/{session_id}/annotations", dependencies=deps, status_code=201)
    async def add_annotation(session_id: str, request: AddAnnotationRequest) -> dict[str, Any]:
        try:
            annotation, event = manager.add_annotation(
                session_id,
                author_id=request.author_id,
                author_name=request.author_name,
                body=request.body,
                line=request.line,
                kind=request.kind,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        await hub.broadcast(session_id, event)
        return serialize_annotation(annotation)

    @router.post(
        "/api/reviews/{session_id}/annotations/{annotation_id}/replies",
        dependencies=deps,
        status_code=201,
    )
    async def add_reply(
        session_id: str, annotation_id: str, request: AddReplyRequest
    ) -> dict[str, Any]:
        try:
            reply, event = manager.add_reply(
                session_id,
                annotation_id,
                author_id=request.author_id,
                author_name=request.author_name,
                body=request.body,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        await hub.broadcast(session_id, event)
        return {
            "reply_id": reply.reply_id,
            "author_id": reply.author_id,
            "author_name": reply.author_name,
            "body": reply.body,
            "created_at": reply.created_at,
        }

    @router.patch(
        "/api/reviews/{session_id}/annotations/{annotation_id}",
        dependencies=deps,
    )
    async def resolve_annotation(
        session_id: str, annotation_id: str, request: ResolveAnnotationRequest
    ) -> dict[str, Any]:
        try:
            annotation, event = manager.set_annotation_resolved(
                session_id,
                annotation_id,
                reviewer_id=request.reviewer_id,
                resolved=request.resolved,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        await hub.broadcast(session_id, event)
        return serialize_annotation(annotation)

    @router.patch("/api/reviews/{session_id}/status", dependencies=deps)
    async def update_status(session_id: str, request: UpdateStatusRequest) -> dict[str, Any]:
        try:
            session, event = manager.set_status(
                session_id, status=request.status, reviewer_id=request.reviewer_id
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        await hub.broadcast(session_id, event)
        return {"session_id": session.session_id, "status": session.status, "updated_at": session.updated_at}

    @router.websocket("/api/reviews/ws/{session_id}")
    async def review_websocket(
        websocket: WebSocket,
        session_id: str,
        reviewer_id: str = Query(..., min_length=1, max_length=100),
        display_name: str = Query("", max_length=100),
    ) -> None:
        session = manager.get_session(session_id)
        if session is None:
            await websocket.close(code=4404, reason="Review session not found.")
            return

        await hub.connect(session_id, websocket)
        participant, join_event = manager.join_session(session_id, reviewer_id, display_name)
        await websocket.send_json(
            {
                "type": "session_snapshot",
                "session_id": session_id,
                "payload": serialize_session(session),
            }
        )
        await hub.broadcast(session_id, join_event)

        try:
            while True:
                data = await websocket.receive_json()
                action = str(data.get("type", "")).strip().lower()
                try:
                    if action == "annotation":
                        _, event = manager.add_annotation(
                            session_id,
                            author_id=reviewer_id,
                            author_name=participant.display_name,
                            body=str(data.get("body", "")),
                            line=data.get("line"),
                            kind=data.get("kind", "comment"),
                        )
                        await hub.broadcast(session_id, event)
                    elif action == "reply":
                        _, event = manager.add_reply(
                            session_id,
                            str(data.get("annotation_id", "")),
                            author_id=reviewer_id,
                            author_name=participant.display_name,
                            body=str(data.get("body", "")),
                        )
                        await hub.broadcast(session_id, event)
                    elif action in ("resolve", "reopen"):
                        _, event = manager.set_annotation_resolved(
                            session_id,
                            str(data.get("annotation_id", "")),
                            reviewer_id=reviewer_id,
                            resolved=(action == "resolve"),
                        )
                        await hub.broadcast(session_id, event)
                    elif action == "cursor":
                        event = manager.update_cursor(
                            session_id, reviewer_id, data.get("line")
                        )
                        await hub.broadcast(session_id, event)
                    elif action == "status":
                        _, event = manager.set_status(
                            session_id,
                            status=data.get("status", "open"),
                            reviewer_id=reviewer_id,
                        )
                        await hub.broadcast(session_id, event)
                    else:
                        await websocket.send_json(
                            {"type": "error", "detail": f"Unsupported message type '{action}'."}
                        )
                except (KeyError, ValueError) as exc:
                    await websocket.send_json({"type": "error", "detail": str(exc)})
        except WebSocketDisconnect:
            pass
        finally:
            await hub.disconnect(session_id, websocket)
            leave_event = manager.leave_session(session_id, reviewer_id)
            if leave_event is not None:
                await hub.broadcast(session_id, leave_event)

    return router
