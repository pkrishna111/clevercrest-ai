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
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole
from app.models.user import User


class DepartmentError(Exception):
    """Base exception for department management failures."""


class LeavePrimaryDepartmentForbiddenError(DepartmentError):
    """Raised when a user attempts to leave their primary department."""


class DepartmentAccessForbiddenError(DepartmentError):
    """Raised when a user is not permitted to access a department resource."""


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
    email: str | None
    first_name: str
    last_name: str | None
    role_id: uuid.UUID
    role_name: str
    role_is_system: bool
    membership_status: str
    joined_at: datetime
    is_email_verified: bool | None
    is_primary: bool = False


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
    current_user_id: uuid.UUID | None = None,
) -> Department:
    """Create a new department in the organization.

    The department starts with status ACTIVE. Uniqueness is enforced on
    (organization_id, name).
    When created by a user, the creator is automatically assigned:
    - primary if they have no primary department,
    - secondary if they already have a primary department.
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
    db.flush()

    # Automatic creator assignment
    if current_user_id is not None:
        creator_membership = db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == current_user_id,
            )
        )
        if creator_membership is not None:
            existing_primary = db.scalar(
                select(DepartmentMembership.id)
                .join(Department, Department.id == DepartmentMembership.department_id)
                .where(
                    Department.organization_id == organization_id,
                    DepartmentMembership.organization_membership_id == creator_membership.id,
                    DepartmentMembership.is_primary.is_(True),
                )
                .limit(1)
            )
            is_primary = existing_primary is None
            db.add(
                DepartmentMembership(
                    department_id=department.id,
                    organization_membership_id=creator_membership.id,
                    is_primary=is_primary,
                )
            )

    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="department.created",
            resource_type="department",
            resource_id=str(department.id),
            resource_name=department.name,
            details=f"Created department '{department.name}'.",
            outcome="success",
        )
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
    *,
    assigned_membership_id: uuid.UUID | None = None,
    actor_membership: OrganizationMembership | None = None,
) -> list[Department]:
    """List departments in the organization with pre-aggregated member counts.

    - If caller is an Owner or Admin (or actor_membership is None):
      Returns all departments (both active and inactive) unless filtered.
    - If caller is a regular member / viewer / custom role without departments.manage:
      Returns only active departments assigned to that member.
    """
    _require_organization(db, organization_id)

    from app.models.user import UserStatus
    from app.services.members_service import is_organization_admin_or_owner

    member_count_subq = (
        select(
            DepartmentMembership.department_id,
            func.count(func.distinct(DepartmentMembership.organization_membership_id)).label("member_count"),
        )
        .join(
            OrganizationMembership,
            OrganizationMembership.id == DepartmentMembership.organization_membership_id,
        )
        .join(User, User.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.status == OrganizationMembershipStatus.ACTIVE,
            User.status == UserStatus.ACTIVE,
        )
        .group_by(DepartmentMembership.department_id)
        .subquery()
    )

    stmt = (
        select(
            Department,
            func.coalesce(member_count_subq.c.member_count, 0).label("member_count"),
        )
        .outerjoin(member_count_subq, member_count_subq.c.department_id == Department.id)
        .where(Department.organization_id == organization_id)
    )

    is_admin = True
    if actor_membership is not None:
        is_admin = is_organization_admin_or_owner(db, organization_id, actor_membership)

    if assigned_membership_id is not None:
        stmt = stmt.join(
            DepartmentMembership,
            DepartmentMembership.department_id == Department.id,
        ).where(
            DepartmentMembership.organization_membership_id == assigned_membership_id,
            Department.status == DepartmentStatus.ACTIVE,
        )
    elif actor_membership is not None and not is_admin:
        stmt = stmt.join(
            DepartmentMembership,
            DepartmentMembership.department_id == Department.id,
        ).where(
            DepartmentMembership.organization_membership_id == actor_membership.id,
            Department.status == DepartmentStatus.ACTIVE,
        )

    results = db.execute(stmt.order_by(Department.name.asc())).all()
    departments = []
    for dept, count in results:
        dept.member_count = int(count)
        departments.append(dept)

    return departments

def list_permitted_departments(
    db: Session,
    membership: OrganizationMembership,
) -> list[Department]:
    """List departments visible/permitted to this member with pre-aggregated member counts."""
    return list_departments(
        db,
        membership.organization_id,
        actor_membership=membership,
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
    current_user_id: uuid.UUID | None = None,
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
        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=department.organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="department.updated",
            resource_type="department",
            resource_id=str(department.id),
            resource_name=department.name,
            details=f"Updated department '{department.name}' fields: {', '.join(sorted(fields_set))}.",
            outcome="success",
        )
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
    current_user_id: uuid.UUID | None = None,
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
                from app.services.audit_service import record_audit_event, resolve_actor
                actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
                record_audit_event(
                    db=db,
                    organization_id=department.organization_id,
                    actor_user_id=actor_id,
                    actor_name=actor_name,
                    action="department.status_changed",
                    resource_type="department",
                    resource_id=str(department.id),
                    resource_name=department.name,
                    details=f"Changed status of department '{department.name}' from '{current_status.value}' to '{requested_status.value}'.",
                    outcome="success",
                )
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
                from app.services.audit_service import record_audit_event, resolve_actor
                actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
                record_audit_event(
                    db=db,
                    organization_id=department.organization_id,
                    actor_user_id=actor_id,
                    actor_name=actor_name,
                    action="department.status_changed",
                    resource_type="department",
                    resource_id=str(department.id),
                    resource_name=department.name,
                    details=f"Changed status of department '{department.name}' from '{current_status.value}' to '{requested_status.value}'.",
                    outcome="success",
                )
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
    actor_membership: OrganizationMembership | None = None,
) -> list[DepartmentMemberRecord]:
    """List all organization memberships assigned to a department.

    If actor_membership is provided:
    - Must be Owner/Admin OR have an active assignment in this department.
    - If not, raises DepartmentAccessForbiddenError.
    - If regular caller, colleagues' emails and verification statuses are masked.
    """
    department = _require_department(db, organization_id, department_id)

    is_admin = True
    if actor_membership is not None:
        from app.services.members_service import is_organization_admin_or_owner
        is_admin = is_organization_admin_or_owner(db, organization_id, actor_membership)
        if not is_admin:
            has_assignment = db.scalar(
                select(DepartmentMembership.id).where(
                    DepartmentMembership.department_id == department.id,
                    DepartmentMembership.organization_membership_id == actor_membership.id,
                ).limit(1)
            )
            if not has_assignment:
                raise DepartmentAccessForbiddenError(
                    "You do not have permission to view members of this department."
                )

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
    actor_id = actor_membership.id if actor_membership is not None else None

    for dept_membership, membership in rows:
        user = db.get(User, membership.user_id)
        role = db.get(OrganizationRole, membership.organization_role_id)

        if user is None or role is None:
            continue

        mask = not is_admin and (membership.id != actor_id)

        records.append(
            DepartmentMemberRecord(
                department_membership=dept_membership,
                membership=membership,
                user_id=user.id,
                email=None if mask else user.email,
                first_name=user.first_name,
                last_name=user.last_name,
                role_id=role.id,
                role_name=role.name,
                role_is_system=role.is_system,
                membership_status=membership.status.value,
                joined_at=membership.created_at,
                is_email_verified=None if mask else user.is_email_verified,
                is_primary=bool(dept_membership.is_primary),
            )
        )

    return records


def add_department_member(
    db: Session,
    *,
    organization_id: uuid.UUID,
    department_id: uuid.UUID,
    organization_membership_id: uuid.UUID,
    current_user_id: uuid.UUID | None = None,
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

    # Determine primary status: if the member has no existing department
    # assignments in this organization, this first one becomes primary.
    # Otherwise, it is added as secondary (is_primary = False).
    existing_count = int(
        db.scalar(
            select(func.count())
            .select_from(DepartmentMembership)
            .join(Department, Department.id == DepartmentMembership.department_id)
            .where(
                Department.organization_id == organization_id,
                DepartmentMembership.organization_membership_id == membership.id,
            )
        )
        or 0
    )
    is_primary = (existing_count == 0)

    dept_membership = DepartmentMembership(
        department_id=department.id,
        organization_membership_id=membership.id,
        is_primary=is_primary,
    )
    db.add(dept_membership)

    target_user = membership.user if hasattr(membership, "user") and membership.user else db.get(User, membership.user_id)
    target_name = f"{target_user.first_name} {target_user.last_name or ''}".strip() if target_user else "Member"
    target_email = target_user.email if target_user else ""

    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        from app.services.notification_service import create_notification
        actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="department.member_added",
            resource_type="department",
            resource_id=str(department.id),
            resource_name=department.name,
            details=f"Added member {target_name} ({target_email}) to department '{department.name}' (primary={is_primary}).",
            outcome="success",
        )
        create_notification(
            db=db,
            organization_id=organization_id,
            user_id=membership.user_id,
            type="department",
            tone="neutral",
            title="Department Assignment",
            message=f"You have been assigned to the '{department.name}' department.",
        )
    except Exception:
        pass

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


def set_primary_department(
    db: Session,
    *,
    organization_id: uuid.UUID,
    department_id: uuid.UUID,
    organization_membership_id: uuid.UUID,
    current_user_id: uuid.UUID | None = None,
) -> DepartmentMembership:
    """Set a specific department as primary for an organization member.

    The member must already belong to the specified department.
    Any existing primary assignment for this member is cleared.
    """
    department = _require_department(db, organization_id, department_id)
    membership = _require_organization_membership(db, organization_id, organization_membership_id)

    target_membership = db.scalar(
        select(DepartmentMembership)
        .where(
            DepartmentMembership.department_id == department.id,
            DepartmentMembership.organization_membership_id == membership.id,
        )
    )
    if target_membership is None:
        raise MembershipNotFoundError(
            "This member is not assigned to the department."
        )

    # Clear existing primary flag for any other department of this member in this organization
    existing_primaries = db.scalars(
        select(DepartmentMembership)
        .join(Department, Department.id == DepartmentMembership.department_id)
        .where(
            Department.organization_id == organization_id,
            DepartmentMembership.organization_membership_id == membership.id,
            DepartmentMembership.is_primary.is_(True),
            DepartmentMembership.id != target_membership.id,
        )
    ).all()
    for pm in existing_primaries:
        pm.is_primary = False
    db.flush()

    target_membership.is_primary = True

    target_user = membership.user if hasattr(membership, "user") and membership.user else db.get(User, membership.user_id)
    target_name = f"{target_user.first_name} {target_user.last_name or ''}".strip() if target_user else "Member"

    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        from app.services.notification_service import create_notification
        actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="department.primary_set",
            resource_type="department",
            resource_id=str(department.id),
            resource_name=department.name,
            details=f"Set department '{department.name}' as primary for member {target_name}.",
            outcome="success",
        )
        create_notification(
            db=db,
            organization_id=organization_id,
            user_id=membership.user_id,
            type="department",
            tone="neutral",
            title="Primary Department Updated",
            message=f"Your primary department has been set to '{department.name}'.",
        )
    except Exception:
        pass

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(target_membership)
    return target_membership


def remove_department_member(
    db: Session,
    *,
    organization_id: uuid.UUID,
    department_id: uuid.UUID,
    membership_id: uuid.UUID,
    current_user_id: uuid.UUID | None = None,
) -> bool:
    """Remove an organization membership from a department.

    If the removed assignment was primary, promote the member's oldest
    remaining secondary department to primary.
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

    was_primary = bool(dept_membership.is_primary)

    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        from app.services.notification_service import create_notification
        org_mem = db.get(OrganizationMembership, membership_id)
        target_user = (org_mem.user if hasattr(org_mem, "user") and org_mem.user else db.get(User, org_mem.user_id)) if org_mem else None
        target_name = f"{target_user.first_name} {target_user.last_name or ''}".strip() if target_user else "Member"
        actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="department.member_removed",
            resource_type="department",
            resource_id=str(department.id),
            resource_name=department.name,
            details=f"Removed member {target_name} from department '{department.name}'.",
            outcome="success",
        )
        if org_mem:
            create_notification(
                db=db,
                organization_id=organization_id,
                user_id=org_mem.user_id,
                type="department",
                tone="negative",
                title="Department Assignment Removed",
                message=f"You have been removed from the '{department.name}' department.",
            )
    except Exception:
        pass
    db.delete(dept_membership)
    db.flush()

    if was_primary:
        next_primary = db.scalar(
            select(DepartmentMembership)
            .join(Department, Department.id == DepartmentMembership.department_id)
            .where(
                Department.organization_id == organization_id,
                DepartmentMembership.organization_membership_id == membership_id,
            )
            .order_by(
                DepartmentMembership.created_at.asc(),
                DepartmentMembership.id.asc(),
            )
        )
        if next_primary is not None:
            next_primary.is_primary = True

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    return True


