"""Tests for distributed worker pool, load balancing, failover, and idempotency."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

import app as app_module
from backend.jobs import (
    InMemoryJobStore,
    JobManager,
    JobStatus,
    WorkerPool,
)


def _wait_for_job(manager: JobManager, job_id: str, timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rec = manager.get_job(job_id)
        if rec.is_terminal():
            return rec
        time.sleep(0.01)
    raise AssertionError(f"Job {job_id} did not finish within {timeout}s")


@pytest.fixture()
def isolated_distributed_client(monkeypatch):
    store = InMemoryJobStore(max_jobs=100, ttl_seconds=60)
    pool = WorkerPool(strategy="least_loaded")
    pool.register_worker("worker-a", capacity=2, metadata={"zone": "az-1"})
    pool.register_worker("worker-b", capacity=2, metadata={"zone": "az-2"})
    manager = JobManager(
        store=store,
        max_workers=4,
        timeout_seconds=10,
        execution_mode="background",
        worker_pool=pool,
    )
    monkeypatch.setattr(app_module, "job_store", store)
    monkeypatch.setattr(app_module, "job_manager", manager)
    try:
        yield TestClient(app_module.app), manager, pool
    finally:
        manager.shutdown(wait=True)


def test_worker_pool_least_loaded_and_round_robin():
    ll_pool = WorkerPool(strategy="least_loaded")
    ll_pool.register_worker("w1", capacity=2)
    ll_pool.register_worker("w2", capacity=2)

    a = ll_pool.acquire_worker()
    b = ll_pool.acquire_worker()
    assert a is not None and b is not None
    assert {a.worker_id, b.worker_id} == {"w1", "w2"}
    ll_pool.release_worker(a.worker_id, success=True)
    ll_pool.release_worker(b.worker_id, success=True)

    rr_pool = WorkerPool(strategy="round_robin")
    rr_pool.register_worker("w1", capacity=2)
    rr_pool.register_worker("w2", capacity=2)
    picks = []
    for _ in range(4):
        w = rr_pool.acquire_worker()
        assert w is not None
        picks.append(w.worker_id)
        rr_pool.release_worker(w.worker_id, success=True)
    assert picks == ["w1", "w2", "w1", "w2"]


def test_stale_remote_worker_is_pruned_and_skipped():
    pool = WorkerPool(strategy="round_robin", heartbeat_timeout_seconds=5.0)
    pool.register_worker("remote-1", capacity=2, address="http://worker-1.internal:8001")
    pool.register_worker("remote-2", capacity=2, address="http://worker-2.internal:8001")

    # Simulate stale heartbeat on remote-1
    with pool._lock:
        pool._workers["remote-1"].last_heartbeat -= timedelta(seconds=10)

    chosen = pool.acquire_worker()
    assert chosen is not None
    assert chosen.worker_id == "remote-2"
    pool.release_worker(chosen.worker_id, success=True)

    stats = pool.stats()
    assert stats["total_workers"] == 2
    assert stats["healthy_workers"] == 1


def test_worker_failover_and_retry_on_healthy_node():
    store = InMemoryJobStore(max_jobs=20, ttl_seconds=60)
    pool = WorkerPool(strategy="round_robin")
    pool.register_worker("remote-bad", capacity=1, address="http://bad-worker:9000")
    pool.register_worker("remote-good", capacity=1, address="http://good-worker:9000")

    calls: list[str] = []

    def mock_remote_executor(worker, record, payload):
        calls.append(worker.worker_id)
        if worker.worker_id == "remote-bad":
            raise RuntimeError("simulated node crash")
        return {"analysis": f"processed by {worker.worker_id}", "suggestions": []}

    manager = JobManager(
        store=store,
        max_workers=2,
        timeout_seconds=5,
        execution_mode="background",
        worker_pool=pool,
        max_attempts=2,
        remote_executor=mock_remote_executor,
    )
    try:
        rec = manager.submit("explain", lambda _cb: {})
        final = _wait_for_job(manager, rec.job_id)
        assert final.status == JobStatus.COMPLETED
        assert final.worker_id == "remote-good"
        assert final.attempt == 2
        assert calls == ["remote-bad", "remote-good"]
    finally:
        manager.shutdown(wait=True)


def test_idempotent_job_submission_deduplicates_requests(isolated_distributed_client):
    client, manager, _ = isolated_distributed_client

    r1 = client.post(
        "/api/jobs/analyze",
        headers={"Idempotency-Key": "req-abc-123"},
        json={
            "operation": "explain",
            "code": "def f(x):\n    return x * 2\n",
            "language": "python",
        },
    )
    assert r1.status_code == 202
    job_id = r1.json()["job_id"]

    r2 = client.post(
        "/api/jobs/analyze",
        json={
            "operation": "explain",
            "code": "def f(x):\n    return x * 2\n",
            "language": "python",
            "idempotency_key": "req-abc-123",
        },
    )
    assert r2.status_code == 202
    assert r2.json()["job_id"] == job_id

    final = _wait_for_job(manager, job_id)
    assert final.status == JobStatus.COMPLETED


def test_distributed_worker_management_endpoints(isolated_distributed_client):
    client, _, _ = isolated_distributed_client

    status_resp = client.get("/api/distributed/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["cluster"]["total_workers"] == 2
    assert status_data["cluster"]["total_capacity"] == 4

    reg_resp = client.post(
        "/api/distributed/workers/register",
        json={"worker_id": "worker-c", "capacity": 3, "address": "http://10.0.0.5:8000"},
    )
    assert reg_resp.status_code == 201
    assert reg_resp.json()["worker_id"] == "worker-c"

    hb_resp = client.post(
        "/api/distributed/workers/worker-c/heartbeat",
        json={"healthy": True, "metadata": {"region": "us-east"}},
    )
    assert hb_resp.status_code == 200
    assert hb_resp.json()["metadata"]["region"] == "us-east"

    del_resp = client.delete("/api/distributed/workers/worker-c")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True

    assert client.post("/api/distributed/workers/missing/heartbeat", json={"healthy": True}).status_code == 404
    assert client.delete("/api/distributed/workers/missing").status_code == 404


def test_controlled_concurrent_load_across_workers():
    store = InMemoryJobStore(max_jobs=100, ttl_seconds=60)
    pool = WorkerPool(strategy="least_loaded")
    pool.register_worker("node-1", capacity=2)
    pool.register_worker("node-2", capacity=2)
    pool.register_worker("node-3", capacity=2)

    manager = JobManager(
        store=store,
        max_workers=6,
        timeout_seconds=10,
        execution_mode="background",
        worker_pool=pool,
    )

    peak_active = 0
    active_now = 0
    counter_lock = threading.Lock()

    def simulated_work(report_progress):
        nonlocal peak_active, active_now
        with counter_lock:
            active_now += 1
            peak_active = max(peak_active, active_now)
        try:
            report_progress(50, "analyzing", "Processing")
            time.sleep(0.02)
            return {"ok": True}
        finally:
            with counter_lock:
                active_now -= 1

    try:
        with ThreadPoolExecutor(max_workers=8) as submitters:
            records = list(
                submitters.map(
                    lambda _: manager.submit("explain", simulated_work),
                    range(18),
                )
            )

        finals = [_wait_for_job(manager, rec.job_id, timeout=10.0) for rec in records]
        assert all(f.status == JobStatus.COMPLETED for f in finals)
        assert len({f.worker_id for f in finals}) >= 2
        assert peak_active <= 6

        stats = pool.stats()
        assert stats["active_jobs"] == 0
        total_completed = sum(w["completed_jobs"] for w in stats["workers"])
        assert total_completed == 18
    finally:
        manager.shutdown(wait=True)
