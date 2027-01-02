"""Bounded background and distributed job execution and lifecycle manager."""

from __future__ import annotations

import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Literal, Optional

import httpx

from backend.jobs.distributed import WorkerNode, WorkerPool
from backend.jobs.models import JobError, JobRecord, JobStatus
from backend.jobs.store import JobExpiredError, JobNotFoundError, JobStore

ProgressCallback = Callable[[int, str, str], None]
JobRunner = Callable[[ProgressCallback], dict[str, Any]]
RemoteExecutor = Callable[[WorkerNode, JobRecord, Optional[dict[str, Any]]], dict[str, Any]]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _default_remote_executor(
    worker: WorkerNode,
    record: JobRecord,
    request_payload: Optional[dict[str, Any]],
) -> dict[str, Any]:
    """Dispatch a job payload to a remote worker node over HTTP."""
    if not worker.address:
        raise RuntimeError(f"Worker '{worker.worker_id}' has no remote address.")

    response = httpx.post(
        f"{worker.address}/api/jobs/worker-execute",
        json={
            "job_id": record.job_id,
            "operation": record.operation,
            "payload": request_payload or {},
        },
        timeout=30.0,
    )
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("Remote worker returned non-object JSON payload.")
    return data


class JobManager:
    """Coordinates job submission, distributed worker load balancing, and retries."""

    def __init__(
        self,
        store: JobStore,
        max_workers: Optional[int] = None,
        timeout_seconds: Optional[float] = None,
        execution_mode: Optional[str] = None,
        worker_pool: Optional[WorkerPool] = None,
        worker_nodes: Optional[int] = None,
        max_attempts: Optional[int] = None,
        remote_executor: Optional[RemoteExecutor] = None,
    ) -> None:
        self.store = store
        self.max_workers = max_workers if max_workers is not None else int(
            os.getenv("DEVFABRIC_JOB_WORKERS", "2")
        )
        self.timeout_seconds = timeout_seconds if timeout_seconds is not None else float(
            os.getenv("DEVFABRIC_JOB_TIMEOUT_SECONDS", "60")
        )
        self.max_attempts = max(
            1,
            max_attempts if max_attempts is not None else int(os.getenv("DEVFABRIC_JOB_MAX_ATTEMPTS", "1")),
        )
        self._remote_executor = remote_executor or _default_remote_executor

        raw_mode = (execution_mode or os.getenv("DEVFABRIC_JOB_EXECUTION_MODE", "auto")).strip().lower()
        if raw_mode == "auto":
            self.execution_mode = "inline" if os.getenv("VERCEL") else "background"
        elif raw_mode in {"background", "inline"}:
            self.execution_mode = raw_mode
        else:
            self.execution_mode = "background"

        if worker_pool is not None:
            self.worker_pool = worker_pool
        else:
            self.worker_pool = WorkerPool()
            node_count = max(
                1,
                worker_nodes if worker_nodes is not None else int(os.getenv("DEVFABRIC_WORKER_NODES", "1")),
            )
            per_node_capacity = max(1, self.max_workers)
            for idx in range(1, node_count + 1):
                self.worker_pool.register_worker(
                    f"local-worker-{idx}",
                    capacity=per_node_capacity,
                    metadata={"kind": "local"},
                )

        pool_capacity = max(1, self.max_workers, self.worker_pool.total_capacity())
        self._executor = ThreadPoolExecutor(
            max_workers=pool_capacity,
            thread_name_prefix="devfabric-job",
        )
        self._lock = threading.RLock()
        self._cancelled: set[str] = set()
        self._timed_out: set[str] = set()
        self._idempotency_index: dict[str, str] = {}

    def submit(
        self,
        operation: Literal["explain", "generate-tests", "debug"],
        runner: JobRunner,
        *,
        idempotency_key: Optional[str] = None,
        max_attempts: Optional[int] = None,
        request_payload: Optional[dict[str, Any]] = None,
    ) -> JobRecord:
        """Create a queued job (or return an existing one for idempotency_key) and schedule it."""
        cleaned_key = idempotency_key.strip() if idempotency_key else None
        if cleaned_key:
            with self._lock:
                existing_id = self._idempotency_index.get(cleaned_key)
                if existing_id is not None:
                    try:
                        return self.store.get(existing_id)
                    except (JobNotFoundError, JobExpiredError):
                        self._idempotency_index.pop(cleaned_key, None)

        now = _utc_now()
        record = JobRecord(
            job_id=uuid.uuid4().hex,
            operation=operation,
            status=JobStatus.QUEUED,
            progress=0,
            stage="queued",
            message="Queued for analysis",
            created_at=now,
            updated_at=now,
            expires_at=now + timedelta(seconds=self.store.ttl_seconds),
            idempotency_key=cleaned_key,
        )
        created = self.store.create(record)

        if cleaned_key:
            with self._lock:
                self._idempotency_index[cleaned_key] = created.job_id

        attempts = max(1, max_attempts if max_attempts is not None else self.max_attempts)

        if self.execution_mode == "inline":
            self._execute_job(created.job_id, runner, attempts, request_payload)
            try:
                return self.store.get(created.job_id)
            except JobNotFoundError:
                return created

        self._executor.submit(self._execute_job, created.job_id, runner, attempts, request_payload)
        return created

    def _is_aborted(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._cancelled or job_id in self._timed_out

    def _mark_timeout(self, job_id: str) -> None:
        with self._lock:
            if job_id in self._cancelled:
                return
            self._timed_out.add(job_id)

        try:
            current = self.store.get(job_id)
        except Exception:
            return

        if current.is_terminal():
            return

        now = _utc_now()
        current.status = JobStatus.FAILED
        current.progress = 100
        current.stage = "failed"
        current.message = f"Job timed out after {self.timeout_seconds:g}s"
        current.updated_at = now
        current.completed_at = now
        current.error = JobError(
            code="JOB_TIMEOUT",
            message=f"Analysis exceeded the {self.timeout_seconds:g}s execution limit.",
        )
        try:
            self.store.update(current)
        except JobNotFoundError:
            pass

    def _execute_job(
        self,
        job_id: str,
        runner: JobRunner,
        max_attempts: int = 1,
        request_payload: Optional[dict[str, Any]] = None,
    ) -> None:
        if self._is_aborted(job_id):
            return

        timer: Optional[threading.Timer] = None
        if self.timeout_seconds > 0:
            timer = threading.Timer(self.timeout_seconds, self._mark_timeout, args=(job_id,))
            timer.daemon = True
            timer.start()

        tried_workers: set[str] = set()

        def report_progress(progress: int, stage: str, message: str) -> None:
            if self._is_aborted(job_id):
                return
            try:
                latest = self.store.get(job_id)
            except Exception:
                return
            if latest.is_terminal():
                return
            latest.progress = max(0, min(99, progress))
            latest.stage = stage
            latest.message = message
            latest.updated_at = _utc_now()
            try:
                self.store.update(latest)
            except JobNotFoundError:
                pass

        try:
            for attempt in range(1, max_attempts + 1):
                if self._is_aborted(job_id):
                    return

                wait_budget = self.timeout_seconds if self.timeout_seconds > 0 else 5.0
                worker = self.worker_pool.acquire_worker(
                    excluded_workers=tried_workers if attempt > 1 else None,
                    wait_timeout=wait_budget if self.execution_mode == "background" else 0.5,
                )
                if worker is None and attempt > 1:
                    worker = self.worker_pool.acquire_worker(wait_timeout=0.5)

                if worker is None:
                    raise RuntimeError("No healthy worker nodes available to execute job.")

                try:
                    record = self.store.get(job_id)
                except Exception:
                    self.worker_pool.release_worker(worker.worker_id, success=False)
                    return

                now = _utc_now()
                record.status = JobStatus.RUNNING
                record.progress = 10
                record.stage = "starting"
                record.message = f"Assigned to {worker.worker_id} (attempt {attempt}/{max_attempts})"
                record.worker_id = worker.worker_id
                record.attempt = attempt
                record.started_at = record.started_at or now
                record.updated_at = now
                try:
                    self.store.update(record)
                except JobNotFoundError:
                    self.worker_pool.release_worker(worker.worker_id, success=False)
                    return

                success = False
                try:
                    if worker.is_remote:
                        result = self._remote_executor(worker, record, request_payload)
                    else:
                        result = runner(report_progress)

                    if self._is_aborted(job_id):
                        return

                    latest = self.store.get(job_id)
                    if latest.is_terminal():
                        return

                    done_at = _utc_now()
                    latest.status = JobStatus.COMPLETED
                    latest.progress = 100
                    latest.stage = "completed"
                    latest.message = f"Analysis completed on {worker.worker_id}"
                    latest.updated_at = done_at
                    latest.completed_at = done_at
                    latest.result = result
                    latest.error = None
                    self.store.update(latest)
                    success = True
                    return
                except Exception as exc:
                    tried_workers.add(worker.worker_id)
                    if worker.is_remote:
                        self.worker_pool.mark_unhealthy(worker.worker_id)

                    if self._is_aborted(job_id):
                        return

                    if attempt < max_attempts:
                        try:
                            requeued = self.store.get(job_id)
                            if not requeued.is_terminal():
                                requeued.status = JobStatus.QUEUED
                                requeued.stage = "retrying"
                                requeued.message = (
                                    f"Worker {worker.worker_id} failed; retrying "
                                    f"(attempt {attempt + 1}/{max_attempts})"
                                )
                                requeued.updated_at = _utc_now()
                                self.store.update(requeued)
                        except JobNotFoundError:
                            return
                        continue

                    try:
                        latest = self.store.get(job_id)
                    except Exception:
                        return
                    if latest.is_terminal():
                        return
                    fail_at = _utc_now()
                    latest.status = JobStatus.FAILED
                    latest.progress = 100
                    latest.stage = "failed"
                    latest.message = f"Analysis failed: {exc}"
                    latest.updated_at = fail_at
                    latest.completed_at = fail_at
                    latest.error = JobError(code="ANALYSIS_ERROR", message=str(exc))
                    try:
                        self.store.update(latest)
                    except JobNotFoundError:
                        pass
                    return
                finally:
                    self.worker_pool.release_worker(worker.worker_id, success=success)
        except Exception as exc:
            if self._is_aborted(job_id):
                return
            try:
                latest = self.store.get(job_id)
                if not latest.is_terminal():
                    fail_at = _utc_now()
                    latest.status = JobStatus.FAILED
                    latest.progress = 100
                    latest.stage = "failed"
                    latest.message = f"Analysis failed: {exc}"
                    latest.updated_at = fail_at
                    latest.completed_at = fail_at
                    latest.error = JobError(code="ANALYSIS_ERROR", message=str(exc))
                    self.store.update(latest)
            except Exception:
                pass
        finally:
            if timer is not None:
                timer.cancel()
            with self._lock:
                self._cancelled.discard(job_id)
                self._timed_out.discard(job_id)

    def get_job(self, job_id: str) -> JobRecord:
        return self.store.get(job_id)

    def list_jobs(
        self,
        status: Optional[JobStatus] = None,
        limit: int = 20,
    ) -> tuple[list[JobRecord], dict[str, Any]]:
        jobs = self.store.list_jobs(status=status, limit=limit)
        stats = self.store.stats()
        stats["workers"] = self.max_workers
        stats["timeout_seconds"] = self.timeout_seconds
        stats["execution_mode"] = self.execution_mode
        stats["cluster"] = self.worker_pool.stats()
        return jobs, stats

    def cluster_stats(self) -> dict[str, Any]:
        """Return worker pool and job store statistics."""
        return {
            "store": self.store.stats(),
            "cluster": self.worker_pool.stats(),
            "max_attempts": self.max_attempts,
            "execution_mode": self.execution_mode,
        }

    def delete_job(self, job_id: str) -> bool:
        with self._lock:
            self._cancelled.add(job_id)
        return self.store.delete(job_id)

    def shutdown(self, wait: bool = False) -> None:
        self._executor.shutdown(wait=wait)
