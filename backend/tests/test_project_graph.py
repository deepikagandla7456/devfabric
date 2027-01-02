"""Tests for cross-file project dependency graph analysis."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer.project_graph import ProjectSource, analyze_project_graph
from backend.analyzer.project_graph_api import create_project_graph_router


def test_detects_cycles_entrypoints_and_hotspots() -> None:
    files = [
        ProjectSource("src/main.js", 'import { a } from "./a.js";\n'),
        ProjectSource("src/a.js", 'import { b } from "./b.js";\nexport const a = b;\n'),
        ProjectSource("src/b.js", 'import { a } from "./a.js";\nexport const b = a;\n'),
    ]
    report = analyze_project_graph(files)
    assert report.file_count == 3
    assert report.edge_count == 3
    assert report.entrypoints == ("src/main.js",)
    assert len(report.cycles) == 1
    assert "src/a.js" in report.hotspots


def test_api_project_graph_python_relative_imports() -> None:
    app = FastAPI()
    app.include_router(
        create_project_graph_router(
            normalize_path=lambda p: p.strip().replace("\\", "/"),
            max_files=20,
            max_file_length=50_000,
            max_total_length=200_000,
        )
    )
    client = TestClient(app)

    res = client.post(
        "/api/ai/project-graph",
        json={
            "files": [
                {"path": "pkg/api.py", "content": "from .service import run\n"},
                {"path": "pkg/service.py", "content": "def run(): return 1\n"},
            ]
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["edge_count"] == 1
    assert body["entrypoints"] == ["pkg/api.py"]
    assert body["cycles"] == []
