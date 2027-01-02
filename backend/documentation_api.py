"""HTTP endpoint that writes documentation from code and comments."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, ConfigDict, Field

from backend.architecture import SourceFile
from backend.documentation import write_documentation


class DocumentationFile(BaseModel):
    path: str = Field(..., description="Path in the project. The extension decides the language")
    content: str = Field(..., description="Source code, or the content of a project file such as package.json")


class DocumentationRequest(BaseModel):
    name: str = Field("Project", min_length=1, max_length=100, description="Name of the project for the headings")
    files: list[DocumentationFile] = Field(..., min_length=1)


class _Report(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class DocumentReport(_Report):
    path: str = Field(..., description="Suggested file name")
    title: str
    content: str = Field(..., description="Markdown")


class GapReport(_Report):
    path: str
    line: int
    kind: Literal["function", "class", "method", "type", "constant"]
    name: str


class SkippedFileReport(_Report):
    path: str
    reason: str


class DocumentationResponse(_Report):
    documents: list[DocumentReport]
    gaps: list[GapReport] = Field(..., description="Public code without a description")
    total: int = Field(..., description="Number of public functions, classes, methods, types and constants")
    documented: int = Field(..., description="How many of them have a description")
    skipped: list[SkippedFileReport]


def create_documentation_router(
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

    def read_files(files: list[DocumentationFile]) -> list[SourceFile]:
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

    @router.post("/api/ai/documentation", response_model=DocumentationResponse)
    def documentation(request: DocumentationRequest) -> DocumentationResponse:
        """Write an API reference, an architecture page and a user guide."""
        report = write_documentation(read_files(request.files), request.name)
        return DocumentationResponse.model_validate(report)

    return router
