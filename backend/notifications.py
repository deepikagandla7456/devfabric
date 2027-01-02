"""Analysis result notification system for DevFabric.

Supports webhook (HTTP POST with optional HMAC-SHA256 signature) and email
(SMTP) alerts when code analysis produces critical findings.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import smtplib
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any, Literal, Optional
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field, field_validator

logger = logging.getLogger(__name__)

SeverityLevel = Literal["info", "warning", "error"]
SEVERITY_ORDER: dict[str, int] = {
    "info": 1,
    "warning": 2,
    "error": 3,
    "critical": 3,
}

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DEFAULT_TIMEOUT_SECONDS = 5.0
_MAX_HISTORY = 50


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_bool(raw: Optional[str], default: bool = False) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _validate_webhook_url(url: str) -> str:
    cleaned = url.strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Webhook URL must be a valid http:// or https:// URL.")
    return cleaned


def _validate_email(addr: str) -> str:
    cleaned = addr.strip()
    if not _EMAIL_RE.match(cleaned):
        raise ValueError(f"Invalid email address: {addr!r}")
    return cleaned


class WebhookConfig(BaseModel):
    """Webhook notification channel configuration."""

    enabled: bool = False
    url: str = ""
    secret: Optional[str] = Field(
        default=None,
        description="Optional HMAC-SHA256 signing secret sent in X-DevFabric-Signature.",
    )
    timeout_seconds: float = Field(default=_DEFAULT_TIMEOUT_SECONDS, ge=1.0, le=30.0)

    @field_validator("url")
    @classmethod
    def check_url(cls, value: str) -> str:
        return _validate_webhook_url(value)


class EmailConfig(BaseModel):
    """SMTP email notification channel configuration."""

    enabled: bool = False
    recipients: list[str] = Field(default_factory=list)
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_user: str = ""
    smtp_password: Optional[str] = None
    from_address: str = ""
    use_tls: bool = True

    @field_validator("recipients")
    @classmethod
    def check_recipients(cls, value: list[str]) -> list[str]:
        return [_validate_email(item) for item in value if item.strip()]

    @field_validator("from_address")
    @classmethod
    def check_from_address(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            return ""
        return _validate_email(cleaned)


class NotificationConfig(BaseModel):
    """Top-level notification configuration."""

    enabled: bool = False
    min_severity: SeverityLevel = "error"
    webhook: WebhookConfig = Field(default_factory=WebhookConfig)
    email: EmailConfig = Field(default_factory=EmailConfig)


class NotificationConfigView(BaseModel):
    """Public view of notification configuration with secrets redacted."""

    enabled: bool
    min_severity: SeverityLevel
    webhook_enabled: bool
    webhook_url: str
    has_webhook_secret: bool
    webhook_timeout_seconds: float
    email_enabled: bool
    email_recipients: list[str]
    smtp_host: str
    smtp_port: int
    smtp_user: str
    has_smtp_password: bool
    from_address: str
    use_tls: bool

    @classmethod
    def from_config(cls, cfg: NotificationConfig) -> "NotificationConfigView":
        return cls(
            enabled=cfg.enabled,
            min_severity=cfg.min_severity,
            webhook_enabled=cfg.webhook.enabled,
            webhook_url=cfg.webhook.url,
            has_webhook_secret=bool(cfg.webhook.secret),
            webhook_timeout_seconds=cfg.webhook.timeout_seconds,
            email_enabled=cfg.email.enabled,
            email_recipients=list(cfg.email.recipients),
            smtp_host=cfg.email.smtp_host,
            smtp_port=cfg.email.smtp_port,
            smtp_user=cfg.email.smtp_user,
            has_smtp_password=bool(cfg.email.smtp_password),
            from_address=cfg.email.from_address,
            use_tls=cfg.email.use_tls,
        )


@dataclass
class DeliveryResult:
    """Result of dispatching to a single notification channel."""

    channel: Literal["webhook", "email"]
    status: Literal["sent", "skipped", "failed"]
    detail: str = ""
    timestamp: str = field(default_factory=_utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "channel": self.channel,
            "status": self.status,
            "detail": self.detail,
            "timestamp": self.timestamp,
        }


@dataclass
class NotificationEvent:
    """Structured analysis alert payload."""

    source: str
    language: str
    findings: list[dict[str, Any]]
    min_severity: SeverityLevel
    total_findings: int
    critical_count: int
    timestamp: str = field(default_factory=_utc_now_iso)

    def to_payload(self) -> dict[str, Any]:
        return {
            "event": "analysis.critical_findings",
            "timestamp": self.timestamp,
            "source": self.source,
            "language": self.language,
            "min_severity": self.min_severity,
            "total_findings": self.total_findings,
            "critical_count": self.critical_count,
            "findings": self.findings,
        }


def load_config_from_env() -> NotificationConfig:
    """Build initial NotificationConfig from environment variables."""
    webhook_url = os.getenv("DEVFABRIC_NOTIFY_WEBHOOK_URL", "").strip()
    webhook_secret = os.getenv("DEVFABRIC_NOTIFY_WEBHOOK_SECRET", "").strip() or None
    raw_recipients = os.getenv("DEVFABRIC_NOTIFY_EMAIL_TO", "")
    recipients = [r.strip() for r in raw_recipients.split(",") if r.strip()]
    smtp_host = os.getenv("DEVFABRIC_SMTP_HOST", "").strip()
    raw_port = os.getenv("DEVFABRIC_SMTP_PORT", "587").strip()
    smtp_port = int(raw_port) if raw_port.isdigit() else 587
    smtp_user = os.getenv("DEVFABRIC_SMTP_USER", "").strip()
    smtp_password = os.getenv("DEVFABRIC_SMTP_PASSWORD", "").strip() or None
    from_address = os.getenv("DEVFABRIC_SMTP_FROM", "").strip() or smtp_user
    use_tls = _parse_bool(os.getenv("DEVFABRIC_SMTP_USE_TLS"), default=True)

    raw_sev = os.getenv("DEVFABRIC_NOTIFY_MIN_SEVERITY", "error").strip().lower()
    min_severity: SeverityLevel = raw_sev if raw_sev in {"info", "warning", "error"} else "error"  # type: ignore[assignment]

    webhook_enabled = bool(webhook_url)
    email_enabled = bool(recipients and smtp_host)
    enabled = _parse_bool(
        os.getenv("DEVFABRIC_NOTIFY_ENABLED"),
        default=(webhook_enabled or email_enabled),
    )

    return NotificationConfig(
        enabled=enabled,
        min_severity=min_severity,
        webhook=WebhookConfig(
            enabled=webhook_enabled,
            url=webhook_url,
            secret=webhook_secret,
        ),
        email=EmailConfig(
            enabled=email_enabled,
            recipients=recipients,
            smtp_host=smtp_host,
            smtp_port=smtp_port,
            smtp_user=smtp_user,
            smtp_password=smtp_password,
            from_address=from_address,
            use_tls=use_tls,
        ),
    )


def filter_critical_findings(
    findings: list[dict[str, Any]],
    min_severity: SeverityLevel = "error",
) -> list[dict[str, Any]]:
    """Return findings whose severity meets or exceeds *min_severity*."""
    threshold = SEVERITY_ORDER.get(min_severity, 3)
    matched: list[dict[str, Any]] = []
    for item in findings:
        sev = str(item.get("severity", "info")).strip().lower()
        if SEVERITY_ORDER.get(sev, 0) >= threshold:
            matched.append(item)
    return matched


def _sign_payload(body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def send_webhook(cfg: WebhookConfig, event: NotificationEvent) -> DeliveryResult:
    """POST a JSON notification payload to the configured webhook URL."""
    if not cfg.enabled or not cfg.url:
        return DeliveryResult(channel="webhook", status="skipped", detail="Webhook is not configured or disabled.")

    payload_bytes = json.dumps(event.to_payload(), separators=(",", ":")).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "DevFabric-Notifier/1.0",
        "X-DevFabric-Event": "analysis.critical_findings",
    }
    if cfg.secret:
        headers["X-DevFabric-Signature"] = _sign_payload(payload_bytes, cfg.secret)

    try:
        with httpx.Client(timeout=cfg.timeout_seconds) as client:
            response = client.post(cfg.url, content=payload_bytes, headers=headers)
            response.raise_for_status()
        return DeliveryResult(
            channel="webhook",
            status="sent",
            detail=f"Webhook delivered (HTTP {response.status_code}).",
        )
    except httpx.HTTPStatusError as exc:
        return DeliveryResult(
            channel="webhook",
            status="failed",
            detail=f"Webhook returned HTTP {exc.response.status_code}.",
        )
    except httpx.RequestError:
        return DeliveryResult(
            channel="webhook",
            status="failed",
            detail="Could not reach webhook endpoint.",
        )


def _format_email_body(event: NotificationEvent) -> str:
    lines = [
        "DevFabric Analysis Alert",
        "========================",
        f"Source: {event.source}",
        f"Language: {event.language}",
        f"Critical findings ({event.min_severity}+): {event.critical_count} of {event.total_findings}",
        f"Timestamp: {event.timestamp}",
        "",
        "Findings:",
    ]
    for idx, item in enumerate(event.findings[:25], start=1):
        sev = str(item.get("severity", "error")).upper()
        path = item.get("path")
        line = item.get("line")
        loc = ""
        if path and line:
            loc = f" ({path}:{line})"
        elif path:
            loc = f" ({path})"
        elif line:
            loc = f" (Line {line})"
        msg = item.get("message", "")
        suggestion = item.get("suggestion", "")
        lines.append(f"{idx}. [{sev}]{loc} {msg}")
        if suggestion:
            lines.append(f"   Suggestion: {suggestion}")
    if len(event.findings) > 25:
        lines.append(f"... and {len(event.findings) - 25} more findings.")
    return "\n".join(lines)


def send_email(cfg: EmailConfig, event: NotificationEvent) -> DeliveryResult:
    """Send an email alert via SMTP."""
    if not cfg.enabled or not cfg.recipients or not cfg.smtp_host:
        return DeliveryResult(channel="email", status="skipped", detail="Email is not configured or disabled.")

    sender = cfg.from_address or cfg.smtp_user or "devfabric@localhost"
    msg = EmailMessage()
    msg["Subject"] = (
        f"[DevFabric] {event.critical_count} critical finding(s) in {event.source}"
    )
    msg["From"] = sender
    msg["To"] = ", ".join(cfg.recipients)
    msg.set_content(_format_email_body(event))

    try:
        with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=_DEFAULT_TIMEOUT_SECONDS) as server:
            if cfg.use_tls:
                server.starttls()
            if cfg.smtp_user and cfg.smtp_password:
                server.login(cfg.smtp_user, cfg.smtp_password)
            server.send_message(msg)
        return DeliveryResult(
            channel="email",
            status="sent",
            detail=f"Email sent to {len(cfg.recipients)} recipient(s).",
        )
    except Exception as exc:
        logger.warning("Email notification failed: %s", type(exc).__name__)
        return DeliveryResult(
            channel="email",
            status="failed",
            detail=f"SMTP delivery failed ({type(exc).__name__}).",
        )


class NotificationManager:
    """Thread-safe manager for notification config, dispatch, and delivery history."""

    def __init__(self, initial_config: Optional[NotificationConfig] = None) -> None:
        self._lock = threading.RLock()
        self._config = initial_config or load_config_from_env()
        self._history: deque[dict[str, Any]] = deque(maxlen=_MAX_HISTORY)

    def get_config(self) -> NotificationConfig:
        with self._lock:
            return self._config.model_copy(deep=True)

    def update_config(self, new_config: NotificationConfig) -> NotificationConfig:
        with self._lock:
            # Preserve existing secrets if the caller omitted them while keeping the channel configured.
            if new_config.webhook.secret is None and self._config.webhook.secret:
                new_config.webhook.secret = self._config.webhook.secret
            if new_config.email.smtp_password is None and self._config.email.smtp_password:
                new_config.email.smtp_password = self._config.email.smtp_password
            self._config = new_config.model_copy(deep=True)
            return self._config.model_copy(deep=True)

    def get_history(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._history)
        return list(reversed(items))[:limit]

    def clear_history(self) -> None:
        with self._lock:
            self._history.clear()

    def notify_findings(
        self,
        *,
        source: str,
        language: str,
        findings: list[dict[str, Any]],
    ) -> list[DeliveryResult]:
        """Dispatch notifications if enabled and findings meet severity threshold."""
        cfg = self.get_config()
        if not cfg.enabled:
            return []

        critical = filter_critical_findings(findings, cfg.min_severity)
        if not critical:
            return []

        event = NotificationEvent(
            source=source,
            language=language,
            findings=critical,
            min_severity=cfg.min_severity,
            total_findings=len(findings),
            critical_count=len(critical),
        )
        return self._dispatch(cfg, event)

    def send_test(self) -> list[DeliveryResult]:
        """Send a test notification to all enabled channels."""
        cfg = self.get_config()
        event = NotificationEvent(
            source="test",
            language="python",
            findings=[
                {
                    "severity": "error",
                    "line": 1,
                    "message": "Sample critical finding from DevFabric notification test.",
                    "suggestion": "No action needed; this is a test alert.",
                }
            ],
            min_severity=cfg.min_severity,
            total_findings=1,
            critical_count=1,
        )
        return self._dispatch(cfg, event, force=True)

    def _dispatch(
        self,
        cfg: NotificationConfig,
        event: NotificationEvent,
        *,
        force: bool = False,
    ) -> list[DeliveryResult]:
        results: list[DeliveryResult] = []
        if cfg.webhook.enabled or force:
            results.append(send_webhook(cfg.webhook, event))
        if cfg.email.enabled or force:
            results.append(send_email(cfg.email, event))

        if results:
            with self._lock:
                self._history.append(
                    {
                        "source": event.source,
                        "language": event.language,
                        "critical_count": event.critical_count,
                        "timestamp": event.timestamp,
                        "deliveries": [r.to_dict() for r in results],
                    }
                )
        return results


# Shared singleton used by app.py and the notifications API router.
notification_manager = NotificationManager()
