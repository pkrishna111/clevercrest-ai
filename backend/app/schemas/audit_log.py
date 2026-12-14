"""Pydantic v2 schemas for organization-scoped audit logs."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class AuditLogResponse(BaseModel):
    """One recorded audit log entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    occurred_at: datetime
    actor_name: str
    actor_user_id: UUID | None = None
    action: str
    resource_type: str
    resource_id: str | None = None
    resource_name: str | None = None
    details: str | None = None
    outcome: str | None = None


class AuditLogListResponse(BaseModel):
    """List of audit logs."""

    events: list[AuditLogResponse]
    total: int
