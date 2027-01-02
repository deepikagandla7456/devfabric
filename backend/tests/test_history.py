"""Tests for analysis history store and search/filter API."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer.history import HistoryStore
from backend.analyzer.history_api import create_history_router


def test_history_search_filter_pagination_and_delete() -> None:
    store = HistoryStore(max_entries=50)
    app = FastAPI()
    app.include_router(create_history_router(store=store))
    client = TestClient(app)

    r1 = client.post(
        "/api/history",
        json={
            "operation": "debug",
            "language": "python",
            "summary": "Found eval injection in auth.py",
            "finding_count": 3,
            "error_count": 1,
            "file_path": "src/auth.py",
            "tags": ["Security"],
        },
    )
    assert r1.status_code == 201
    eid1 = r1.json()["entry_id"]

    r2 = client.post(
        "/api/history",
        json={
            "operation": "explain",
            "language": "typescript",
            "summary": "Explained React hook lifecycle",
            "finding_count": 0,
            "error_count": 0,
            "file_path": "src/App.tsx",
            "tags": ["frontend"],
        },
    )
    assert r2.status_code == 201

    assert client.get("/api/history?q=injection").json()["total"] == 1
    assert client.get("/api/history?language=typescript").json()["total"] == 1
    assert client.get("/api/history?has_errors=true&tag=security").json()["total"] == 1
    assert client.get("/api/history?min_findings=2").json()["total"] == 1
    assert client.get("/api/history?limit=1&offset=0").json()["count"] == 1

    assert client.delete(f"/api/history/{eid1}").status_code == 200
    assert client.get(f"/api/history/{eid1}").status_code == 404
    assert client.delete("/api/history").status_code == 200
    assert client.get("/api/history").json()["total"] == 0
