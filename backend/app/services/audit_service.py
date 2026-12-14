"""Audit log recording and retrieval service."""

from datetime import datetime, timezone
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog


def resolve_actor(
    db: Session,
    user_id: uuid.UUID | None,
    fallback_name: str = "System",
) -> tuple[uuid.UUID | None, str]:
    """Resolve user ID and display name for audit logging.

    If user_id is provided and the User exists, formats full name:
    'First Last' or email if name is empty.
    If user_id is None or User is not found, returns (user_id, fallback_name).
    """
    if user_id is None:
        return None, fallback_name

    from app.models.user import User

    user = db.get(User, user_id)
    if user is None:
        return user_id, fallback_name

    full_name = f"{user.first_name} {user.last_name or ''}".strip()
    return user.id, full_name or user.email or fallback_name


def record_audit_event(
    db: Session,
    *,
    organization_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    actor_name: str,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    resource_name: str | None = None,
    details: str | None = None,
    outcome: str | None = None,
) -> AuditLog:
    """Record an immutable organization-scoped audit event within the active transaction."""
    log = AuditLog(
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        actor_name=actor_name,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        resource_name=resource_name,
        details=details,
        outcome=outcome,
    )
    db.add(log)
    db.flush()
    return log


def list_audit_logs(
    db: Session,
    *,
    organization_id: uuid.UUID,
    action: str | None = None,
    resource_type: str | None = None,
    limit: int = 50,
    skip: int = 0,
) -> tuple[list[AuditLog], int]:
    """List audit logs for an organization with optional filters."""
    query = select(AuditLog).where(AuditLog.organization_id == organization_id)
    count_query = select(func.count()).select_from(AuditLog).where(AuditLog.organization_id == organization_id)

    if action:
        query = query.where(AuditLog.action == action)
        count_query = count_query.where(AuditLog.action == action)

    if resource_type:
        query = query.where(AuditLog.resource_type == resource_type)
        count_query = count_query.where(AuditLog.resource_type == resource_type)

    total = int(db.scalar(count_query) or 0)
    query = query.order_by(AuditLog.created_at.desc()).offset(skip).limit(limit)
    logs = list(db.scalars(query).all())
    return logs, total
