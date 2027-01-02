"""HTTP endpoint that maps the modules of a project."""

from __future__ import annotations

from typing import Callable, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, ConfigDict, Field

from backend.architecture import SourceFile, map_architecture


class ArchitectureFile(BaseModel):
    path: str = Field(..., description="Path in the project. The extension decides the language")
    content: str = Field(..., description="Source code")


class ArchitectureRequest(BaseModel):
    files: list[ArchitectureFile] = Field(..., min_length=1)


class _Report(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ModuleReport(_Report):
    path: str
    language: str
    folder: str
    lines: int
    layer: int = Field(..., description="0 for modules that import no other module of the project")
    uses: int = Field(..., description="Number of modules that it imports")
    used_by: int = Field(..., description="Number of modules that import it")
    packages: list[str] = Field(..., description="Imported packages that aren't part of the files")


class DependencyReport(_Report):
    source: str
    target: str
    line: int
    type_only: bool = Field(..., description="Only needed to check types. Ignored for layers and cycles")


class CycleReport(_Report):
    modules: list[str]
    path: list[str] = Field(..., description="A shortest way around, with the first module again at the end")


class UnresolvedImportReport(_Report):
    source: str
    line: int
    name: str


class SkippedFileReport(_Report):
    path: str
    reason: str


class ArchitectureResponse(_Report):
    modules: list[ModuleReport]
    dependencies: list[DependencyReport]
    layers: list[list[str]] = Field(..., description="Paths by layer, starting with layer 0")
    cycles: list[CycleReport]
    unresolved: list[UnresolvedImportReport] = Field(..., description="Imports of project files that weren't submitted")
    skipped: list[SkippedFileReport]


def create_architecture_router(
    *,
    normalize_path: Callable[[str], str],
    max_files: int,
    max_file_length: int,
    max_total_length: int,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Build the router. The app passes its own project limits, rate limit and API key check."""
    router = APIRouter(dependencies=list(dependencies))

    def reject(message: str) -> HTTPException:
        return HTTPException(status_code=422, detail=message)

    def read_files(files: list[ArchitectureFile]) -> list[SourceFile]:
        if len(files) > max_files:
            raise reject(f"A project may contain at most {max_files} files.")
        sources: list[SourceFile] = []
        for file in files:
            try:
                path = normalize_path(file.path)
            except ValueError as exc:
                raise reject(str(exc)) from exc
            if len(file.content) > max_file_length:
                raise reject(f"{path} exceeds the maximum of {max_file_length} characters.")
            sources.append(SourceFile(path, file.content))
        if len({item.path for item in sources}) != len(sources):
            raise reject("File paths must be unique.")
        if sum(len(item.content) for item in sources) > max_total_length:
            raise reject(f"The files exceed the maximum of {max_total_length} characters in total.")
        return sources

    @router.post("/api/ai/architecture", response_model=ArchitectureResponse)
    def architecture(request: ArchitectureRequest) -> ArchitectureResponse:
        """Show the modules of a project, their layers and import cycles."""
        report = map_architecture(read_files(request.files))
        return ArchitectureResponse.model_validate(report)

    return router
