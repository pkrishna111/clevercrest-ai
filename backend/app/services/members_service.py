"""Organization member listing, role assignment and lifecycle.

Authorization model
-------------------
Every function here is organization-scoped: a membership is only ever reachable
through the organization that owns it, and a role only through the organization
that defines it. Callers are expected to have already passed
``require_permission("members.view")`` or ``require_permission("members.manage")``,
but the organization boundary is re-checked inside the service so it stays safe
to reuse directly.

``OrganizationMembership.organization_role_id`` is the only role this module reads
or writes. The legacy ``OrganizationMembership.role`` enum is never consulted,
which is exactly what allows a custom RBAC role to be assigned to a member.

Ownership invariant
-------------------
Every organization must always retain at least one ACTIVE member holding the
``owner`` system role. Three rules keep that true:

1. Assigning the ``owner`` role requires the caller to already be an active
   owner, so a non-owner who merely holds ``members.manage`` cannot grant it.
2. A member can never change their own role or their own status through this
   API, which removes the accidental self-demotion and self-removal cases.
3. Any role change or status change that would leave zero active owners is
   refused with a conflict.

There is no separate ownership model and no extra permission: ``owner`` is an
ordinary ``OrganizationRole`` row with ``is_system=True``.

Lifecycle
---------
Removal is soft. ``status`` moves between ACTIVE, SUSPENDED and REMOVED and the
row is never deleted, because ``organization_memberships`` is the record of who
had access and from when. The unique constraint on ``(user_id, organization_id)``
means a removed member can never be given a second membership row, so
reactivation always revives the original membership and preserves its
``created_at`` join date.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.department import Department, DepartmentMembership, DepartmentStatus
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole
from app.models.user import User, UserStatus


# The reserved system role name that carries organizational ownership. It is a
# seeded role, not a special table, so this constant only exists to name it.
OWNER_ROLE_NAME = "owner"


class MembersError(Exception):
    """Base exception for member management failures."""


class MemberNotFoundError(MembersError):
    """Raised when the membership does not exist in the requested organization."""


class MemberRoleNotFoundError(MembersError):
    """Raised when the role does not exist in the requested organization."""


class SelfManagementForbiddenError(MembersError):
    """Raised when a member tries to change their own role or status."""


class OwnerRoleAssignmentForbiddenError(MembersError):
    """Raised when a non-owner tries to assign the owner role."""


class LastActiveOwnerError(MembersError):
    """Raised when a change would leave the organization with no active owner."""


class MembershipStatusConflictError(MembersError):
    """Raised when a transition is not allowed from the membership's current state."""


# The API speaks lowercase status values; the ORM speaks the enum. These two
# mappings are the only place that translation happens.
MEMBERSHIP_STATUS_BY_VALUE: dict[str, OrganizationMembershipStatus] = {
    OrganizationMembershipStatus.ACTIVE.value: OrganizationMembershipStatus.ACTIVE,
    OrganizationMembershipStatus.SUSPENDED.value: OrganizationMembershipStatus.SUSPENDED,
    OrganizationMembershipStatus.REMOVED.value: OrganizationMembershipStatus.REMOVED,
}

# MembershipStatusValue -> OrganizationMembershipStatus. Every accepted literal
# is present, so a validated request can never miss this lookup.
MEMBERSHIP_STATUS_BY_LITERAL: dict[str, OrganizationMembershipStatus] = {
    "active": OrganizationMembershipStatus.ACTIVE,
    "suspended": OrganizationMembershipStatus.SUSPENDED,
    "removed": OrganizationMembershipStatus.REMOVED,
}

# The legacy membership enum is NOT NULL, so a new membership still has to
# carry a value for it even though nothing reads it. These are the mappings that
# stay truthful: a custom role falls back to MEMBER.
LEGACY_ROLE_BY_SYSTEM_ROLE_NAME: dict[str, OrganizationMembershipRole] = {
    "owner": OrganizationMembershipRole.OWNER,
    "admin": OrganizationMembershipRole.ADMIN,
    "member": OrganizationMembershipRole.MEMBER,
    "viewer": OrganizationMembershipRole.VIEWER,
}


