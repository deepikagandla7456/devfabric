"""HTTP endpoint for cross-file project dependency graph analysis."""

from __future__ import annotations

from typing import Any, Callable, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field

from backend.analyzer.project_graph import ProjectSource, analyze_project_graph


class GraphFileInput(BaseModel):
    path: str = Field(..., min_length=1)
    content: str


class ProjectGraphRequest(BaseModel):
    files: list[GraphFileInput] = Field(..., min_length=1)


def create_project_graph_router(
    *,
    normalize_path: Callable[[str], str],
    max_files: int,
    max_file_length: int,
    max_total_length: int,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    router = APIRouter(dependencies=list(dependencies))

    @router.post("/api/ai/project-graph")
    def project_graph_endpoint(request: ProjectGraphRequest) -> dict[str, Any]:
        if len(request.files) > max_files:
            raise HTTPException(status_code=422, detail=f"At most {max_files} files allowed.")
        sources: list[ProjectSource] = []
        for item in request.files:
            try:
                path = normalize_path(item.path)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            if len(item.content) > max_file_length:
                raise HTTPException(status_code=422, detail=f"{path} exceeds {max_file_length} chars.")
            sources.append(ProjectSource(path=path, content=item.content))
        if len({s.path for s in sources}) != len(sources):
            raise HTTPException(status_code=422, detail="File paths must be unique.")
        if sum(len(s.content) for s in sources) > max_total_length:
            raise HTTPException(status_code=422, detail=f"Total content exceeds {max_total_length} chars.")

        report = analyze_project_graph(sources)
        return {
            "file_count": report.file_count,
            "edge_count": report.edge_count,
            "cycles": [list(c) for c in report.cycles],
            "entrypoints": list(report.entrypoints),
            "hotspots": list(report.hotspots),
            "nodes": [
                {
                    "path": n.path,
                    "language": n.language,
                    "lines": n.lines,
                    "fan_in": n.fan_in,
                    "fan_out": n.fan_out,
                    "imports": list(n.imports),
                    "imported_by": list(n.imported_by),
                    "unresolved_imports": list(n.unresolved_imports),
                    "is_entrypoint": n.is_entrypoint,
                }
                for n in report.nodes
            ],
            "summary": report.summary,
        }

    return router
