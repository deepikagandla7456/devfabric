"""HTTP endpoints for team and workspace management."""

from __future__ import annotations

from typing import Any, Optional, Sequence

from fastapi import APIRouter, HTTPException, Query
from fastapi.params import Depends
from pydantic import BaseModel, Field

from backend.workspaces import (
    MemberRole,
    SeverityThreshold,
    Workspace,
    WorkspaceSettings,
    WorkspaceStore,
    default_workspace_store,
)


class CreateWorkspaceRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    owner_id: str = Field(..., min_length=1, max_length=100)
    owner_name: str = Field("", max_length=100)
    description: str = Field("", max_length=500)


class MemberRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=100)
    display_name: str = Field("", max_length=100)
    role: MemberRole = "member"


class UpdateSettingsRequest(BaseModel):
    default_language: Optional[str] = None
    disabled_rules: Optional[list[str]] = None
    fail_on: Optional[SeverityThreshold] = None
    auto_cache: Optional[bool] = None


def _serialize_workspace(ws: Workspace) -> dict[str, Any]:
    return {
        "workspace_id": ws.workspace_id,
        "name": ws.name,
        "description": ws.description,
        "owner_id": ws.owner_id,
        "member_count": len(ws.members),
        "members": [
            {
                "user_id": m.user_id,
                "display_name": m.display_name,
                "role": m.role,
                "joined_at": m.joined_at,
            }
            for m in ws.members.values()
        ],
        "settings": {
            "default_language": ws.settings.default_language,
            "disabled_rules": list(ws.settings.disabled_rules),
            "fail_on": ws.settings.fail_on,
            "auto_cache": ws.settings.auto_cache,
        },
        "analysis_ids": list(ws.analysis_ids),
        "created_at": ws.created_at,
        "updated_at": ws.updated_at,
    }


def create_workspaces_router(
    *,
    store: WorkspaceStore = default_workspace_store,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/workspaces", status_code=201)
    def create_workspace(request: CreateWorkspaceRequest) -> dict[str, Any]:
        try:
            ws = store.create(
                name=request.name,
                owner_id=request.owner_id,
                owner_name=request.owner_name,
                description=request.description,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _serialize_workspace(ws)

    @router.get("/api/workspaces")
    def list_workspaces(member_id: Optional[str] = Query(None)) -> dict[str, Any]:
        items = store.list(member_id=member_id)
        return {"count": len(items), "workspaces": [_serialize_workspace(ws) for ws in items]}

    @router.get("/api/workspaces/{workspace_id}")
    def get_workspace(workspace_id: str) -> dict[str, Any]:
        ws = store.get(workspace_id)
        if ws is None:
            raise HTTPException(status_code=404, detail=f"Workspace '{workspace_id}' not found.")
        return _serialize_workspace(ws)

    @router.delete("/api/workspaces/{workspace_id}")
    def delete_workspace(workspace_id: str) -> dict[str, Any]:
        if not store.delete(workspace_id):
            raise HTTPException(status_code=404, detail=f"Workspace '{workspace_id}' not found.")
        return {"deleted": True, "workspace_id": workspace_id}

    @router.post("/api/workspaces/{workspace_id}/members")
    def add_or_update_member(workspace_id: str, request: MemberRequest) -> dict[str, Any]:
        try:
            member = store.upsert_member(
                workspace_id,
                user_id=request.user_id,
                display_name=request.display_name,
                role=request.role,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "user_id": member.user_id,
            "display_name": member.display_name,
            "role": member.role,
            "joined_at": member.joined_at,
        }

    @router.delete("/api/workspaces/{workspace_id}/members/{user_id}")
    def remove_member(workspace_id: str, user_id: str) -> dict[str, Any]:
        try:
            removed = store.remove_member(workspace_id, user_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not removed:
            raise HTTPException(status_code=404, detail=f"Member '{user_id}' not found.")
        return {"removed": True, "workspace_id": workspace_id, "user_id": user_id}

    @router.patch("/api/workspaces/{workspace_id}/settings")
    def update_settings(workspace_id: str, request: UpdateSettingsRequest) -> dict[str, Any]:
        try:
            settings: WorkspaceSettings = store.update_settings(
                workspace_id,
                default_language=request.default_language,
                disabled_rules=request.disabled_rules,
                fail_on=request.fail_on,
                auto_cache=request.auto_cache,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {
            "default_language": settings.default_language,
            "disabled_rules": list(settings.disabled_rules),
            "fail_on": settings.fail_on,
            "auto_cache": settings.auto_cache,
        }

    return router