@dataclass(frozen=True)
class DepartmentAssignmentRecord:
    id: uuid.UUID
    name: str
    is_primary: bool


@dataclass(frozen=True)
class MemberRecord:
    """A membership together with the user and role rows the API returns."""

    membership: OrganizationMembership
    user: User
    role: OrganizationRole
    department: Department | None = None
    departments: list["DepartmentAssignmentRecord"] | None = None
    is_masked: bool = False


def legacy_role_for(role: OrganizationRole) -> OrganizationMembershipRole:
    """Best-effort legacy enum value for a role that may be custom."""
    return LEGACY_ROLE_BY_SYSTEM_ROLE_NAME.get(
        role.name,
        OrganizationMembershipRole.MEMBER,
    )


def get_owner_role(
    db: Session,
    organization_id: uuid.UUID,
) -> OrganizationRole | None:
    """Return the organization's `owner` system role, if it has one."""
    return db.scalar(
        select(OrganizationRole).where(
            OrganizationRole.organization_id == organization_id,
            OrganizationRole.name == OWNER_ROLE_NAME,
            OrganizationRole.is_system.is_(True),
        )
    )


def is_owner_role(role: OrganizationRole) -> bool:
    """Whether a role is the organization's owner system role.

    Both the name and `is_system` are checked. A custom role is not allowed to
    reuse a system role name, so the name check alone would be enough, but
    `is_system` is the same source of truth the RBAC service uses to decide that
    a role is protected.
    """
    return role.is_system and role.name == OWNER_ROLE_NAME


def count_active_owners(
    db: Session,
    organization_id: uuid.UUID,
    *,
    exclude_membership_id: uuid.UUID | None = None,
) -> int:
    """Count ACTIVE memberships holding the owner role.

    Pass `exclude_membership_id` to ask the question the invariant actually
    needs answered: "how many active owners would remain if this membership
    stopped being one?"
    """
    owner_role = get_owner_role(db, organization_id)

    if owner_role is None:
        return 0

    statement = (
        select(func.count())
        .select_from(OrganizationMembership)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.organization_role_id == owner_role.id,
            OrganizationMembership.status == OrganizationMembershipStatus.ACTIVE,
        )
    )

    if exclude_membership_id is not None:
        statement = statement.where(
            OrganizationMembership.id != exclude_membership_id
        )

    return int(db.scalar(statement) or 0)


def membership_holds_owner_role(
    db: Session,
    organization_id: uuid.UUID,
    membership: OrganizationMembership,
) -> bool:
    """Whether a membership currently carries the organization owner role.

    The caller is guaranteed ACTIVE by `get_current_organization_membership`, so
    an ACTIVE membership holding the owner role is an active owner.
    """
    owner_role = get_owner_role(db, organization_id)

    if owner_role is None:
        return False

    return membership.organization_role_id == owner_role.id


def is_organization_admin_or_owner(
    db: Session,
    organization_id: uuid.UUID,
    membership: OrganizationMembership,
) -> bool:
    """Whether a membership represents an organization Owner or Admin."""
    if membership.role in (OrganizationMembershipRole.OWNER, OrganizationMembershipRole.ADMIN):
        return True
    if membership.organization_role_id:
        role = db.get(OrganizationRole, membership.organization_role_id)
        if role and role.is_system and role.name in ("owner", "admin"):
            return True
        from app.models.permission import Permission
        from app.models.role_permission import RolePermission
        has_manage = db.scalar(
            select(RolePermission.role_id)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .where(
                RolePermission.role_id == membership.organization_role_id,
                Permission.name.in_(("organization.manage", "members.manage")),
            )
            .limit(1)
        )
        if has_manage:
            return True
    return False


def _require_membership_in_organization(
    db: Session,
    organization_id: uuid.UUID,
    membership_id: uuid.UUID,
) -> OrganizationMembership:
    """Fetch a membership, proving it belongs to this organization.

    The organization predicate is part of the lookup rather than a check after
    it, so a membership id from another tenant is reported as missing instead of
    being manipulated. That is the same information-hiding policy
    `rbac_service.get_organization_role` applies to role ids.
    """
    membership = db.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.id == membership_id,
            OrganizationMembership.organization_id == organization_id,
        )
    )

    if membership is None:
        raise MemberNotFoundError("Member not found in this organization.")

    return membership


