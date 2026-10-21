"""Department management service.

Organization-scoped business logic for Module 5. Route handlers are responsible
for authentication, tenancy and permission checks; this module assumes the
caller has already reached an authorized, organization-scoped context and
focuses on domain rules:

- department CRUD with organization-scoped uniqueness
- department status transitions (active/inactive)
- department membership management (many-to-many via department_memberships)

Tenant isolation
----------------
Every department row carries an ``organization_id`` foreign key. A department
cannot exist outside an organization, and no endpoint may reference a department
that belongs to a different organization than the caller's membership.

Department membership
---------------------
The association table ``department_memberships`` links a department to an
``OrganizationMembership``. The service layer MUST validate that the department
and the organization membership belong to the same organization before insert.

A user belonging to Organization A must never be able to attach an
Organization B membership to an Organization A department.

Inactive departments
--------------------
Inactive departments remain readable but cannot receive NEW member assignments.
Existing department memberships remain stored.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.department import Department, DepartmentMembership, DepartmentStatus
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.organization_role import OrganizationRole
from app.models.user import User


class DepartmentError(Exception):
    """Base exception for department management failures."""


class DepartmentNotFoundError(DepartmentError):
    """Raised when the department does not exist in the organization."""


class DuplicateDepartmentNameError(DepartmentError):
    """Raised when a department name is already used in the organization."""


class MembershipNotFoundError(DepartmentError):
    """Raised when the organization membership does not exist in the organization."""


class DepartmentInactiveError(DepartmentError):
    """Raised when trying to assign members to an inactive department."""


class DepartmentMembershipExistsError(DepartmentError):
    """Raised when the membership is already assigned to the department."""


class CrossOrganizationAssignmentError(DepartmentError):
    """Raised when attempting to assign a membership from a different organization."""


@dataclass(frozen=True)
class DepartmentMemberRecord:
    """A department membership together with the membership and user details."""
    department_membership: DepartmentMembership
    membership: OrganizationMembership
    user_id: uuid.UUID
    email: str
    first_name: str
    last_name: str | None
    role_id: uuid.UUID
    role_name: str
    role_is_system: bool
    membership_status: str
    joined_at: datetime
    is_email_verified: bool


def _require_organization(db: Session, organization_id: uuid.UUID) -> Organization:
    organization = db.get(Organization, organization_id)

    if organization is None:
        raise DepartmentNotFoundError("Organization not found.")

    return organization


def _require_department(
    db: Session,
    organization_id: uuid.UUID,
    department_id: uuid.UUID,
) -> Department:
    """Fetch a department, proving it belongs to this organization."""
    department = db.scalar(
        select(Department).where(
            Department.id == department_id,
            Department.organization_id == organization_id,
        )
    )

    if department is None:
        raise DepartmentNotFoundError("Department not found in this organization.")

    return department


def _require_organization_membership(
    db: Session,
    organization_id: uuid.UUID,
    membership_id: uuid.UUID,
) -> OrganizationMembership:
    """Fetch a membership, proving it belongs to this organization."""
    membership = db.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.id == membership_id,
            OrganizationMembership.organization_id == organization_id,
        )
    )

    if membership is None:
        raise MembershipNotFoundError("Member not found in this organization.")

    return membership


def _ensure_department_name_available(
    db: Session,
    organization_id: uuid.UUID,
    name: str,
    *,
    exclude_department_id: uuid.UUID | None = None,
) -> None:
    """Ensure the department name is unique within the organization."""
    existing_id = db.scalar(
        select(Department.id).where(
            Department.organization_id == organization_id,
            Department.name == name,
        )
    )

    if existing_id is None:
        return

    if exclude_department_id is not None and existing_id == exclude_department_id:
        return

    raise DuplicateDepartmentNameError(
        "A department with this name already exists in this organization."
    )


def create_department(
    db: Session,
    *,
    organization_id: uuid.UUID,
    name: str,
    description: str | None = None,
) -> Department:
    """Create a new department in the organization.

    The department starts with status ACTIVE. Uniqueness is enforced on
    (organization_id, name).
    """
    _require_organization(db, organization_id)
    _ensure_department_name_available(db, organization_id, name)

    department = Department(
        organization_id=organization_id,
        name=name,
        description=description,
        status=DepartmentStatus.ACTIVE,
    )
    db.add(department)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DuplicateDepartmentNameError(
            "A department with this name already exists in this organization."
        ) from exc
    except Exception:
        db.rollback()
        raise

    db.refresh(department)
    return department


def list_departments(
    db: Session,
    organization_id: uuid.UUID,
) -> list[Department]:
    """List all departments in the organization, including inactive ones.

    Ordered by name for stable pagination.
    """
    _require_organization(db, organization_id)

    return list(
        db.scalars(
            select(Department)
            .where(Department.organization_id == organization_id)
            .order_by(Department.name)
        ).all()
    )


def get_department(
    db: Session,
    organization_id: uuid.UUID,
    department_id: uuid.UUID,
) -> Department:
    """Get a single department by ID within the organization."""
    return _require_department(db, organization_id, department_id)


def update_department(
    db: Session,
    *,
    department: Department,
    fields_set: frozenset[str],
    name: str | None = None,
    description: str | None = None,
) -> Department:
    """Partially update a department.

    Only fields present in ``fields_set`` are applied. ``status`` is never
    accepted here; use ``transition_department_status`` for status changes.
    """
    if not fields_set:
        raise DepartmentError("At least one field must be provided for update.")

    if "name" in fields_set and name is None:
        raise DepartmentError("Department name cannot be null.")

    if "name" in fields_set:
        _ensure_department_name_available(
            db,
            department.organization_id,
            name,
            exclude_department_id=department.id,
        )
        department.name = name

    if "description" in fields_set:
        department.description = description

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DuplicateDepartmentNameError(
            "A department with this name already exists in this organization."
        ) from exc
    except Exception:
        db.rollback()
        raise

    db.refresh(department)
    return department


def transition_department_status(
    db: Session,
    *,
    department: Department,
    requested_status: DepartmentStatus,
) -> tuple[Department, bool]:
    """Transition a department between active and inactive.

    Returns the refreshed department and whether anything actually changed.
    Inactive departments remain readable but cannot receive new member assignments.
    """
    current_status = department.status

    if current_status == requested_status:
        return department, False

    if current_status == DepartmentStatus.ACTIVE:
        if requested_status == DepartmentStatus.INACTIVE:
            department.status = requested_status
            try:
                db.commit()
            except Exception:
                db.rollback()
                raise
            db.refresh(department)
            return department, True

        raise DepartmentError(
            f"Cannot transition an active department to '{requested_status.value}'."
        )

    if current_status == DepartmentStatus.INACTIVE:
        if requested_status == DepartmentStatus.ACTIVE:
            department.status = requested_status
            try:
                db.commit()
            except Exception:
                db.rollback()
                raise
            db.refresh(department)
            return department, True

        raise DepartmentError(
            f"Cannot transition an inactive department to '{requested_status.value}'."
        )

    raise DepartmentError(
        f"Transition from '{current_status.value}' to '{requested_status.value}' "
        "is not supported."
    )


def list_department_members(
    db: Session,
    organization_id: uuid.UUID,
    department_id: uuid.UUID,
) -> list[DepartmentMemberRecord]:
    """List all organization memberships assigned to a department.

    Returns detailed records including user and role information for the UI.
    """
    department = _require_department(db, organization_id, department_id)

    rows = db.execute(
        select(DepartmentMembership, OrganizationMembership)
        .join(
            OrganizationMembership,
            OrganizationMembership.id == DepartmentMembership.organization_membership_id,
        )
        .where(DepartmentMembership.department_id == department.id)
        .order_by(OrganizationMembership.created_at)
    ).all()

    records = []
    for dept_membership, membership in rows:
        user = db.get(User, membership.user_id)
        role = db.get(OrganizationRole, membership.organization_role_id)

        if user is None or role is None:
            continue

        records.append(
            DepartmentMemberRecord(
                department_membership=dept_membership,
                membership=membership,
                user_id=user.id,
                email=user.email,
                first_name=user.first_name,
                last_name=user.last_name,
                role_id=role.id,
                role_name=role.name,
                role_is_system=role.is_system,
                membership_status=membership.status.value,
                joined_at=membership.created_at,
                is_email_verified=user.is_email_verified,
            )
        )

    return records


def add_department_member(
    db: Session,
    *,
    organization_id: uuid.UUID,
    department_id: uuid.UUID,
    organization_membership_id: uuid.UUID,
) -> DepartmentMembership:
    """Assign an existing organization membership to a department.

    Validates that both the department and the membership belong to the same
    organization. Prevents duplicate assignments.
    """
    department = _require_department(db, organization_id, department_id)
    membership = _require_organization_membership(db, organization_id, organization_membership_id)

    if department.status == DepartmentStatus.INACTIVE:
        raise DepartmentInactiveError("Cannot add members to an inactive department.")

    existing = db.scalar(
        select(DepartmentMembership).where(
            DepartmentMembership.department_id == department.id,
            DepartmentMembership.organization_membership_id == membership.id,
        )
    )

    if existing is not None:
        raise DepartmentMembershipExistsError(
            "This member is already assigned to the department."
        )

    dept_membership = DepartmentMembership(
        department_id=department.id,
        organization_membership_id=membership.id,
    )
    db.add(dept_membership)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DepartmentMembershipExistsError(
            "This member is already assigned to the department."
        ) from exc
    except Exception:
        db.rollback()
        raise

    db.refresh(dept_membership)
    return dept_membership


def remove_department_member(
    db: Session,
    *,
    organization_id: uuid.UUID,
    department_id: uuid.UUID,
    membership_id: uuid.UUID,
) -> bool:
    """Remove an organization membership from a department.

    Returns True if a membership was removed, False if it wasn't assigned.
    Does NOT change the organization membership status or role.
    """
    department = _require_department(db, organization_id, department_id)

    dept_membership = db.scalar(
        select(DepartmentMembership).where(
            DepartmentMembership.department_id == department.id,
            DepartmentMembership.organization_membership_id == membership_id,
        )
    )

    if dept_membership is None:
        return False

    db.delete(dept_membership)

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    return True


def get_department_member_count(
    db: Session,
    department_id: uuid.UUID,
) -> int:
    """Count active memberships in a department."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(DepartmentMembership)
            .where(DepartmentMembership.department_id == department_id)
        )
        or 0
    )