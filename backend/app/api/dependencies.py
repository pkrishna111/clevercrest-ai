from collections.abc import Callable

from fastapi import Cookie, Depends, HTTPException, Path, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from uuid import UUID

from app.core.config import settings
from app.core.permission_catalogue import SYSTEM_ROLE_PERMISSION_NAMES
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.organization import Organization, OrganizationStatus
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole
from app.models.permission import Permission
from app.models.role_permission import RolePermission
from app.models.user import User, UserStatus


def get_current_user(
    access_token: str | None = Cookie(
        default=None,
        alias=settings.auth_cookie_name,
    ),
    db: Session = Depends(get_db),
) -> User:
    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )

    try:
        payload = decode_access_token(access_token)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
        ) from exc

    user_id = payload.get("sub")

    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        )

    user = db.scalar(
        select(User).where(
            User.id == user_id,
        )
    )

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found.",
        )

    if user.status == UserStatus.INACTIVE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account is inactive.",
        )

    if user.status == UserStatus.SUSPENDED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account is suspended.",
        )

    return user


def get_current_organization_membership(
    organization_id: UUID = Path(..., description="Organization identifier"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrganizationMembership:
    membership = db.scalar(
        select(OrganizationMembership)
        .where(
            OrganizationMembership.user_id == current_user.id,
            OrganizationMembership.organization_id == organization_id,
        )
    )

    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this organization.",
        )

    if membership.status == OrganizationMembershipStatus.SUSPENDED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your membership in this organization has been suspended.",
        )

    if membership.status == OrganizationMembershipStatus.REMOVED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your membership in this organization has been removed.",
        )

    organization = db.get(Organization, membership.organization_id)

    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this organization.",
        )

    if organization.status == OrganizationStatus.INACTIVE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This organization is inactive.",
        )

    if organization.status == OrganizationStatus.SUSPENDED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This organization is suspended.",
        )

    return membership


def require_permission(
    permission_name: str,
) -> Callable[..., OrganizationMembership]:
    """Build a dependency that enforces one organization-scoped permission.

    This is the single authorization entry point for every organization-scoped
    endpoint. It layers on top of the existing authentication and tenancy
    dependencies rather than replacing them:

        get_current_user
            -> get_current_organization_membership  (tenant + status boundary)
                -> membership.organization_role_id
                    -> role_permissions + permissions  (this check)

    `OrganizationMembership.organization_role_id` is the authoritative role.
    The legacy `OrganizationMembership.role` enum is deliberately NOT consulted,
    so custom roles grant access exactly as system roles do.

    A caller whose membership is missing, suspended or removed never reaches
    this function: `get_current_organization_membership` already rejects those
    cases with 403. An absent permission is likewise 403, never 404, because
    the caller has proven membership and must not be able to distinguish
    "forbidden" from "does not exist".

    The permission lookup is a single EXISTS query scoped to the caller's role,
    so it adds exactly one query per request and never lazy-loads the whole
    permission collection.

    Usage:

        @router.get("/things", dependencies=[Depends(require_permission("documents.view"))])

    or, when the handler needs the membership as well:

        membership: OrganizationMembership = Depends(require_permission("documents.upload"))
    """

    def dependency(
        organization_id: UUID = Path(..., description="Organization identifier"),
        current_membership: OrganizationMembership = Depends(
            get_current_organization_membership
        ),
        db: Session = Depends(get_db),
    ) -> OrganizationMembership:
        role_id = current_membership.organization_role_id

        if role_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your membership in this organization has no assigned role.",
            )

        granted = db.scalar(
            select(RolePermission.role_id)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .where(
                RolePermission.role_id == role_id,
                Permission.name == permission_name,
            )
            .limit(1)
        )

        if granted is None:
            role = db.get(OrganizationRole, role_id)
            if role and role.is_system and role.name in SYSTEM_ROLE_PERMISSION_NAMES:
                if permission_name in SYSTEM_ROLE_PERMISSION_NAMES[role.name]:
                    granted = role_id

        if granted is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "You do not have permission to perform this action in this "
                    "organization."
                ),
            )

        return current_membership

    return dependency


def require_any_permission(
    *permission_names: str,
) -> Callable[..., OrganizationMembership]:
    """Build a dependency that enforces that the caller has at least one of the listed permissions."""

    def dependency(
        organization_id: UUID = Path(..., description="Organization identifier"),
        current_membership: OrganizationMembership = Depends(
            get_current_organization_membership
        ),
        db: Session = Depends(get_db),
    ) -> OrganizationMembership:
        role_id = current_membership.organization_role_id

        if role_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your membership in this organization has no assigned role.",
            )

        granted = db.scalar(
            select(RolePermission.role_id)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .where(
                RolePermission.role_id == role_id,
                Permission.name.in_(permission_names),
            )
            .limit(1)
        )

        if granted is None:
            role = db.get(OrganizationRole, role_id)
            if role and role.is_system and role.name in SYSTEM_ROLE_PERMISSION_NAMES:
                if any(p in SYSTEM_ROLE_PERMISSION_NAMES[role.name] for p in permission_names):
                    granted = role_id

        if granted is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "You do not have permission to perform this action in this "
                    "organization."
                ),
            )

        return current_membership

    return dependency


def get_membership_permission_names(
    db: Session,
    membership: OrganizationMembership | None,
) -> set[str]:
    """Return all effective permission names granted to a membership."""
    if not membership or not membership.organization_role_id:
        return set()

    granted = set(
        db.scalars(
            select(Permission.name)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(RolePermission.role_id == membership.organization_role_id)
        ).all()
    )

    role = db.get(OrganizationRole, membership.organization_role_id)
    if role and role.is_system and role.name in SYSTEM_ROLE_PERMISSION_NAMES:
        granted |= set(SYSTEM_ROLE_PERMISSION_NAMES[role.name])

    return granted


def check_user_permission(db: Session, membership: OrganizationMembership, permission_name: str) -> bool:
    """Helper to check if a membership has a specific permission without raising an exception."""
    if not membership or not membership.organization_role_id:
        return False
    granted = db.scalar(
        select(RolePermission.role_id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            RolePermission.role_id == membership.organization_role_id,
            Permission.name == permission_name,
        )
        .limit(1)
    )
    if granted is not None:
        return True

    role = db.get(OrganizationRole, membership.organization_role_id)
    if role and role.is_system and role.name in SYSTEM_ROLE_PERMISSION_NAMES:
        return permission_name in SYSTEM_ROLE_PERMISSION_NAMES[role.name]

    return False


def require_organization_owner(
    current_membership: OrganizationMembership = Depends(
        get_current_organization_membership
    ),
    db: Session = Depends(get_db),
) -> OrganizationMembership:
    """Require that the caller holds the active organization's system Owner role."""
    if current_membership.organization_role_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the organization owner may access AI Analytics.",
        )

    owner_role_id = db.scalar(
        select(OrganizationRole.id).where(
            OrganizationRole.id == current_membership.organization_role_id,
            OrganizationRole.organization_id == current_membership.organization_id,
            OrganizationRole.name == "owner",
            OrganizationRole.is_system.is_(True),
        )
    )
    if owner_role_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the organization owner may access AI Analytics.",
        )

    return current_membership