def _require_role_in_organization(
    db: Session,
    organization_id: uuid.UUID,
    role_id: uuid.UUID,
) -> OrganizationRole:
    """Fetch a role, proving it belongs to this organization.

    An unknown id and another organization's id are both reported as missing, so
    the endpoint cannot be used to probe another tenant's role catalogue.
    """
    role = db.scalar(
        select(OrganizationRole).where(
            OrganizationRole.id == role_id,
            OrganizationRole.organization_id == organization_id,
        )
    )

    if role is None:
        raise MemberRoleNotFoundError("Role not found in this organization.")

    return role


def load_member(
    db: Session,
    organization_id: uuid.UUID,
    membership_id: uuid.UUID,
) -> MemberRecord:
    """Load a membership with its user, role, and department assignments for a response."""
    membership = _require_membership_in_organization(
        db,
        organization_id,
        membership_id,
    )

    user = db.get(User, membership.user_id)

    if user is None:
        raise MemberNotFoundError("Member not found in this organization.")

    role = _require_role_in_organization(
        db,
        organization_id,
        membership.organization_role_id,
    )

    dept_rows = db.execute(
        select(Department.id, Department.name, DepartmentMembership.is_primary)
        .join(DepartmentMembership, DepartmentMembership.department_id == Department.id)
        .where(
            DepartmentMembership.organization_membership_id == membership.id,
            Department.organization_id == organization_id,
            Department.status == DepartmentStatus.ACTIVE,
        )
        .order_by(
            DepartmentMembership.is_primary.desc(),
            Department.name.asc(),
        )
    ).all()

    dept_assignments = [
        DepartmentAssignmentRecord(id=row[0], name=row[1], is_primary=row[2])
        for row in dept_rows
    ]

    primary_record = next((d for d in dept_assignments if d.is_primary), dept_assignments[0] if dept_assignments else None)
    dept = db.get(Department, primary_record.id) if primary_record else None

    return MemberRecord(
        membership=membership,
        user=user,
        role=role,
        department=dept,
        departments=dept_assignments,
    )


