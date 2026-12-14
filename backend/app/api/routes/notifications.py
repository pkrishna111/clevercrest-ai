"""API routes for user notifications."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_organization_membership
from app.db.session import get_db
from app.models.organization_membership import OrganizationMembership
from app.schemas.notification import NotificationListResponse, NotificationResponse
from app.services import notification_service

router = APIRouter(
    prefix="/organizations",
    tags=["Notifications"],
)


@router.get(
    "/{organization_id}/notifications",
    response_model=NotificationListResponse,
)
def list_notifications(
    organization_id: UUID,
    limit: int = Query(50, ge=1, le=100),
    current_membership: OrganizationMembership = Depends(
        get_current_organization_membership
    ),
    db: Session = Depends(get_db),
) -> NotificationListResponse:
    """Retrieve notifications for the current authenticated user in this organization."""
    notifications, unread_count = notification_service.list_user_notifications(
        db=db,
        organization_id=current_membership.organization_id,
        user_id=current_membership.user_id,
        limit=limit,
    )

    return NotificationListResponse(
        notifications=[
            NotificationResponse(
                id=n.id,
                organization_id=n.organization_id,
                type=n.type.value if hasattr(n.type, "value") else str(n.type),
                tone=n.tone.value if hasattr(n.tone, "value") else str(n.tone),
                title=n.title,
                message=n.message,
                link=n.link,
                is_read=n.is_read,
                occurred_at=n.created_at,
            )
            for n in notifications
        ],
        unread_count=unread_count,
    )


@router.patch(
    "/{organization_id}/notifications/{notification_id}/read",
    status_code=status.HTTP_200_OK,
)
def mark_notification_read(
    organization_id: UUID,
    notification_id: UUID,
    current_membership: OrganizationMembership = Depends(
        get_current_organization_membership
    ),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Mark a single notification as read."""
    success = notification_service.mark_notification_as_read(
        db=db,
        organization_id=current_membership.organization_id,
        user_id=current_membership.user_id,
        notification_id=notification_id,
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found.",
        )
    return {"message": "Notification marked as read."}


@router.post(
    "/{organization_id}/notifications/mark-all-read",
    status_code=status.HTTP_200_OK,
)
def mark_all_notifications_read(
    organization_id: UUID,
    current_membership: OrganizationMembership = Depends(
        get_current_organization_membership
    ),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    """Mark all notifications as read for current user."""
    count = notification_service.mark_all_notifications_as_read(
        db=db,
        organization_id=current_membership.organization_id,
        user_id=current_membership.user_id,
    )
    return {"marked_count": count}
