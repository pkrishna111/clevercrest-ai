"""Collection model.

Collections are organizational knowledge shelves. Each collection groups
approved organizational knowledge into a single editorial area.

Tenant boundary
---------------
Every collection row carries an ``organization_id`` foreign key. A collection
cannot exist outside an organization, and no endpoint may reference a
collection that belongs to a different organization than the caller's
membership.

Access rule
-----------
Collection membership or grouping does NOT grant access to documents, vector
search, or AI retrieval on its own. Access is decided by role and permissions.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    Enum,
    ForeignKey,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CollectionStatus(str, enum.Enum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class CollectionVisibility(str, enum.Enum):
    PRIVATE = "private"
    INTERNAL = "internal"
    PUBLIC = "public"


class Collection(Base):
    __tablename__ = "collections"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "name",
            name="uq_collections_organization_name",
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

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    department_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("departments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    tags: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )

    status: Mapped[CollectionStatus] = mapped_column(
        Enum(
            CollectionStatus,
            name="collection_status",
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
        default=CollectionStatus.ACTIVE,
    )

    visibility: Mapped[CollectionVisibility] = mapped_column(
        Enum(
            CollectionVisibility,
            name="collection_visibility",
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
        default=CollectionVisibility.INTERNAL,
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

    organization: Mapped["Organization"] = relationship(
        back_populates="collections",
    )

    owner: Mapped["User"] = relationship(
        foreign_keys=[owner_id],
    )

    department: Mapped["Department | None"] = relationship(
        foreign_keys=[department_id],
    )

    documents: Mapped[list["Document"]] = relationship(
        back_populates="collection",
        passive_deletes=True,
    )

    shared_departments: Mapped[list["CollectionDepartmentShare"]] = relationship(
        "CollectionDepartmentShare",
        back_populates="collection",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"<Collection(id={self.id!r}, name={self.name!r}, "
            f"status={self.status!r}, visibility={self.visibility!r})>"
        )
