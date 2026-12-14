"""CollectionDepartmentShare model.

Represents explicit cross-department sharing of a collection within an organization.
A department collection belongs to one owning department. Sharing it with an
additional department grants members of that department access without duplicating
the collection or any of its documents.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CollectionDepartmentShare(Base):
    __tablename__ = "collection_department_shares"
    __table_args__ = (
        UniqueConstraint(
            "collection_id",
            "department_id",
            name="uq_collection_department_shares_collection_department",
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

    collection_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("collections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    department_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("departments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    collection: Mapped["Collection"] = relationship(
        "Collection",
        back_populates="shared_departments",
    )

    department: Mapped["Department"] = relationship("Department")

    created_by: Mapped["User | None"] = relationship("User")

    def __repr__(self) -> str:
        return (
            f"<CollectionDepartmentShare(collection_id={self.collection_id!r}, "
            f"department_id={self.department_id!r})>"
        )
