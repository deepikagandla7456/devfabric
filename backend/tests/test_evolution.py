"""Tests for code evolution tracking. They don't depend on app.py."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import evolution
from backend.evolution_api import create_evolution_router

BAD = "def f(a=[]):\n    return eval(a)\n"
GOOD = "def f(a):\n    return a\n"


@pytest.fixture
def client(tmp_path):
    app = FastAPI()
    store = evolution.EvolutionStore(tmp_path / "evolution.db")
    app.include_router(create_evolution_router(max_code_length=1000, store=store))
    return TestClient(app)


def add(client, code, path="a.py"):
    return client.post("/api/evolution/snapshots", json={"project_id": "demo", "path": path, "code": code})


def report(client, path="a.py"):
    return client.get("/api/evolution", params={"project_id": "demo", "path": path})


def test_unknown_file_returns_404(client):
    assert report(client).status_code == 404


def test_single_snapshot_has_no_trend(client):
    assert add(client, BAD).json()["debt_score"] == 8
    assert report(client).json()["trend"] == "insufficient_data"


@pytest.mark.parametrize("first,second,trend", [(BAD, GOOD, "improving"), (GOOD, BAD, "worsening")])
def test_trend(client, first, second, trend):
    add(client, first)
    add(client, second)
    body = report(client).json()
    assert body["trend"] == trend
    changed = body["resolved"] if trend == "improving" else body["introduced"]
    assert changed["python.dangerous-eval-exec"] == 1


def test_unchanged_code_is_not_recorded_twice(client):
    add(client, GOOD)
    add(client, GOOD)
    assert len(report(client).json()["snapshots"]) == 1


def test_files_are_separate(client):
    add(client, GOOD, "a.py")
    assert report(client, "b.py").status_code == 404


def test_history_is_bounded(client, monkeypatch):
    monkeypatch.setattr(evolution, "MAX_SNAPSHOTS_PER_FILE", 2)
    for number in range(4):
        add(client, f"x = {number}\n")
    assert len(report(client).json()["snapshots"]) == 2


@pytest.mark.parametrize("code", ["def (:", "   ", "x" * 1001])
def test_rejects_invalid_code(client, code):
    assert add(client, code).status_code == 422
