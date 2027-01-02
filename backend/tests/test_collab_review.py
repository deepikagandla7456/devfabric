"""Tests for real-time collaborative code review (REST + WebSocket)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.analyzer import ReviewSessionManager
from backend.analyzer.collab_review_api import create_collab_review_router


def _make_client() -> tuple[TestClient, ReviewSessionManager]:
    manager = ReviewSessionManager(max_sessions=20, max_annotations_per_session=50)
    app = FastAPI()
    app.include_router(create_collab_review_router(max_code_length=50_000, manager=manager))
    return TestClient(app), manager


def test_rest_session_annotation_reply_resolve_and_status_flow() -> None:
    client, _ = _make_client()

    create_res = client.post(
        "/api/reviews",
        json={
            "title": "Review token parser",
            "code": "def parse(token):\n    return eval(token)\n",
            "language": "python",
            "created_by": "alice",
            "auto_analyze": True,
        },
    )
    assert create_res.status_code == 201
    session = create_res.json()
    sid = session["session_id"]
    assert session["annotation_count"] >= 1  # auto-seeded analyzer finding
    assert session["annotations"][0]["author_id"] == "devfabric-analyzer"

    listed = client.get("/api/reviews")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1

    join_res = client.post(
        f"/api/reviews/{sid}/join",
        json={"reviewer_id": "bob", "display_name": "Bob"},
    )
    assert join_res.status_code == 200
    assert join_res.json()["display_name"] == "Bob"

    ann_res = client.post(
        f"/api/reviews/{sid}/annotations",
        json={
            "author_id": "bob",
            "author_name": "Bob",
            "line": 2,
            "kind": "issue",
            "body": "Avoid eval on untrusted input.",
        },
    )
    assert ann_res.status_code == 201
    ann_id = ann_res.json()["annotation_id"]

    reply_res = client.post(
        f"/api/reviews/{sid}/annotations/{ann_id}/replies",
        json={"author_id": "alice", "author_name": "Alice", "body": "Good catch, switching to json.loads."},
    )
    assert reply_res.status_code == 201

    resolve_res = client.patch(
        f"/api/reviews/{sid}/annotations/{ann_id}",
        json={"reviewer_id": "alice", "resolved": True},
    )
    assert resolve_res.status_code == 200
    assert resolve_res.json()["resolved"] is True
    assert resolve_res.json()["resolved_by"] == "alice"

    status_res = client.patch(
        f"/api/reviews/{sid}/status",
        json={"reviewer_id": "bob", "status": "approved"},
    )
    assert status_res.status_code == 200
    assert status_res.json()["status"] == "approved"

    fetched = client.get(f"/api/reviews/{sid}")
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "approved"

    deleted = client.delete(f"/api/reviews/{sid}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True


def test_websocket_multi_reviewer_live_broadcast() -> None:
    client, _ = _make_client()
    create_res = client.post(
        "/api/reviews",
        json={
            "title": "Live WS review",
            "code": "def add(a, b):\n    return a + b\n",
            "language": "python",
            "created_by": "alice",
            "auto_analyze": False,
        },
    )
    sid = create_res.json()["session_id"]

    with client.websocket_connect(f"/api/reviews/ws/{sid}?reviewer_id=alice&display_name=Alice") as ws_alice:
        alice_snap = ws_alice.receive_json()
        assert alice_snap["type"] == "session_snapshot"
        alice_join = ws_alice.receive_json()
        assert alice_join["type"] == "participant_joined"

        with client.websocket_connect(f"/api/reviews/ws/{sid}?reviewer_id=bob&display_name=Bob") as ws_bob:
            bob_snap = ws_bob.receive_json()
            assert bob_snap["type"] == "session_snapshot"
            bob_join_for_bob = ws_bob.receive_json()
            bob_join_for_alice = ws_alice.receive_json()
            assert bob_join_for_bob["type"] == "participant_joined"
            assert bob_join_for_alice["type"] == "participant_joined"

            # Alice adds a live annotation; both Alice and Bob receive it.
            ws_alice.send_json(
                {"type": "annotation", "line": 2, "kind": "suggestion", "body": "Add type hints."}
            )
            ev_alice = ws_alice.receive_json()
            ev_bob = ws_bob.receive_json()
            assert ev_alice["type"] == "annotation_added"
            assert ev_bob["type"] == "annotation_added"
            ann_id = ev_bob["payload"]["annotation"]["annotation_id"]

            # Bob moves cursor and replies in thread.
            ws_bob.send_json({"type": "cursor", "line": 2})
            assert ws_alice.receive_json()["type"] == "cursor_moved"
            assert ws_bob.receive_json()["type"] == "cursor_moved"

            ws_bob.send_json({"type": "reply", "annotation_id": ann_id, "body": "Will do!"})
            assert ws_alice.receive_json()["type"] == "reply_added"
            assert ws_bob.receive_json()["type"] == "reply_added"

            # Alice resolves the annotation.
            ws_alice.send_json({"type": "resolve", "annotation_id": ann_id})
            assert ws_alice.receive_json()["type"] == "annotation_resolved"
            assert ws_bob.receive_json()["type"] == "annotation_resolved"

        # After Bob disconnects, Alice receives participant_left.
        leave_ev = ws_alice.receive_json()
        assert leave_ev["type"] == "participant_left"
        assert leave_ev["payload"]["reviewer_id"] == "bob"


def test_validation_and_missing_session_errors() -> None:
    client, _ = _make_client()

    bad = client.post("/api/reviews", json={"title": "Empty", "code": "   ", "language": "python"})
    assert bad.status_code == 422

    missing = client.get("/api/reviews/does-not-exist")
    assert missing.status_code == 404

    sid = client.post(
        "/api/reviews",
        json={"title": "Short", "code": "x = 1\n", "language": "python", "auto_analyze": False},
    ).json()["session_id"]

    out_of_range = client.post(
        f"/api/reviews/{sid}/annotations",
        json={"author_id": "a", "line": 99, "body": "Invalid line"},
    )
    assert out_of_range.status_code == 422
