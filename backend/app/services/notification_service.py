"""Notification domain service for persistent in-app notifications."""

from datetime import datetime, timezone
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.notification import Notification, NotificationTone, NotificationType


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def create_notification(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    type: str,
    title: str,
    message: str,
    tone: str = "neutral",
    link: str | None = None,
) -> Notification:
    """Create a persistent user notification."""
    type_str = type.value if hasattr(type, "value") else str(type)
    tone_str = tone.value if hasattr(tone, "value") else str(tone)
    notif = Notification(
        organization_id=organization_id,
        user_id=user_id,
        type=type_str,
        tone=tone_str,
        title=title,
        message=message,
        link=link,
        is_read=False,
    )
    db.add(notif)
    try:
        db.flush()
    except Exception:
        pass
    return notif


def list_user_notifications(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    limit: int = 50,
) -> tuple[list[Notification], int]:
    """List notifications for a user in an organization and count unread."""
    query = (
        select(Notification)
        .where(
            Notification.organization_id == organization_id,
            Notification.user_id == user_id,
        )
        .order_by(Notification.created_at.desc())
        .limit(limit)
    )
    notifications = list(db.scalars(query).all())

    unread_count = int(
        db.scalar(
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.organization_id == organization_id,
                Notification.user_id == user_id,
                Notification.is_read.is_(False),
            )
        )
        or 0
    )

    return notifications, unread_count


def mark_notification_as_read(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    notification_id: uuid.UUID,
) -> bool:
    """Mark a single notification as read."""
    notif = db.scalar(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.organization_id == organization_id,
            Notification.user_id == user_id,
        )
    )
    if notif is None:
        return False

    notif.is_read = True
    notif.read_at = _utc_now()
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    return True


def mark_all_notifications_as_read(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
) -> int:
    """Mark all unread notifications for a user as read."""
    unreads = list(
        db.scalars(
            select(Notification).where(
                Notification.organization_id == organization_id,
                Notification.user_id == user_id,
                Notification.is_read.is_(False),
            )
        ).all()
    )
    now = _utc_now()
    for n in unreads:
        n.is_read = True
        n.read_at = now

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    return len(unreads)
