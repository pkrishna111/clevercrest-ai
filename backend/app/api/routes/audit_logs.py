"""API routes for audit logs."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencies import require_permission
from app.db.session import get_db
from app.models.organization_membership import OrganizationMembership
from app.schemas.audit_log import AuditLogListResponse, AuditLogResponse
from app.services import audit_service

router = APIRouter(
    prefix="/organizations",
    tags=["Audit Logs"],
)


@router.get(
    "/{organization_id}/audit-logs",
    response_model=AuditLogListResponse,
)
def list_audit_logs(
    organization_id: UUID,
    action: str | None = Query(None, description="Filter by action name"),
    resource_type: str | None = Query(None, description="Filter by resource type"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_membership: OrganizationMembership = Depends(
        require_permission("audit_logs.view")
    ),
    db: Session = Depends(get_db),
) -> AuditLogListResponse:
    """Retrieve persistent organization audit logs.

    Requires audit_logs.view permission.
    """
    logs, total = audit_service.list_audit_logs(
        db=db,
        organization_id=current_membership.organization_id,
        action=action,
        resource_type=resource_type,
        limit=limit,
        skip=skip,
    )

    return AuditLogListResponse(
        events=[
            AuditLogResponse(
                id=l.id,
                organization_id=l.organization_id,
                occurred_at=l.created_at,
                actor_name=l.actor_name,
                actor_user_id=l.actor_user_id,
                action=l.action,
                resource_type=l.resource_type,
                resource_id=l.resource_id,
                resource_name=l.resource_name,
                details=l.details,
                outcome=l.outcome,
            )
            for l in logs
        ],
        total=total,
    )
