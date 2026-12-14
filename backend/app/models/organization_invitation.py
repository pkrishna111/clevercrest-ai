import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class OrganizationInvitationRole(str, enum.Enum):
    """Legacy invited-role enum.

    DEPRECATED as an authorization input. It cannot represent a custom
    `OrganizationRole` and is not read by any new code path: every invitation
    is created for, and resolved from, `organization_role_id`. It is kept only
    because the column is `NOT NULL` in migration history, and removing it is a
    separate schema change. New rows store the closest matching system role so
    the legacy column stays truthful for the roles it can express, and
    `MEMBER` otherwise.
    """

    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"


class OrganizationInvitation(Base):
    __tablename__ = "organization_invitations"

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

    invited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    email: Mapped[str] = mapped_column(
        String(320),
        nullable=False,
        index=True,
    )

    role: Mapped[OrganizationInvitationRole] = mapped_column(
        Enum(
            OrganizationInvitationRole,
            name="organization_invitation_role",
        ),
        nullable=False,
    )

    organization_role_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("organization_roles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    department_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("departments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    token_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    organization: Mapped["Organization"] = relationship(
        back_populates="invitations",
    )

    organization_role: Mapped["OrganizationRole"] = relationship(
        foreign_keys=[organization_role_id],
    )

    department: Mapped["Department | None"] = relationship(
        foreign_keys=[department_id],
    )

    invited_by: Mapped["User | None"] = relationship(
        foreign_keys=[invited_by_user_id],
        back_populates="organization_invitations_sent",
    )
