"""HTTP endpoints for configuring and testing analysis result notifications."""

from __future__ import annotations

from typing import Any, Optional, Sequence

from fastapi import APIRouter, Query
from fastapi.params import Depends
from pydantic import BaseModel, Field

from backend.notifications import (
    EmailConfig,
    NotificationConfig,
    NotificationConfigView,
    NotificationManager,
    SeverityLevel,
    WebhookConfig,
    notification_manager,
)


class NotificationConfigUpdateRequest(BaseModel):
    """Request body for updating notification settings."""

    enabled: bool = False
    min_severity: SeverityLevel = "error"
    webhook: WebhookConfig = Field(default_factory=WebhookConfig)
    email: EmailConfig = Field(default_factory=EmailConfig)


class DeliveryResultResponse(BaseModel):
    """Per-channel delivery status."""

    channel: str
    status: str
    detail: str
    timestamp: str


class NotificationTestResponse(BaseModel):
    """Response from POST /api/notifications/test."""

    deliveries: list[DeliveryResultResponse]


class NotificationHistoryResponse(BaseModel):
    """Response from GET /api/notifications/history."""

    history: list[dict[str, Any]]
    count: int


def create_notifications_router(
    *,
    manager: Optional[NotificationManager] = None,
    dependencies: Sequence[Depends] = (),
) -> APIRouter:
    """Create the notifications router with shared auth/rate-limit dependencies."""
    active_manager = manager or notification_manager
    router = APIRouter(prefix="/api/notifications", dependencies=list(dependencies))

    @router.get("/config", response_model=NotificationConfigView)
    def get_notification_config() -> NotificationConfigView:
        """Return the current notification configuration with secrets redacted."""
        return NotificationConfigView.from_config(active_manager.get_config())

    @router.put("/config", response_model=NotificationConfigView)
    def update_notification_config(
        request: NotificationConfigUpdateRequest,
    ) -> NotificationConfigView:
        """Update email and webhook notification settings."""
        updated = active_manager.update_config(
            NotificationConfig(
                enabled=request.enabled,
                min_severity=request.min_severity,
                webhook=request.webhook,
                email=request.email,
            )
        )
        return NotificationConfigView.from_config(updated)

    @router.post("/test", response_model=NotificationTestResponse)
    def test_notifications() -> NotificationTestResponse:
        """Send a test notification to configured channels."""
        results = active_manager.send_test()
        return NotificationTestResponse(
            deliveries=[DeliveryResultResponse(**r.to_dict()) for r in results]
        )

    @router.get("/history", response_model=NotificationHistoryResponse)
    def get_notification_history(
        limit: int = Query(20, ge=1, le=50, description="Maximum number of history entries"),
    ) -> NotificationHistoryResponse:
        """Return recent notification delivery attempts."""
        entries = active_manager.get_history(limit=limit)
        return NotificationHistoryResponse(history=entries, count=len(entries))

    return router