def leave_department(
    db: Session,
    *,
    organization_id: uuid.UUID,
    department_id: uuid.UUID,
    actor_membership: OrganizationMembership,
) -> Department:
    """Allow an active member to leave their secondary department.

    Leaving primary department is refused with LeavePrimaryDepartmentForbiddenError (409 Conflict).
    """
    department = _require_department(db, organization_id, department_id)

    dept_membership = db.scalar(
        select(DepartmentMembership).where(
            DepartmentMembership.department_id == department.id,
            DepartmentMembership.organization_membership_id == actor_membership.id,
        )
    )

    if dept_membership is None:
        raise MembershipNotFoundError("You are not a member of this department.")

    if dept_membership.is_primary:
        raise LeavePrimaryDepartmentForbiddenError(
            "Cannot leave your primary department. A primary department cannot be abandoned "
            "and must be changed or reassigned by an administrator."
        )

    db.delete(dept_membership)

    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, actor_membership.user_id, fallback_name="Member")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="department.member_left",
            resource_type="department",
            resource_id=str(department.id),
            resource_name=department.name,
            details=f"Member '{actor_name}' left secondary department '{department.name}'.",
            outcome="success",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return department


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


def get_member_primary_department(
    db: Session,
    membership_id: uuid.UUID,
) -> Department | None:
    """Return the primary department of an organization membership, if assigned."""
    return db.scalar(
        select(Department)
        .join(
            DepartmentMembership,
            DepartmentMembership.department_id == Department.id,
        )
        .where(
            DepartmentMembership.organization_membership_id == membership_id,
            DepartmentMembership.is_primary.is_(True),
        )
    )