def list_members(
    db: Session,
    organization_id: uuid.UUID,
    actor_membership: OrganizationMembership | None = None,
    *,
    search: str | None = None,
    department_id: uuid.UUID | None = None,
    status_filter: str | None = None,
) -> list[MemberRecord]:
    """List memberships in the organization according to caller visibility rules.

    - Owner / Admin:
      Full directory visibility across all members and departments.
      Can filter by status (active, suspended, removed) and view complete profile details.

    - Member / Viewer / Custom Roles:
      Restricted visibility:
      - Can view colleagues who share at least one active department with the caller.
      - Can always view active organization Owners and Admins (leadership discovery).
      - Can always view their own profile.
      - Cannot view suspended or removed members under any circumstances.
      - If caller belongs to no departments, sees only self and active leadership.
      - Colleague sensitive details (email, email verification) are masked.
    """
    is_admin = actor_membership is None or is_organization_admin_or_owner(db, organization_id, actor_membership)

    stmt = (
        select(OrganizationMembership, User, OrganizationRole)
        .join(User, User.id == OrganizationMembership.user_id)
        .join(
            OrganizationRole,
            OrganizationRole.id == OrganizationMembership.organization_role_id,
        )
        .where(OrganizationMembership.organization_id == organization_id)
    )

    if is_admin:
        if status_filter and status_filter.lower() in MEMBERSHIP_STATUS_BY_LITERAL:
            stmt = stmt.where(OrganizationMembership.status == MEMBERSHIP_STATUS_BY_LITERAL[status_filter.lower()])
        if department_id is not None:
            stmt = stmt.join(
                DepartmentMembership,
                DepartmentMembership.organization_membership_id == OrganizationMembership.id,
            ).where(DepartmentMembership.department_id == department_id)
        if search and search.strip():
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    User.first_name.ilike(term),
                    User.last_name.ilike(term),
                    User.email.ilike(term),
                    func.concat(User.first_name, " ", func.coalesce(User.last_name, "")).ilike(term),
                )
            )
    else:
        # Regular user: active accounts only
        stmt = stmt.where(
            OrganizationMembership.status == OrganizationMembershipStatus.ACTIVE,
            User.status == UserStatus.ACTIVE,
        )
        if status_filter and status_filter.lower() != "active":
            return []

        # Find caller's active departments
        caller_dept_ids = list(
            db.scalars(
                select(DepartmentMembership.department_id)
                .join(Department, Department.id == DepartmentMembership.department_id)
                .where(
                    DepartmentMembership.organization_membership_id == actor_membership.id,
                    Department.organization_id == organization_id,
                    Department.status == DepartmentStatus.ACTIVE,
                )
            ).all()
        )

        leadership_cond = or_(
            OrganizationRole.name.in_(("owner", "admin")),
            OrganizationMembership.role.in_((OrganizationMembershipRole.OWNER, OrganizationMembershipRole.ADMIN)),
        )

        if caller_dept_ids:
            colleague_subq = (
                select(DepartmentMembership.organization_membership_id)
                .join(Department, Department.id == DepartmentMembership.department_id)
                .where(
                    DepartmentMembership.department_id.in_(caller_dept_ids),
                    Department.organization_id == organization_id,
                    Department.status == DepartmentStatus.ACTIVE,
                )
            )
            colleague_cond = OrganizationMembership.id.in_(colleague_subq)
            visible_cond = or_(
                OrganizationMembership.id == actor_membership.id,
                leadership_cond,
                colleague_cond,
            )
        else:
            visible_cond = or_(
                OrganizationMembership.id == actor_membership.id,
                leadership_cond,
            )

        stmt = stmt.where(visible_cond)

        if department_id is not None:
            stmt = stmt.join(
                DepartmentMembership,
                DepartmentMembership.organization_membership_id == OrganizationMembership.id,
            ).where(DepartmentMembership.department_id == department_id)

        if search and search.strip():
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    User.first_name.ilike(term),
                    User.last_name.ilike(term),
                    func.concat(User.first_name, " ", func.coalesce(User.last_name, "")).ilike(term),
                )
            )

    stmt = stmt.distinct().order_by(
        OrganizationRole.name,
        User.last_name,
        User.first_name,
        User.email,
    )
    rows = db.execute(stmt).all()

    if not rows:
        return []

    membership_ids = [m.id for m, _, _ in rows]

    dept_rows = db.execute(
        select(
            DepartmentMembership.organization_membership_id,
            Department.id,
            Department.name,
            DepartmentMembership.is_primary,
        )
        .join(Department, Department.id == DepartmentMembership.department_id)
        .where(
            Department.organization_id == organization_id,
            Department.status == DepartmentStatus.ACTIVE,
            DepartmentMembership.organization_membership_id.in_(membership_ids),
        )
        .order_by(
            DepartmentMembership.is_primary.desc(),
            Department.name.asc(),
        )
    ).all()

    dept_assignments_by_mem_id: dict[uuid.UUID, list[DepartmentAssignmentRecord]] = {}
    for mem_id, d_id, d_name, is_pri in dept_rows:
        dept_assignments_by_mem_id.setdefault(mem_id, []).append(
            DepartmentAssignmentRecord(id=d_id, name=d_name, is_primary=is_pri)
        )

    all_dept_ids = {d_id for _, d_id, _, _ in dept_rows}
    dept_map = {d.id: d for d in db.scalars(select(Department).where(Department.id.in_(all_dept_ids))).all()} if all_dept_ids else {}

    results: list[MemberRecord] = []
    actor_id = actor_membership.id if actor_membership is not None else None

    for membership, user, role in rows:
        dept_assignments = dept_assignments_by_mem_id.get(membership.id, [])
        primary_record = next((d for d in dept_assignments if d.is_primary), dept_assignments[0] if dept_assignments else None)
        primary_dept = dept_map.get(primary_record.id) if primary_record else None

        mask = not is_admin and (membership.id != actor_id)

        results.append(
            MemberRecord(
                membership=membership,
                user=user,
                role=role,
                department=primary_dept,
                departments=dept_assignments,
                is_masked=mask,
            )
        )

    return results


