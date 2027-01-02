"""HTTP endpoint that finds code which several repositories have in common."""

from __future__ import annotations

from typing import Callable, Optional, Sequence

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field, field_validator

from backend.similarity import (
    DEFAULT_MIN_TOKENS,
    MatchKind,
    Place,
    SourceFile,
    compare_repositories,
)


class RepositoryFile(BaseModel):
    path: str = Field(..., description="Path in the repository. The extension decides the language")
    content: str = Field(..., description="Source code")


class Repository(BaseModel):
    name: str = Field(..., max_length=200, description="Name that the report uses, for example owner/project")
    url: Optional[str] = Field(None, max_length=500, description="Repeated in the report. It isn't opened")
    license: Optional[str] = Field(None, max_length=100, description="Repeated in the report, for example MIT")
    files: list[RepositoryFile] = Field(..., min_length=1)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("The name must not be empty.")
        return value.strip()


class SimilarityRequest(BaseModel):
    repositories: list[Repository] = Field(..., min_length=2, max_length=20)
    min_tokens: int = Field(DEFAULT_MIN_TOKENS, ge=30, le=1000, description="Shorter matches are left out")


class PlaceReport(BaseModel):
    repository: str
    url: Optional[str] = None
    license: Optional[str] = None
    path: str
    start_line: int
    end_line: int


class MatchReport(BaseModel):
    kind: MatchKind
    similarity: float = Field(..., description="Share of the tokens that are equal, from 0 to 1")
    tokens: int = Field(..., description="Number of equal tokens")
    left: PlaceReport
    right: PlaceReport


class RepositoryPairReport(BaseModel):
    left: str
    right: str
    left_share: float = Field(..., description="Share of the left code that is also in the right repository")
    right_share: float = Field(..., description="Share of the right code that is also in the left repository")
    matches: int


class SkippedFileReport(BaseModel):
    repository: str
    path: str
    reason: str


class SimilarityResponse(BaseModel):
    matches: list[MatchReport] = Field(..., description="Longest matches first")
    total_matches: int = Field(..., description="Can be higher than the number of matches in the list")
    repositories: list[RepositoryPairReport]
    skipped_files: list[SkippedFileReport]


def create_similarity_router(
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

    def read_files(repositories: list[Repository]) -> list[SourceFile]:
        if len({item.name for item in repositories}) != len(repositories):
            raise reject("The names of the repositories must be different.")
        if sum(len(item.files) for item in repositories) > max_files:
            raise reject(f"At most {max_files} files can be compared at once.")
        sources: list[SourceFile] = []
        for repository in repositories:
            for file in repository.files:
                try:
                    path = normalize_path(file.path)
                except ValueError as exc:
                    raise reject(str(exc)) from exc
                if len(file.content) > max_file_length:
                    raise reject(f"{path} exceeds the maximum of {max_file_length} characters.")
                sources.append(SourceFile(repository.name, path, file.content))
        if len({(item.repository, item.path) for item in sources}) != len(sources):
            raise reject("The file paths of a repository must be unique.")
        if sum(len(item.content) for item in sources) > max_total_length:
            raise reject(f"The files exceed the maximum of {max_total_length} characters in total.")
        return sources

    @router.post("/api/ai/similarity", response_model=SimilarityResponse)
    def compare(request: SimilarityRequest) -> SimilarityResponse:
        """Find code that two or more repositories have in common."""
        report = compare_repositories(read_files(request.repositories), request.min_tokens)
        details = {item.name: item for item in request.repositories}

        def place(item: Place) -> PlaceReport:
            repository = details[item.repository]
            return PlaceReport(
                repository=item.repository,
                url=repository.url,
                license=repository.license,
                path=item.path,
                start_line=item.start_line,
                end_line=item.end_line,
            )

        return SimilarityResponse(
            matches=[
                MatchReport(
                    kind=item.kind,
                    similarity=item.similarity,
                    tokens=item.tokens,
                    left=place(item.left),
                    right=place(item.right),
                )
                for item in report.matches
            ],
            total_matches=report.total_matches,
            repositories=[
                RepositoryPairReport(
                    left=item.left,
                    right=item.right,
                    left_share=item.left_share,
                    right_share=item.right_share,
                    matches=item.matches,
                )
                for item in report.repositories
            ],
            skipped_files=[
                SkippedFileReport(repository=item.repository, path=item.path, reason=item.reason)
                for item in report.skipped
            ],
        )

    return router
