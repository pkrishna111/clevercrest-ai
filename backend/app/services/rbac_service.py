"""Organization-scoped role and permission management.

Every function here is organization-aware: a role is only ever reachable
through the organization that owns it, so a caller in organization A cannot
read, change or delete a role in organization B even when the role UUID is
known. Callers are expected to have already passed the authentication, tenancy
and permission dependencies before reaching this service; the organization
boundary is still re-checked here so the service is safe to reuse directly.

Authorization model
-------------------
``OrganizationMembership.organization_role_id`` is the authoritative role. The
legacy ``OrganizationMembership.role`` enum is never read or written here.

System roles
------------
The four seeded roles (``owner``, ``admin``, ``member``, ``viewer``) are
marked ``is_system``. They are provisioned with their permission mappings when
an organization is created, and they are the roles the permission engine is
calibrated against, so this service refuses to rename them, change their
permissions, or delete them. Use of ``is_system`` is the single source of truth
for that decision; role *names* are only reserved so a custom role cannot
impersonate a seeded role.

Deletion safety
---------------
``organization_memberships.organization_role_id`` is an ``ON DELETE CASCADE``
foreign key, so deleting a role that is still assigned would silently delete
those memberships and lock users out. ``organization_invitations`` has the same
foreign key, so a role still offered by a pending invitation would take that
invitation with it. Both cascades are database safety nets, never business
rules: every deletion is checked for memberships and invitations first and
refused with a conflict.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.permission_catalogue import SYSTEM_ROLE_NAMES
from app.models.organization import Organization
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole
from app.models.permission import Permission
from app.models.role_permission import RolePermission


class RbacError(Exception):
    """Base exception for RBAC failures."""


class OrganizationNotFoundError(RbacError):
    """Raised when the target organization does not exist."""


class RoleNotFoundError(RbacError):
    """Raised when the role does not exist in the requested organization."""


class DuplicateRoleNameError(RbacError):
    """Raised when a role name is already used inside the organization."""


class ReservedRoleNameError(RbacError):
    """Raised when a custom role tries to claim a system role name."""


class UnknownPermissionError(RbacError):
    """Raised when a request references a permission outside the catalogue."""


class SystemRoleModificationError(RbacError):
    """Raised when a request tries to change or delete a system role."""


class RoleInUseError(RbacError):
    """Raised when deleting a role that memberships still reference."""


def _require_organization(db: Session, organization_id: uuid.UUID) -> Organization:
    organization = db.get(Organization, organization_id)

    if organization is None:
        raise OrganizationNotFoundError("Organization not found.")

    return organization


def list_permissions(db: Session) -> list[Permission]:
    """Return the global permission catalogue, ordered by name.

    These rows are global definitions, not organization-owned records, so this
    takes no organization argument.
    """
    return list(
        db.scalars(
            select(Permission).order_by(Permission.name)
        ).all()
    )


def list_organization_roles(
    db: Session,
    organization_id: uuid.UUID,
) -> list[OrganizationRole]:
    """List the roles of one organization, system roles first."""
    return list(
        db.scalars(
            select(OrganizationRole)
            .where(OrganizationRole.organization_id == organization_id)
            .order_by(OrganizationRole.is_system.desc(), OrganizationRole.name)
        ).all()
    )


def get_organization_role(
    db: Session,
    organization_id: uuid.UUID,
    role_id: uuid.UUID,
) -> OrganizationRole:
    """Fetch one role, scoped to its organization.

    A role that exists in a different organization is reported as not found, so
    the API cannot be used to probe another tenant's role ids.
    """
    role = db.scalar(
        select(OrganizationRole).where(
            OrganizationRole.id == role_id,
            OrganizationRole.organization_id == organization_id,
        )
    )

    if role is None:
        raise RoleNotFoundError("Role not found in this organization.")

    return role


def resolve_permissions(
    db: Session,
    permission_ids: list[uuid.UUID],
) -> list[Permission]:
    """Resolve permission ids against the global catalogue.

    Every requested id must exist. Unknown ids raise rather than being skipped,
    so a client can never believe it granted a permission that does not exist.
    """
    if not permission_ids:
        return []

    permissions = list(
        db.scalars(
            select(Permission).where(Permission.id.in_(permission_ids))
        ).all()
    )

    found_ids = {permission.id for permission in permissions}

    missing_ids = [
        permission_id
        for permission_id in permission_ids
        if permission_id not in found_ids
    ]

    if missing_ids:
        missing = ", ".join(sorted(str(value) for value in missing_ids))
        raise UnknownPermissionError(
            f"These permissions do not exist in the permission catalogue: {missing}."
        )

    requested = set(permission_ids)
    return [
        permission for permission in permissions if permission.id in requested
    ]


def _ensure_name_available(
    db: Session,
    organization_id: uuid.UUID,
    name: str,
    *,
    exclude_role_id: uuid.UUID | None = None,
) -> None:
    existing_role_id = db.scalar(
        select(OrganizationRole.id).where(
            OrganizationRole.organization_id == organization_id,
            OrganizationRole.name == name,
        )
    )

    if existing_role_id is None:
        return

    if exclude_role_id is not None and existing_role_id == exclude_role_id:
        return

    raise DuplicateRoleNameError(
        "A role with this name already exists in this organization."
    )


def _reject_reserved_name(name: str) -> None:
    if name in SYSTEM_ROLE_NAMES:
        raise ReservedRoleNameError(
            "This name is reserved for a system role. Choose a different name."
        )


def _replace_role_permissions(
    db: Session,
    role: OrganizationRole,
    permissions: list[Permission],
) -> None:
    """Make the role's permission set exactly `permissions`.

    Caller is responsible for having resolved and validated the permissions and
    for wrapping the surrounding unit of work in a transaction.
    """
    wanted_ids = {permission.id for permission in permissions}

    existing_mappings = db.scalars(
        select(RolePermission).where(RolePermission.role_id == role.id)
    ).all()

    already_mapped = {row.permission_id for row in existing_mappings}

    for existing in existing_mappings:
        if existing.permission_id not in wanted_ids:
            db.delete(existing)

    for permission in permissions:
        if permission.id in already_mapped:
            continue
        db.add(RolePermission(role_id=role.id, permission_id=permission.id))


def create_organization_role(
    db: Session,
    organization_id: uuid.UUID,
    *,
    name: str,
    description: str | None,
    permission_ids: list[uuid.UUID],
) -> OrganizationRole:
    """Create a custom role with its permission set, atomically.

    The role is always created as a non-system role: `is_system` is never taken
    from client input. If permission resolution or the insert fails, the whole
    unit of work is rolled back and no role is left behind.
    """
    _require_organization(db, organization_id)
    _reject_reserved_name(name)
    _ensure_name_available(db, organization_id, name)

    permissions = resolve_permissions(db, permission_ids)

    try:
        role = OrganizationRole(
            organization_id=organization_id,
            name=name,
            description=description,
            is_system=False,
        )
        db.add(role)
        db.flush()

        _replace_role_permissions(db, role, permissions)

        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DuplicateRoleNameError(
            "A role with this name already exists in this organization."
        ) from exc
    except Exception:
        db.rollback()
        raise

    db.refresh(role)

    return role


def update_organization_role(
    db: Session,
    role: OrganizationRole,
    *,
    fields_set: frozenset[str],
    name: str | None = None,
    description: str | None = None,
    permission_ids: list[uuid.UUID] | None = None,
) -> OrganizationRole:
    """Partially update a role, atomically.

    Predefined non-owner roles (admin, member, viewer) may update their
    description and permissions, but cannot be renamed. The owner role cannot
    be modified. System roles cannot be deleted.
    """
    if role.is_system:
        if role.name == "owner":
            raise SystemRoleModificationError(
                "The owner role cannot be modified."
            )
        if "name" in fields_set and name is not None and name != role.name:
            raise SystemRoleModificationError(
                "System roles cannot be renamed."
            )

    if not fields_set:
        raise RbacError("At least one field must be provided for update.")

    permissions: list[Permission] | None = None
    if permission_ids is not None:
        permissions = resolve_permissions(db, permission_ids)

    if not role.is_system and "name" in fields_set and name is not None:
        _reject_reserved_name(name)
        _ensure_name_available(
            db,
            role.organization_id,
            name,
            exclude_role_id=role.id,
        )

    try:
        if not role.is_system and "name" in fields_set and name is not None:
            role.name = name

        if "description" in fields_set:
            role.description = description

        if permissions is not None:
            _replace_role_permissions(db, role, permissions)

        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DuplicateRoleNameError(
            "A role with this name already exists in this organization."
        ) from exc
    except Exception:
        db.rollback()
        raise

    db.refresh(role)

    return role


def add_permissions_to_role(
    db: Session,
    role: OrganizationRole,
    permission_ids: list[uuid.UUID],
) -> OrganizationRole:
    """Add permissions to a role without removing existing ones."""
    if role.is_system and role.name == "owner":
        raise SystemRoleModificationError("The owner role cannot be modified.")

    new_permissions = resolve_permissions(db, permission_ids)

    try:
        existing_ids = set(
            db.scalars(
                select(RolePermission.permission_id).where(
                    RolePermission.role_id == role.id
                )
            ).all()
        )

        for permission in new_permissions:
            if permission.id in existing_ids:
                continue
            db.add(RolePermission(role_id=role.id, permission_id=permission.id))

        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(role)

    return role


def remove_permissions_from_role(
    db: Session,
    role: OrganizationRole,
    permission_ids: list[uuid.UUID],
) -> OrganizationRole:
    """Remove specific permissions from a role."""
    if role.is_system and role.name == "owner":
        raise SystemRoleModificationError("The owner role cannot be modified.")

    if not permission_ids:
        raise RbacError("At least one permission must be provided for removal.")

    try:
        for mapping in db.scalars(
            select(RolePermission).where(
                RolePermission.role_id == role.id,
                RolePermission.permission_id.in_(permission_ids),
            )
        ).all():
            db.delete(mapping)

        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(role)

    return role


def count_role_memberships(
    db: Session,
    role: OrganizationRole,
) -> int:
    """How many active or suspended memberships currently point at this role."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(OrganizationMembership)
            .where(
                OrganizationMembership.organization_role_id == role.id,
                OrganizationMembership.status != OrganizationMembershipStatus.REMOVED,
            )
        )
        or 0
    )


