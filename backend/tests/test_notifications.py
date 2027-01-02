"""Tests for analysis result notifications (webhook and email alerts)."""

from __future__ import annotations

import hashlib
import hmac
import json
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app import app
from backend.notifications import (
    NotificationConfig,
    filter_critical_findings,
    load_config_from_env,
    notification_manager,
)

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_notification_state():
    """Restore clean disabled notification config and empty history around each test."""
    original = notification_manager.get_config()
    notification_manager.update_config(NotificationConfig(enabled=False))
    notification_manager.clear_history()
    yield
    notification_manager.update_config(original)
    notification_manager.clear_history()


def test_load_config_from_env(monkeypatch):
    monkeypatch.setenv("DEVFABRIC_NOTIFY_WEBHOOK_URL", "https://hooks.example.com/devfabric")
    monkeypatch.setenv("DEVFABRIC_NOTIFY_WEBHOOK_SECRET", "top-secret")
    monkeypatch.setenv("DEVFABRIC_NOTIFY_EMAIL_TO", "sec@example.com, ops@example.com")
    monkeypatch.setenv("DEVFABRIC_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("DEVFABRIC_SMTP_PORT", "2525")
    monkeypatch.setenv("DEVFABRIC_NOTIFY_MIN_SEVERITY", "warning")

    cfg = load_config_from_env()
    assert cfg.enabled is True
    assert cfg.min_severity == "warning"
    assert cfg.webhook.enabled is True
    assert cfg.webhook.url == "https://hooks.example.com/devfabric"
    assert cfg.webhook.secret == "top-secret"
    assert cfg.email.enabled is True
    assert cfg.email.recipients == ["sec@example.com", "ops@example.com"]
    assert cfg.email.smtp_host == "smtp.example.com"
    assert cfg.email.smtp_port == 2525


def test_filter_critical_findings():
    findings = [
        {"severity": "info", "message": "Add docstring"},
        {"severity": "warning", "message": "Avoid print"},
        {"severity": "error", "message": "Avoid eval()"},
        {"severity": "critical", "message": "Hardcoded secret"},
    ]

    errors = filter_critical_findings(findings, "error")
    assert [f["severity"] for f in errors] == ["error", "critical"]

    warnings_plus = filter_critical_findings(findings, "warning")
    assert [f["severity"] for f in warnings_plus] == ["warning", "error", "critical"]

    all_findings = filter_critical_findings(findings, "info")
    assert len(all_findings) == 4


def test_config_validation_rejects_bad_webhook_and_email():
    bad_url = client.put(
        "/api/notifications/config",
        json={
            "enabled": True,
            "webhook": {"enabled": True, "url": "ftp://example.com/hook"},
        },
    )
    assert bad_url.status_code == 422

    bad_email = client.put(
        "/api/notifications/config",
        json={
            "enabled": True,
            "email": {"enabled": True, "recipients": ["not-an-email"]},
        },
    )
    assert bad_email.status_code == 422


def test_config_redacts_and_preserves_secrets():
    put_resp = client.put(
        "/api/notifications/config",
        json={
            "enabled": True,
            "min_severity": "error",
            "webhook": {
                "enabled": True,
                "url": "https://hooks.example.com/alert",
                "secret": "webhook-secret-123",
            },
            "email": {
                "enabled": True,
                "recipients": ["alerts@example.com"],
                "smtp_host": "smtp.example.com",
                "smtp_port": 587,
                "smtp_user": "bot@example.com",
                "smtp_password": "smtp-password-123",
                "from_address": "bot@example.com",
            },
        },
    )
    assert put_resp.status_code == 200
    data = put_resp.json()
    assert data["has_webhook_secret"] is True
    assert data["has_smtp_password"] is True
    assert "webhook-secret-123" not in json.dumps(data)
    assert "smtp-password-123" not in json.dumps(data)

    # Updating without resending secrets preserves them
    put_again = client.put(
        "/api/notifications/config",
        json={
            "enabled": True,
            "min_severity": "warning",
            "webhook": {"enabled": True, "url": "https://hooks.example.com/alert"},
            "email": {
                "enabled": True,
                "recipients": ["alerts@example.com"],
                "smtp_host": "smtp.example.com",
            },
        },
    )
    assert put_again.status_code == 200
    assert put_again.json()["has_webhook_secret"] is True
    assert put_again.json()["has_smtp_password"] is True
    assert put_again.json()["min_severity"] == "warning"


def test_webhook_notification_with_hmac_signature_on_debug_error():
    client.put(
        "/api/notifications/config",
        json={
            "enabled": True,
            "min_severity": "error",
            "webhook": {
                "enabled": True,
                "url": "https://hooks.example.com/alert",
                "secret": "my-hmac-secret",
            },
        },
    )

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.raise_for_status.return_value = None

    with patch("backend.notifications.httpx.Client") as mock_client_cls:
        mock_client = mock_client_cls.return_value.__enter__.return_value
        mock_client.post.return_value = mock_response

        resp = client.post(
            "/api/ai/debug",
            json={
                "code": "def run(x):\n    return eval(x)\n",
                "language": "python",
                "local_only": True,
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["metadata"]["notifications"][0]["channel"] == "webhook"
    assert body["metadata"]["notifications"][0]["status"] == "sent"

    mock_client.post.assert_called_once()
    call_args = mock_client.post.call_args
    assert call_args.args[0] == "https://hooks.example.com/alert"
    sent_bytes = call_args.kwargs["content"]
    sent_headers = call_args.kwargs["headers"]

    expected_sig = "sha256=" + hmac.new(b"my-hmac-secret", sent_bytes, hashlib.sha256).hexdigest()
    assert sent_headers["X-DevFabric-Signature"] == expected_sig

    payload = json.loads(sent_bytes.decode("utf-8"))
    assert payload["event"] == "analysis.critical_findings"
    assert payload["source"] == "debug"
    assert payload["critical_count"] >= 1
    assert all(item["severity"] == "error" for item in payload["findings"])


def test_non_critical_findings_do_not_trigger_notification():
    client.put(
        "/api/notifications/config",
        json={
            "enabled": True,
            "min_severity": "error",
            "webhook": {"enabled": True, "url": "https://hooks.example.com/alert"},
        },
    )

    with patch("backend.notifications.httpx.Client") as mock_client_cls:
        resp = client.post(
            "/api/ai/debug",
            json={
                "code": "def greet(name: str) -> str:\n    print(name)\n    return name\n",
                "language": "python",
                "local_only": True,
            },
        )

    assert resp.status_code == 200
    assert "notifications" not in resp.json()["metadata"]
    mock_client_cls.assert_not_called()


def test_email_notification_and_history_on_project_analysis():
    client.put(
        "/api/notifications/config",
        json={
            "enabled": True,
            "min_severity": "error",
            "email": {
                "enabled": True,
                "recipients": ["security@example.com"],
                "smtp_host": "smtp.example.com",
                "smtp_port": 587,
                "smtp_user": "notifier@example.com",
                "smtp_password": "pw",
                "from_address": "notifier@example.com",
                "use_tls": True,
            },
        },
    )

    with patch("backend.notifications.smtplib.SMTP") as mock_smtp_cls:
        mock_server = mock_smtp_cls.return_value.__enter__.return_value
        resp = client.post(
            "/api/ai/analyze-project",
            json={
                "files": [
                    {
                        "path": "src/unsafe.py",
                        "content": "def f(x):\n    return eval(x)\n",
                    }
                ]
            },
        )

    assert resp.status_code == 200
    deliveries = resp.json()["metadata"]["notifications"]
    assert deliveries[0]["channel"] == "email"
    assert deliveries[0]["status"] == "sent"

    mock_smtp_cls.assert_called_once_with("smtp.example.com", 587, timeout=5.0)
    mock_server.starttls.assert_called_once()
    mock_server.login.assert_called_once_with("notifier@example.com", "pw")
    mock_server.send_message.assert_called_once()

    history_resp = client.get("/api/notifications/history")
    assert history_resp.status_code == 200
    assert history_resp.json()["count"] == 1
    assert history_resp.json()["history"][0]["source"] == "analyze-project"


def test_webhook_failure_does_not_fail_analysis():
    client.put(
        "/api/notifications/config",
        json={
            "enabled": True,
            "min_severity": "error",
            "webhook": {"enabled": True, "url": "https://hooks.example.com/alert"},
        },
    )

    with patch("backend.notifications.httpx.Client") as mock_client_cls:
        mock_client = mock_client_cls.return_value.__enter__.return_value
        mock_client.post.side_effect = httpx.ConnectError("connection refused")

        resp = client.post(
            "/api/ai/debug",
            json={
                "code": "def run(x):\n    return exec(x)\n",
                "language": "python",
                "local_only": True,
            },
        )

    assert resp.status_code == 200
    assert resp.json()["metadata"]["notifications"][0]["status"] == "failed"


def test_test_notification_endpoint():
    client.put(
        "/api/notifications/config",
        json={
            "enabled": True,
            "webhook": {"enabled": True, "url": "https://hooks.example.com/test"},
        },
    )

    mock_response = MagicMock()
    mock_response.status_code = 204
    mock_response.raise_for_status.return_value = None

    with patch("backend.notifications.httpx.Client") as mock_client_cls:
        mock_client_cls.return_value.__enter__.return_value.post.return_value = mock_response
        resp = client.post("/api/notifications/test")

    assert resp.status_code == 200
    deliveries = resp.json()["deliveries"]
    assert deliveries[0]["channel"] == "webhook"
    assert deliveries[0]["status"] == "sent"


def test_notification_endpoints_respect_api_key_auth(monkeypatch):
    monkeypatch.setenv("DEVFABRIC_API_KEYS", "secret-key")
    unauth = client.get("/api/notifications/config")
    assert unauth.status_code == 401

    auth = client.get(
        "/api/notifications/config",
        headers={"X-API-Key": "secret-key"},
    )
    assert auth.status_code == 200
