"""Pydantic schemas and domain models for background analysis jobs."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

MAX_CODE_LENGTH = 50_000


class JobStatus(str, Enum):
    """Lifecycle states for a background analysis job."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class JobError(BaseModel):
    """Structured error payload for failed jobs."""

    code: str = Field(..., description="Machine-readable error code")
    message: str = Field(..., description="Human-readable failure reason")


class JobSubmitRequest(BaseModel):
    """Request payload to enqueue an asynchronous analysis job."""

    operation: Literal["explain", "generate-tests", "debug"] = Field(
        ..., description="Analysis operation to run"
    )
    code: str = Field(..., description="Source code to analyze")
    language: str = Field("python", description="Programming language (python, javascript, typescript)")
    query: str = Field("explain", description="What to do with the code (explain/debug)")
    context: str = Field("", description="Optional project or task context")
    framework: str = Field("pytest", description="Testing framework for generate-tests")
    idempotency_key: Optional[str] = Field(
        None,
        max_length=128,
        description="Optional idempotency key to deduplicate repeated submissions",
    )

    @field_validator("code")
    @classmethod
    def validate_code(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("Source code must not be empty.")
        if len(value) > MAX_CODE_LENGTH:
            raise ValueError(f"Source code exceeds maximum length of {MAX_CODE_LENGTH} characters.")
        return value


class JobRecord(BaseModel):
    """Internal and serialized representation of a tracked analysis job."""

    job_id: str
    operation: Literal["explain", "generate-tests", "debug"]
    status: JobStatus = JobStatus.QUEUED
    progress: int = Field(0, ge=0, le=100)
    stage: str = "queued"
    message: str = "Queued for analysis"
    created_at: datetime
    updated_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    expires_at: datetime
    worker_id: Optional[str] = None
    attempt: int = 1
    idempotency_key: Optional[str] = None
    result: Optional[dict[str, Any]] = None
    error: Optional[JobError] = None

    def is_terminal(self) -> bool:
        return self.status in {JobStatus.COMPLETED, JobStatus.FAILED}


class JobResponse(BaseModel):
    """API response representing a background job's state and result."""

    job_id: str
    operation: Literal["explain", "generate-tests", "debug"]
    status: JobStatus
    progress: int = Field(..., ge=0, le=100)
    stage: str
    message: str
    poll_url: str
    created_at: datetime
    updated_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    expires_at: datetime
    worker_id: Optional[str] = None
    attempt: int = 1
    result: Optional[dict[str, Any]] = None
    error: Optional[JobError] = None

    @classmethod
    def from_record(cls, record: JobRecord) -> "JobResponse":
        return cls(
            job_id=record.job_id,
            operation=record.operation,
            status=record.status,
            progress=record.progress,
            stage=record.stage,
            message=record.message,
            poll_url=f"/api/jobs/{record.job_id}",
            created_at=record.created_at,
            updated_at=record.updated_at,
            started_at=record.started_at,
            completed_at=record.completed_at,
            expires_at=record.expires_at,
            worker_id=record.worker_id,
            attempt=record.attempt,
            result=record.result,
            error=record.error,
        )


class JobListResponse(BaseModel):
    """Paginated/bounded list of tracked background jobs."""

    jobs: list[JobResponse] = Field(default_factory=list)
    count: int
    bounds: dict[str, Any] = Field(default_factory=dict)
