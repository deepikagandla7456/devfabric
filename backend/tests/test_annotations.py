"""Tests for analysis result annotations store and REST endpoints."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer.annotations import AnnotationStore
from backend.analyzer.annotations_api import create_annotations_router


def test_annotation_crud_filters_and_replies() -> None:
    store = AnnotationStore(max_entries=50)
    app = FastAPI()
    app.include_router(create_annotations_router(store=store))
    client = TestClient(app)

    created = client.post(
        "/api/annotations",
        json={
            "analysis_id": "run-1",
            "finding_key": "eval-line-4",
            "rule_id": "python.dangerous-eval-exec",
            "line": 4,
            "author": "alice",
            "note": "Track in security sprint.",
            "tags": ["Security", "P0"],
        },
    )
    assert created.status_code == 201
    aid = created.json()["annotation_id"]
    assert created.json()["tags"] == ["p0", "security"]

    filtered = client.get("/api/annotations?analysis_id=run-1&tag=security")
    assert filtered.status_code == 200
    assert filtered.json()["count"] == 1

    updated = client.patch(
        f"/api/annotations/{aid}",
        json={"status": "acknowledged", "severity_override": "error"},
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "acknowledged"
    assert updated.json()["severity_override"] == "error"

    reply = client.post(
        f"/api/annotations/{aid}/replies",
        json={"author": "bob", "body": "On it!"},
    )
    assert reply.status_code == 201

    fetched = client.get(f"/api/annotations/{aid}")
    assert fetched.status_code == 200
    assert len(fetched.json()["replies"]) == 1

    deleted = client.delete(f"/api/annotations/{aid}")
    assert deleted.status_code == 200
    assert client.get(f"/api/annotations/{aid}").status_code == 404
