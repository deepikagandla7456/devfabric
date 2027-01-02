"""Tests for team/workspace management store and API."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.workspaces import WorkspaceStore
from backend.workspaces_api import create_workspaces_router


def test_workspace_lifecycle_members_and_settings() -> None:
    store = WorkspaceStore(max_workspaces=20)
    app = FastAPI()
    app.include_router(create_workspaces_router(store=store))
    client = TestClient(app)

    res = client.post(
        "/api/workspaces",
        json={"name": "Platform Team", "owner_id": "alice", "owner_name": "Alice"},
    )
    assert res.status_code == 201
    wid = res.json()["workspace_id"]
    assert res.json()["member_count"] == 1

    add = client.post(
        f"/api/workspaces/{wid}/members",
        json={"user_id": "bob", "display_name": "Bob", "role": "admin"},
    )
    assert add.status_code == 200
    assert add.json()["role"] == "admin"

    listed = client.get("/api/workspaces?member_id=bob")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1

    settings = client.patch(
        f"/api/workspaces/{wid}/settings",
        json={"default_language": "typescript", "disabled_rules": ["console-log"], "fail_on": "warning"},
    )
    assert settings.status_code == 200
    assert settings.json()["fail_on"] == "warning"

    # Owner cannot be removed.
    assert client.delete(f"/api/workspaces/{wid}/members/alice").status_code == 422
    assert client.delete(f"/api/workspaces/{wid}/members/bob").status_code == 200
    assert client.delete(f"/api/workspaces/{wid}").status_code == 200
    assert client.get(f"/api/workspaces/{wid}").status_code == 404
