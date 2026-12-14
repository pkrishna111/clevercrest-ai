"""Organization profile, settings and lifecycle management.

Organization-scoped business logic for Module 4. The route handlers are
responsible for authentication, tenancy and permission checks; this module
assumes the caller has already reached an authorized, organization-scoped
context and focuses on the domain rules:

- profile updates (name, description, logo_url)
- settings read/write (minimal validated contract)
- organization status transitions (owner-only)

``OrganizationMembership.organization_role_id`` is the authoritative role.
The legacy ``OrganizationMembership.role`` enum is not consulted here.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.organization import Organization, OrganizationStatus
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole


class OrganizationServiceError(Exception):
    """Base exception for organization management failures."""


class OrganizationNotFoundError(OrganizationServiceError):
    """Raised when the target organization does not exist."""


class ForbiddenStatusTransitionError(OrganizationServiceError):
    """Raised when the requested status transition is not allowed."""


class OwnerRequiredError(OrganizationServiceError):
    """Raised when an operation requires the owner role."""


def _require_organization(
    db: Session,
    organization_id: uuid.UUID,
) -> Organization:
    organization = db.get(Organization, organization_id)

    if organization is None:
        raise OrganizationNotFoundError("Organization not found.")

    return organization


def _require_active_owner(
    db: Session,
    organization_id: uuid.UUID,
    membership: OrganizationMembership,
) -> OrganizationRole:
    """Assert that the membership holds the active owner system role.

    The owner role is identified by both the reserved name and the
    ``is_system`` flag. A custom role must never satisfy this check.
    """
    owner_role = db.scalar(
        select(OrganizationRole).where(
            OrganizationRole.organization_id == organization_id,
            OrganizationRole.name == "owner",
            OrganizationRole.is_system.is_(True),
        )
    )

    if owner_role is None:
        raise OwnerRequiredError("This organization does not have an owner role.")

    if membership.organization_role_id != owner_role.id:
        raise OwnerRequiredError(
            "Only an organization owner can perform this action."
        )

    if membership.status != OrganizationMembershipStatus.ACTIVE:
        raise OwnerRequiredError(
            "Your membership in this organization is not active."
        )

    return owner_role


def update_organization_profile(
    db: Session,
    *,
    organization: Organization,
    fields_set: frozenset[str],
    current_user_id: uuid.UUID | None = None,
    name: str | None = None,
    description: str | None = None,
    logo_url: str | None = None,
) -> Organization:
    """Apply a partial profile update to an organization row.

    Only fields present in ``fields_set`` are applied. ``slug``, ``status``
    and ``settings`` are never accepted here; the caller is responsible for
    validating the request body before reaching this function.
    """
    if not fields_set:
        raise OrganizationServiceError(
            "At least one field must be provided for update."
        )

    if "name" in fields_set and name is None:
        raise OrganizationServiceError("Organization name cannot be null.")

    if "name" in fields_set:
        organization.name = name

    if "description" in fields_set:
        organization.description = description

    if "logo_url" in fields_set:
        organization.logo_url = logo_url

    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization.id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="organization.profile_updated",
            resource_type="organization",
            resource_id=str(organization.id),
            resource_name=organization.name,
            details=f"Updated organization profile fields: {', '.join(sorted(fields_set))}.",
            outcome="success",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(organization)

    return organization


def get_organization_settings(
    db: Session,
    organization: Organization,
) -> dict:
    """Return the organization's settings object.

    The database column is JSON with a ``dict`` default. No additional
    transformation is applied; the raw mapping is returned so the API layer
    can serialize it without guessing at nested types.
    """
    settings_value = organization.settings

    if settings_value is None:
        return {}

    if not isinstance(settings_value, dict):
        return {}

    return dict(settings_value)


def update_organization_settings(
    db: Session,
    *,
    organization: Organization,
    updates: dict,
    current_user_id: uuid.UUID | None = None,
) -> dict:
    """Merge ``updates`` into the organization's current settings.

    The update is a controlled partial merge: top-level keys supplied in
    ``updates`` replace the existing values, while omitted keys are
    preserved. The settings object is never replaced wholesale with
    arbitrary data: ``updates`` must already be validated by the caller
    against a typed Pydantic schema.

    Keys whose value is ``None`` are treated as explicit removals so a
    client can clear a setting by submitting it with a null value.
    """
    current = get_organization_settings(db, organization)

    for key, value in updates.items():
        if value is None:
            current.pop(key, None)
        else:
            current[key] = value

    organization.settings = current

    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization.id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="organization.settings_updated",
            resource_type="organization",
            resource_id=str(organization.id),
            resource_name=organization.name,
            details=f"Updated organization settings keys: {', '.join(sorted(updates.keys()))}.",
            outcome="success",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(organization)

    return get_organization_settings(db, organization)


def transition_organization_status(
    db: Session,
    *,
    organization: Organization,
    membership: OrganizationMembership,
    requested_status: OrganizationStatus,
) -> tuple[Organization, bool]:
    """Transition an organization's lifecycle status.

    Only an active owner may call this. Transitions are validated to avoid
    meaningless or dangerous state changes. Membership records are never
    touched; the existing membership dependency continues to enforce access
    at read time.
    """
    _require_active_owner(db, organization.id, membership)

    current_status = organization.status

    if current_status == requested_status:
        return organization, False

    if current_status == OrganizationStatus.ACTIVE:
        if requested_status in (
            OrganizationStatus.SUSPENDED,
            OrganizationStatus.INACTIVE,
        ):
            organization.status = requested_status
            try:
                from app.services.audit_service import record_audit_event, resolve_actor
                actor_id, actor_name = resolve_actor(db, membership.user_id, fallback_name="Owner")
                record_audit_event(
                    db=db,
                    organization_id=organization.id,
                    actor_user_id=actor_id,
                    actor_name=actor_name,
                    action="organization.status_changed",
                    resource_type="organization",
                    resource_id=str(organization.id),
                    resource_name=organization.name,
                    details=f"Changed organization status from '{current_status.value}' to '{requested_status.value}'.",
                    outcome="success",
                )
                db.commit()
            except Exception:
                db.rollback()
                raise
            db.refresh(organization)
            return organization, True

        raise ForbiddenStatusTransitionError(
            f"Cannot transition an active organization to '{requested_status.value}'."
        )

    if current_status in (
        OrganizationStatus.SUSPENDED,
        OrganizationStatus.INACTIVE,
    ):
        if requested_status == OrganizationStatus.ACTIVE:
            organization.status = requested_status
            try:
                from app.services.audit_service import record_audit_event, resolve_actor
                actor_id, actor_name = resolve_actor(db, membership.user_id, fallback_name="Owner")
                record_audit_event(
                    db=db,
                    organization_id=organization.id,
                    actor_user_id=actor_id,
                    actor_name=actor_name,
                    action="organization.status_changed",
                    resource_type="organization",
                    resource_id=str(organization.id),
                    resource_name=organization.name,
                    details=f"Changed organization status from '{current_status.value}' to '{requested_status.value}'.",
                    outcome="success",
                )
                db.commit()
            except Exception:
                db.rollback()
                raise
            db.refresh(organization)
            return organization, True

        raise ForbiddenStatusTransitionError(
            f"Cannot transition a {current_status.value} organization to "
            f"'{requested_status.value}'."
        )

    raise ForbiddenStatusTransitionError(
        f"Transition from '{current_status.value}' to '{requested_status.value}' "
        "is not supported."
    )