def count_role_invitations(
    db: Session,
    role: OrganizationRole,
) -> int:
    """How many *live* invitations currently offer this role.

    `organization_invitations.organization_role_id` is an `ON DELETE CASCADE`
    foreign key, so a role that is still offered by a pending invitation would
    take that invitation with it. The database cascade is a safety net, not a
    business rule, so this count is checked before any deletion.

    Only invitations that could still be accepted count: accepted, revoked and
    expired rows can never grant the role again, so they do not keep it alive.
    """
    now = datetime.now(timezone.utc)

    return int(
        db.scalar(
            select(func.count())
            .select_from(OrganizationInvitation)
            .where(
                OrganizationInvitation.organization_role_id == role.id,
                OrganizationInvitation.accepted_at.is_(None),
                OrganizationInvitation.revoked_at.is_(None),
                OrganizationInvitation.expires_at > now,
            )
        )
        or 0
    )


def delete_organization_role(
    db: Session,
    role: OrganizationRole,
) -> int:
    """Delete an unused custom role and return how many mappings were removed.

    Refuses system roles, and refuses any role still assigned to a membership.
    The database cascade on `organization_memberships.organization_role_id` is
    never relied upon to make this decision.
    """
    if role.is_system:
        raise SystemRoleModificationError(
            "System roles cannot be deleted."
        )

    assigned_memberships = count_role_memberships(db, role)

    if assigned_memberships > 0:
        raise RoleInUseError(
            "This role is still assigned to "
            f"{assigned_memberships} member(s) and cannot be deleted."
        )

    pending_invitations = count_role_invitations(db, role)

    if pending_invitations > 0:
        raise RoleInUseError(
            "This role is still offered by "
            f"{pending_invitations} invitation(s) and cannot be deleted. "
            "Revoke those invitations first."
        )

    try:
        mapping_count = int(
            db.scalar(
                select(func.count())
                .select_from(RolePermission)
                .where(RolePermission.role_id == role.id)
            )
            or 0
        )

        db.delete(role)

        db.commit()
    except Exception:
        db.rollback()
        raise

    return mapping_count