import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, Text, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Permission(Base):
    __tablename__ = "permissions"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        unique=True,
        index=True,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    # NOTE: this table has no `updated_at` column, and the model deliberately
    # does not declare one. The `1816d04d00b4` migration file mentions
    # `updated_at` for `permissions`, but that revision was already applied
    # before the column was added to the file, and Alembic tracks revision ids
    # rather than file contents. The live databases therefore never received the
    # column. The database is the source of truth, so declaring the column here
    # would make every read of `permissions` fail. Permissions are global
    # catalogue rows and are never mutated, so no update timestamp is needed.
    roles: Mapped[list["OrganizationRole"]] = relationship(
        secondary="role_permissions",
        back_populates="permissions",
    )
