"""Document governance and approval models for CleverCrest AI (Module 9).

Supports the full governance lifecycle:
  Draft -> Submitted -> Under Review -> Approved / Rejected / Revision Requested -> Published -> Indexed

Captures persistent review records and immutable review audit events, strictly
scoped by organization boundary and tied to exact DocumentVersion instances.
"""

from datetime import datetime
import enum
from typing import TYPE_CHECKING
import uuid

from sqlalchemy import (
    DateTime,
    ForeignKey,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.document import Document, DocumentVersion
    from app.models.organization import Organization
    from app.models.user import User


class ReviewStatus(str, enum.Enum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    UNDER_REVIEW = "under_review"
    REVISION_REQUESTED = "revision_requested"
    REJECTED = "rejected"
    APPROVED = "approved"
    PUBLISHED = "published"
    INDEXED = "indexed"


class ReviewDecision(str, enum.Enum):
    APPROVE = "approve"
    REJECT = "reject"
    REQUEST_REVISION = "request_revision"


class DocumentReview(Base):
    __tablename__ = "document_reviews"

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

    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("document_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    requester_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default=ReviewStatus.SUBMITTED.value,
        index=True,
    )

    decision: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
    )

    comment: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    # Relationships
    organization: Mapped["Organization"] = relationship()

    document: Mapped["Document"] = relationship(
        back_populates="reviews",
        foreign_keys=[document_id],
    )

    version: Mapped["DocumentVersion"] = relationship(
        back_populates="reviews",
        foreign_keys=[version_id],
    )

    requester: Mapped["User | None"] = relationship(
        foreign_keys=[requester_id],
    )

    reviewer: Mapped["User | None"] = relationship(
        foreign_keys=[reviewer_id],
    )

    events: Mapped[list["DocumentReviewEvent"]] = relationship(
        back_populates="review",
        cascade="all, delete-orphan",
        order_by="DocumentReviewEvent.created_at.desc()",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<DocumentReview(id={self.id!r}, doc={self.document_id!r}, "
            f"ver={self.version_id!r}, status={self.status!r})>"
        )


class DocumentReviewEvent(Base):
    __tablename__ = "document_review_events"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )

    review_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("document_reviews.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("document_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    action: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    from_status: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
    )

    to_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    comment: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    # Relationships
    review: Mapped["DocumentReview"] = relationship(
        back_populates="events",
        foreign_keys=[review_id],
    )

    actor: Mapped["User | None"] = relationship(
        foreign_keys=[actor_id],
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<DocumentReviewEvent(id={self.id!r}, action={self.action!r}, "
            f"to_status={self.to_status!r}, actor={self.actor_id!r})>"
        )
