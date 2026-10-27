"""Conversation model for CleverCrest AI (Module 16: Conversations).

Persists user conversation sessions scoped to specific organizations.
Each conversation is privately owned by the creating user within the organization.
"""

from datetime import datetime
from typing import TYPE_CHECKING
import uuid

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    String,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.message import Message
    from app.models.organization import Organization
    from app.models.user import User

DEFAULT_CONVERSATION_TITLE = "New Conversation"
MAX_CONVERSATION_TITLE_LENGTH = 255


class Conversation(Base):
    """Represents a private conversational session between a user and CleverCrest AI within an organization."""

    __tablename__ = "conversations"
    __table_args__ = (
        Index(
            "ix_conversations_org_user_updated",
            "organization_id",
            "user_id",
            "updated_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    title: Mapped[str] = mapped_column(
        String(MAX_CONVERSATION_TITLE_LENGTH),
        nullable=False,
        default=DEFAULT_CONVERSATION_TITLE,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
        index=True,
    )

    organization: Mapped["Organization"] = relationship(
        foreign_keys=[organization_id],
    )

    user: Mapped["User"] = relationship(
        foreign_keys=[user_id],
    )

    messages: Mapped[list["Message"]] = relationship(
        "Message",
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Message.created_at.asc()",
    )

    def __repr__(self) -> str:
        return (
            f"<Conversation(id={self.id!r}, organization_id={self.organization_id!r}, "
            f"user_id={self.user_id!r}, title={self.title!r})>"
        )