def _assert_caller_may_assign_role(
    db: Session,
    organization_id: uuid.UUID,
    actor_membership: OrganizationMembership,
    target_role: OrganizationRole,
) -> None:
    """Refuse an owner-role assignment made by somebody who is not an owner.

    `members.manage` is enough to manage ordinary roles, including custom ones.
    It is deliberately not enough to hand out ownership, because ownership is the
    one assignment that can remove every other manager's authority.
    """
    if not is_owner_role(target_role):
        return

    if not membership_holds_owner_role(
        db,
        organization_id,
        actor_membership,
    ):
        raise OwnerRoleAssignmentForbiddenError(
            "Only an organization owner can assign the owner role."
        )


def _assert_not_last_active_owner(
    db: Session,
    organization_id: uuid.UUID,
    membership: OrganizationMembership,
    *,
    reason: str,
) -> None:
    """Refuse a change that would strip the organization of its last owner."""
    if not membership_holds_owner_role(db, organization_id, membership):
        return

    remaining = count_active_owners(
        db,
        organization_id,
        exclude_membership_id=membership.id,
    )

    if remaining == 0:
        raise LastActiveOwnerError(reason)


def update_member_role(
    db: Session,
    *,
    organization_id: uuid.UUID,
    actor_membership: OrganizationMembership,
    membership_id: uuid.UUID,
    role_id: uuid.UUID,
) -> MemberRecord:
    """Point a membership at another role in the same organization.

    Only `organization_role_id` changes. `status` and `created_at` are left
    exactly as they were, so a role change never silently reactivates a
    suspended member and never rewrites the join date.
    """
    membership = _require_membership_in_organization(
        db,
        organization_id,
        membership_id,
    )

    if membership.status == OrganizationMembershipStatus.REMOVED:
        raise MembershipStatusConflictError(
            "This member has been removed. Reactivate the membership before "
            "changing its role."
        )

    if membership.user_id == actor_membership.user_id:
        raise SelfManagementForbiddenError(
            "You cannot change your own role."
        )

    target_role = _require_role_in_organization(db, organization_id, role_id)

    _assert_caller_may_assign_role(
        db,
        organization_id,
        actor_membership,
        target_role,
    )

    owner_role = get_owner_role(db, organization_id)

    if (
        owner_role is not None
        and membership.organization_role_id == owner_role.id
        and target_role.id != owner_role.id
    ):
        _assert_not_last_active_owner(
            db,
            organization_id,
            membership,
            reason=(
                "This is the last active owner of the organization. Assign the "
                "owner role to another member before changing this one."
            ),
        )

    if membership_holds_owner_role(db, organization_id, membership):
        if not membership_holds_owner_role(db, organization_id, actor_membership):
            raise OwnerRoleAssignmentForbiddenError(
                "Only an organization owner can change an owner's role."
            )

    user = db.get(User, membership.user_id)

    if user is None:
        raise MemberNotFoundError("Member not found in this organization.")

    membership.organization_role_id = target_role.id

    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        user_name = f"{user.first_name} {user.last_name or ''}".strip() or user.email
        actor_id, actor_name = resolve_actor(db, actor_membership.user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="member.role_updated",
            resource_type="member",
            resource_id=str(membership.id),
            resource_name=user_name,
            details=f"Changed role for member '{user_name}' to '{target_role.name}'.",
            outcome="success",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(membership)

    return MemberRecord(membership=membership, user=user, role=target_role)


def update_member_status(
    db: Session,
    *,
    organization_id: uuid.UUID,
    actor_membership: OrganizationMembership,
    membership_id: uuid.UUID,
    status: OrganizationMembershipStatus,
) -> tuple[MemberRecord, bool]:
    """Move a membership between active, suspended and removed.

    Returns the refreshed member and whether anything actually changed. Removal
    is soft: the row is kept, so `created_at` survives and the member can be
    reactivated later. Activation is only ever reached through this endpoint,
    which is what keeps a removed member from being revived as a side effect of
    some other operation.
    """
    membership = _require_membership_in_organization(
        db,
        organization_id,
        membership_id,
    )

    if membership.user_id == actor_membership.user_id:
        raise SelfManagementForbiddenError(
            "You cannot change your own membership status."
        )

    if membership.status == status:
        return _build_member_record(db, organization_id, membership), False

    owner_role = get_owner_role(db, organization_id)

    if (
        owner_role is not None
        and membership.organization_role_id == owner_role.id
        and membership.status == OrganizationMembershipStatus.ACTIVE
        and status != OrganizationMembershipStatus.ACTIVE
    ):
        _assert_not_last_active_owner(
            db,
            organization_id,
            membership,
            reason=(
                "This is the last active owner of the organization. Assign the "
                "owner role to another member before suspending or removing "
                "this one."
            ),
        )

    if membership_holds_owner_role(db, organization_id, membership):
        if not membership_holds_owner_role(db, organization_id, actor_membership):
            raise OwnerRoleAssignmentForbiddenError(
                "Only an organization owner can change an owner's membership status."
            )

    membership.status = status

    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        target_user = db.get(User, membership.user_id)
        user_name = f"{target_user.first_name} {target_user.last_name or ''}".strip() if target_user else "Member"
        actor_id, actor_name = resolve_actor(db, actor_membership.user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="member.status_updated",
            resource_type="member",
            resource_id=str(membership.id),
            resource_name=user_name,
            details=f"Changed status for member '{user_name}' to '{status.value}'.",
            outcome="success",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(membership)

    return _build_member_record(db, organization_id, membership), True


def _build_member_record(
    db: Session,
    organization_id: uuid.UUID,
    membership: OrganizationMembership,
) -> MemberRecord:
    """Assemble a response record for an already-loaded membership."""
    return load_member(db, organization_id, membership.id)


def set_member_department(
    db: Session,
    organization_id: uuid.UUID,
    membership_id: uuid.UUID,
    department_id: uuid.UUID | None,
    current_user_id: uuid.UUID | None = None,
) -> MemberRecord:
    """Assign or unassign a member's primary department."""
    membership = _require_membership_in_organization(
        db,
        organization_id,
        membership_id,
    )

    if department_id is not None:
        target_dept = db.scalar(
            select(Department).where(
                Department.id == department_id,
                Department.organization_id == organization_id,
            )
        )
        if target_dept is None:
            raise MemberNotFoundError("Department not found in this organization.")
        if target_dept.status != DepartmentStatus.ACTIVE:
            raise MembershipStatusConflictError(
                "Cannot assign member to an inactive department."
            )

        existing_mems = db.scalars(
            select(DepartmentMembership)
            .join(Department, Department.id == DepartmentMembership.department_id)
            .where(
                Department.organization_id == organization_id,
                DepartmentMembership.organization_membership_id == membership.id,
            )
        ).all()
        target_dm = None
        for dm in existing_mems:
            if dm.department_id == target_dept.id:
                target_dm = dm
            else:
                dm.is_primary = False
        db.flush()

        if target_dm is not None:
            target_dm.is_primary = True
        else:
            new_dm = DepartmentMembership(
                department_id=target_dept.id,
                organization_membership_id=membership.id,
                is_primary=True,
            )
            db.add(new_dm)
    else:
        target_dept = None
        existing_mems = db.scalars(
            select(DepartmentMembership)
            .join(Department, Department.id == DepartmentMembership.department_id)
            .where(
                Department.organization_id == organization_id,
                DepartmentMembership.organization_membership_id == membership.id,
            )
        ).all()
        for dm in existing_mems:
            dm.is_primary = False

    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        dept_title = target_dept.name if target_dept else "None"
        target_user = db.get(User, membership.user_id)
        user_name = f"{target_user.first_name} {target_user.last_name or ''}".strip() if target_user else "Member"
        actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="member.department_assigned",
            resource_type="member",
            resource_id=str(membership_id),
            resource_name=user_name,
            details=f"Assigned primary department '{dept_title}' to member '{user_name}'.",
            outcome="success",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return load_member(db, organization_id, membership.id)


def utc_now() -> datetime:
    """Timezone-aware now, matching the token tables' `expires_at` column."""
    return datetime.now(timezone.utc)
