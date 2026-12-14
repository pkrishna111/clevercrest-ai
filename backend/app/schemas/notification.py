"""Pydantic v2 schemas for notifications."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class NotificationResponse(BaseModel):
    """One user notification."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    type: str
    tone: str
    title: str
    message: str
    link: str | None = None
    is_read: bool
    occurred_at: datetime


class NotificationListResponse(BaseModel):
    """List of notifications for current user."""

    notifications: list[NotificationResponse]
    unread_count: int
