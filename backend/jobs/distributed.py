"""Distributed worker node registry and load balancing for analysis jobs."""

from __future__ import annotations

import os
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

LoadBalancingStrategy = Literal["least_loaded", "round_robin"]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class WorkerNode(BaseModel):
    """Represents a local or remote analysis worker node."""

    worker_id: str
    address: Optional[str] = None
    capacity: int = Field(2, ge=1)
    active_jobs: int = Field(0, ge=0)
    completed_jobs: int = Field(0, ge=0)
    failed_jobs: int = Field(0, ge=0)
    healthy: bool = True
    last_heartbeat: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def is_remote(self) -> bool:
        return bool(self.address)

    @property
    def available_slots(self) -> int:
        if not self.healthy:
            return 0
        return max(0, self.capacity - self.active_jobs)


class WorkerRegisterRequest(BaseModel):
    """Request payload to register a worker node in the pool."""

    worker_id: str = Field(..., min_length=1, max_length=128)
    capacity: int = Field(2, ge=1, le=64)
    address: Optional[str] = Field(None, max_length=512)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("worker_id")
    @classmethod
    def validate_worker_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("worker_id must not be empty.")
        return cleaned


class WorkerHeartbeatRequest(BaseModel):
    """Heartbeat payload from a worker node."""

    healthy: bool = True
    metadata: Optional[dict[str, Any]] = None


class WorkerPool:
    """Thread-safe worker registry with load balancing and health tracking."""

    def __init__(
        self,
        strategy: Optional[LoadBalancingStrategy] = None,
        heartbeat_timeout_seconds: Optional[float] = None,
    ) -> None:
        raw_strategy = (
            strategy or os.getenv("DEVFABRIC_LB_STRATEGY", "least_loaded")
        ).strip().lower()
        self.strategy: LoadBalancingStrategy = (
            raw_strategy if raw_strategy in {"least_loaded", "round_robin"} else "least_loaded"  # type: ignore[assignment]
        )
        self.heartbeat_timeout_seconds = (
            heartbeat_timeout_seconds
            if heartbeat_timeout_seconds is not None
            else float(os.getenv("DEVFABRIC_WORKER_HEARTBEAT_TIMEOUT", "30"))
        )
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._workers: dict[str, WorkerNode] = {}
        self._rr_cursor = 0

    def register_worker(
        self,
        worker_id: str,
        *,
        capacity: int = 2,
        address: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> WorkerNode:
        """Register or update a worker node and notify waiting dispatchers."""
        now = _utc_now()
        with self._condition:
            existing = self._workers.get(worker_id)
            active = existing.active_jobs if existing else 0
            completed = existing.completed_jobs if existing else 0
            failed = existing.failed_jobs if existing else 0
            node = WorkerNode(
                worker_id=worker_id,
                address=address.rstrip("/") if address else None,
                capacity=max(1, capacity),
                active_jobs=active,
                completed_jobs=completed,
                failed_jobs=failed,
                healthy=True,
                last_heartbeat=now,
                metadata=dict(metadata or {}),
            )
            self._workers[worker_id] = node
            self._condition.notify_all()
            return node.model_copy(deep=True)

    def deregister_worker(self, worker_id: str) -> bool:
        """Remove a worker node from the pool."""
        with self._condition:
            removed = self._workers.pop(worker_id, None) is not None
            self._condition.notify_all()
            return removed

    def heartbeat(
        self,
        worker_id: str,
        *,
        healthy: bool = True,
        metadata: Optional[dict[str, Any]] = None,
    ) -> Optional[WorkerNode]:
        """Record a worker heartbeat and update health status."""
        with self._condition:
            node = self._workers.get(worker_id)
            if node is None:
                return None
            node.last_heartbeat = _utc_now()
            node.healthy = healthy
            if metadata is not None:
                node.metadata = dict(metadata)
            self._condition.notify_all()
            return node.model_copy(deep=True)

    def mark_unhealthy(self, worker_id: str) -> None:
        """Mark a worker unhealthy so the load balancer routes around it."""
        with self._condition:
            node = self._workers.get(worker_id)
            if node is not None:
                node.healthy = False
                self._condition.notify_all()

    def prune_stale_workers(self) -> list[str]:
        """Mark remote workers as unhealthy when their heartbeat has expired."""
        if self.heartbeat_timeout_seconds <= 0:
            return []

        cutoff = _utc_now() - timedelta(seconds=self.heartbeat_timeout_seconds)
        stale: list[str] = []
        with self._lock:
            for node in self._workers.values():
                if node.is_remote and node.healthy and node.last_heartbeat < cutoff:
                    node.healthy = False
                    stale.append(node.worker_id)
        return stale

    def _select_candidate(self, candidates: list[WorkerNode]) -> WorkerNode:
        """Pick a worker according to the configured load-balancing strategy."""
        if self.strategy == "round_robin":
            ordered = sorted(candidates, key=lambda w: w.worker_id)
            chosen = ordered[self._rr_cursor % len(ordered)]
            self._rr_cursor = (self._rr_cursor + 1) % len(ordered)
            return chosen

        # least_loaded: lowest utilization ratio, then active count, then completed count
        return min(
            candidates,
            key=lambda w: (w.active_jobs / w.capacity, w.active_jobs, w.completed_jobs, w.worker_id),
        )

    def acquire_worker(
        self,
        excluded_workers: Optional[set[str]] = None,
        wait_timeout: float = 0.0,
    ) -> Optional[WorkerNode]:
        """Acquire a healthy worker slot, optionally waiting until one is free."""
        excluded = excluded_workers or set()
        deadline = _utc_now() + timedelta(seconds=max(0.0, wait_timeout))

        with self._condition:
            while True:
                self.prune_stale_workers()
                candidates = [
                    node
                    for node in self._workers.values()
                    if node.healthy
                    and node.active_jobs < node.capacity
                    and node.worker_id not in excluded
                ]
                if candidates:
                    chosen = self._select_candidate(candidates)
                    chosen.active_jobs += 1
                    return chosen.model_copy(deep=True)

                if wait_timeout <= 0:
                    return None

                remaining = (deadline - _utc_now()).total_seconds()
                if remaining <= 0:
                    return None
                self._condition.wait(timeout=min(remaining, 0.1))

    def release_worker(self, worker_id: str, *, success: bool) -> None:
        """Release a worker slot and update completion/failure counters."""
        with self._condition:
            node = self._workers.get(worker_id)
            if node is not None:
                node.active_jobs = max(0, node.active_jobs - 1)
                if success:
                    node.completed_jobs += 1
                else:
                    node.failed_jobs += 1
            self._condition.notify_all()

    def total_capacity(self) -> int:
        with self._lock:
            return sum(node.capacity for node in self._workers.values() if node.healthy)

    def stats(self) -> dict[str, Any]:
        """Return a snapshot of cluster worker capacity and load."""
        with self._lock:
            self.prune_stale_workers()
            workers = sorted(self._workers.values(), key=lambda w: w.worker_id)
            healthy_workers = [w for w in workers if w.healthy]
            total_capacity = sum(w.capacity for w in healthy_workers)
            active_jobs = sum(w.active_jobs for w in workers)
            return {
                "strategy": self.strategy,
                "heartbeat_timeout_seconds": self.heartbeat_timeout_seconds,
                "total_workers": len(workers),
                "healthy_workers": len(healthy_workers),
                "total_capacity": total_capacity,
                "active_jobs": active_jobs,
                "available_capacity": max(0, total_capacity - active_jobs),
                "workers": [w.model_dump(mode="json") for w in workers],
            }
