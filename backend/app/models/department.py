"""Department model.

Departments are organizational groupings of members within an organization.
They are purely organizational metadata: department membership does NOT
grant or restrict access to documents, collections, RAG resources, or any
other protected resource. That behavior is intentional for Module 5 and may
be revisited by later modules.

Tenant boundary
---------------
Every department row carries an ``organization_id`` foreign key. A department
cannot exist outside an organization, and no endpoint may reference a
department that belongs to a different organization than the caller's
membership.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class DepartmentStatus(str, enum.Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class Department(Base):
    __tablename__ = "departments"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "name",
            name="uq_departments_organization_name",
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

    status: Mapped[DepartmentStatus] = mapped_column(
        Enum(
            DepartmentStatus,
            name="department_status",
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
        default=DepartmentStatus.ACTIVE,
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
        back_populates="departments",
    )

    memberships: Mapped[list["DepartmentMembership"]] = relationship(
        back_populates="department",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Department(id={self.id!r}, name={self.name!r}, status={self.status!r})>"


class DepartmentMembership(Base):
    """Association table linking a Department to an OrganizationMembership.

    This is a true many-to-many relationship: a user may belong to multiple
    departments within the same organization, and a department may contain
    many users. The association is deliberately indirect through
    ``organization_memberships`` so the same user can be in multiple
    organizations without duplicating department assignments.

    The service layer MUST validate that the department and the
    organization membership belong to the same organization before insert.
    """

    __tablename__ = "department_memberships"
    __table_args__ = (
        UniqueConstraint(
            "department_id",
            "organization_membership_id",
            name="uq_department_memberships_department_membership",
        ),
        Index(
            "uq_department_memberships_one_primary_per_membership",
            "organization_membership_id",
            unique=True,
            postgresql_where=text("is_primary = true"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )

    department_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("departments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    organization_membership_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("organization_memberships.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    is_primary: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default="false",
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    department: Mapped["Department"] = relationship(
        back_populates="memberships",
    )

    organization_membership: Mapped["OrganizationMembership"] = relationship()

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"<DepartmentMembership(id={self.id!r}, "
            f"department_id={self.department_id!r}, "
            f"membership_id={self.organization_membership_id!r})>"
        )