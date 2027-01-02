"""HTTP endpoint that finds the connections between the languages of a project."""

from __future__ import annotations

from typing import Callable, Literal, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, ConfigDict, Field

from backend.cross_language import (
    ConnectionKind,
    SourceFile,
    Status,
    analyze_cross_language,
)


class CrossLanguageFile(BaseModel):
    path: str = Field(..., description="Path in the project. The extension decides the language")
    content: str = Field(..., description="Source code, or the content of a data file")


class CrossLanguageRequest(BaseModel):
    files: list[CrossLanguageFile] = Field(..., min_length=1)


class PlaceReport(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    path: str
    line: Optional[int] = Field(None, description="Missing if the whole file is meant")
    language: str


class ConnectionReport(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: ConnectionKind
    status: Status
    detail: str = Field(..., description="The request, the command or the import. … is only known at run time")
    source: PlaceReport
    target: Optional[PlaceReport] = None
    message: Optional[str] = None


class SharedNameReport(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: Literal["file", "environment"]
    name: str
    uses: list[PlaceReport]


class SkippedFileReport(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    path: str
    reason: str


class CrossLanguageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    languages: dict[str, int] = Field(..., description="Number of parsed files of every language")
    connections: list[ConnectionReport] = Field(..., description="Problems first")
    total_connections: int = Field(..., description="Can be higher than the number of connections in the list")
    shared: list[SharedNameReport] = Field(..., description="Data files and environment variables")
    skipped: list[SkippedFileReport]
    complete: bool = Field(..., description="False if there were too many calls or routes to compare all of them")


def create_cross_language_router(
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

    def read_files(files: list[CrossLanguageFile]) -> list[SourceFile]:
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

    @router.post("/api/ai/cross-language", response_model=CrossLanguageResponse)
    def cross_language(request: CrossLanguageRequest) -> CrossLanguageResponse:
        """Find HTTP calls, started programs, imports, files and settings that connect languages."""
        report = analyze_cross_language(read_files(request.files))
        return CrossLanguageResponse.model_validate(report)

    return router
