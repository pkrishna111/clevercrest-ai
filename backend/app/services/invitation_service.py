"""Organization invitation creation, listing, revocation and acceptance.

An invitation is a pending grant of organization membership. It is created by
someone holding ``members.manage``, addressed to an email address, and carries
the authoritative ``organization_role_id`` the membership will receive when the
invitation is accepted.

Role resolution
---------------
``OrganizationInvitation.organization_role_id`` is the only role this module
reads. The legacy ``OrganizationInvitationRole`` enum cannot express a custom
role and is written solely to satisfy its historical ``NOT NULL`` constraint;
see ``members_service.legacy_role_for``.

Token handling
--------------
A cryptographically secure raw token is generated per invitation, delivered in
the emailed link, and stored only as a SHA-256 hash. The raw token is returned
by no endpoint and exists in exactly two places: the email and the acceptance
request. Acceptance looks the invitation up by hash, which means a leaked
database dump cannot be replayed against the API.

Account handling
----------------
An invitation is addressed to an email, not to a user id, so it may be issued
before the recipient has an account. Nothing anonymous is ever created: no
membership, no user, no credential. A recipient without an account registers
through the existing flow and then accepts with the same token, and acceptance
proves the token by matching it against the authenticated user's own email.

Disclosure
----------
No response reveals whether an email belongs to a registered account. The only
conflict an inviter can observe is organization-scoped: "an active invitation
already exists for this email in this organization" and "this person is already
an active member of this organization". Both are facts the caller could already
read from the member list, so neither turns the endpoint into an account
enumeration oracle.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.tokens import generate_token, hash_token
from app.models.department import Department, DepartmentMembership, DepartmentStatus
from app.models.organization import Organization, OrganizationStatus
from app.models.organization_invitation import (
    OrganizationInvitation,
    OrganizationInvitationRole,
)
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole
from app.models.user import User
from app.services import members_service
from app.services.auth_service import normalize_email
from app.services.email_service import EmailServiceError, email_service


INVITATION_STATE_PENDING = "pending"
INVITATION_STATE_ACCEPTED = "accepted"
INVITATION_STATE_REVOKED = "revoked"
INVITATION_STATE_EXPIRED = "expired"

# The legacy `organization_invitations.role` column cannot express an owner or a
# custom role. New rows therefore store the closest value the column *can*
# express, and never anything else, so the column stays truthful for the roles it
# represents. Nothing reads it: `organization_role_id` is authoritative.
LEGACY_INVITATION_ROLE_BY_ROLE_NAME: dict[str, OrganizationInvitationRole] = {
    "admin": OrganizationInvitationRole.ADMIN,
    "member": OrganizationInvitationRole.MEMBER,
    "viewer": OrganizationInvitationRole.VIEWER,
}

DEFAULT_LEGACY_INVITATION_ROLE = OrganizationInvitationRole.MEMBER


class InvitationError(Exception):
    """Base exception for invitation failures."""


class InvitationRoleNotFoundError(InvitationError):
    """Raised when the invited role does not exist in the organization."""


class InvitationDepartmentNotFoundError(InvitationError):
    """Raised when the invited department does not exist in the organization."""


class InvitationDepartmentInactiveError(InvitationError):
    """Raised when the invited department is inactive."""


class DuplicateInvitationError(InvitationError):
    """Raised when a live invitation already exists for the address."""


class AlreadyMemberError(InvitationError):
    """Raised when the address already has an active membership."""


class OwnerRoleAssignmentForbiddenError(InvitationError):
    """Raised when a non-owner tries to invite somebody as owner."""


class InvitationNotFoundError(InvitationError):
    """Raised when the invitation does not exist in the organization."""


class InvitationAlreadyAcceptedError(InvitationError):
    """Raised when an accepted invitation is revoked."""


class InvalidInvitationTokenError(InvitationError):
    """Raised when the token is unknown or the invitation has expired."""


class RevokedInvitationError(InvitationError):
    """Raised when a revoked invitation is accepted."""


class AcceptedInvitationError(InvitationError):
    """Raised when an already-accepted invitation is accepted again."""


class InvitationEmailMismatchError(InvitationError):
    """Raised when the accepting account's email is not the invited address."""


class InvitationEmailDeliveryError(InvitationError):
    """Raised when the invitation was stored but the email could not be sent."""


@dataclass(frozen=True)
class InvitationAcceptance:
    """Everything the acceptance endpoint needs to describe what happened."""

    invitation: OrganizationInvitation
    organization: Organization
    membership: OrganizationMembership
    role: OrganizationRole
    membership_reactivated: bool


def _now() -> datetime:
    return datetime.now(timezone.utc)


def invitation_state(
    invitation: OrganizationInvitation,
    now: datetime | None = None,
) -> str:
    """Derive the display state of an invitation from its timestamps.

    Derived rather than stored, so an invitation cannot disagree with itself:
    there is no status column to fall out of sync with `accepted_at`.
    """
    moment = now or _now()

    if invitation.accepted_at is not None:
        return INVITATION_STATE_ACCEPTED

    if invitation.revoked_at is not None:
        return INVITATION_STATE_REVOKED

    if invitation.expires_at <= moment:
        return INVITATION_STATE_EXPIRED

    return INVITATION_STATE_PENDING


def _resolve_expiration(expires_in_days: int | None) -> tuple[datetime, int]:
    """Turn a requested lifetime into an absolute expiry.

    The configured `invitation_token_expire_days` is both the default and the
    ceiling, so a caller can shorten an invitation but never extend one beyond
    what the deployment allows.
    """
    configured = settings.invitation_token_expire_days

    if expires_in_days is None:
        days = configured
    else:
        days = min(expires_in_days, configured)

    return _now() + timedelta(days=days), days


def legacy_invitation_role_for(
    role: OrganizationRole,
) -> OrganizationInvitationRole:
    """Best-effort legacy enum value for the deprecated invitation column."""
    return LEGACY_INVITATION_ROLE_BY_ROLE_NAME.get(
        role.name,
        DEFAULT_LEGACY_INVITATION_ROLE,
    )


def _build_invitation_url(raw_token: str) -> str:
    return (
        f"{settings.frontend_url.rstrip('/')}"
        f"/accept-invitation?token={quote(raw_token, safe='')}"
    )


def _require_role_in_organization(
    db: Session,
    organization_id: uuid.UUID,
    role_id: uuid.UUID,
) -> OrganizationRole:
    """Fetch the invited role, proving it belongs to this organization.

    Organization-scoped in the lookup itself, so a role id from another tenant is
    reported as missing instead of being used to invite somebody into this one.
    """
    role = db.scalar(
        select(OrganizationRole).where(
            OrganizationRole.id == role_id,
            OrganizationRole.organization_id == organization_id,
        )
    )

    if role is None:
        raise InvitationRoleNotFoundError(
            "Role not found in this organization."
        )

    return role


def _find_live_invitation(
    db: Session,
    organization_id: uuid.UUID,
    email: str,
    now: datetime,
) -> OrganizationInvitation | None:
    """An invitation that is still usable: not accepted, not revoked, not expired."""
    return db.scalar(
        select(OrganizationInvitation).where(
            OrganizationInvitation.organization_id == organization_id,
            OrganizationInvitation.email == email,
            OrganizationInvitation.accepted_at.is_(None),
            OrganizationInvitation.revoked_at.is_(None),
            OrganizationInvitation.expires_at > now,
        )
    )


def _find_active_membership_by_email(
    db: Session,
    organization_id: uuid.UUID,
    email: str,
) -> OrganizationMembership | None:
    """The ACTIVE membership an address already holds in this organization."""
    return db.scalar(
        select(OrganizationMembership)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.status == OrganizationMembershipStatus.ACTIVE,
            User.email == email,
        )
    )


def create_invitation(
    db: Session,
    *,
    organization_id: uuid.UUID,
    actor_membership: OrganizationMembership,
    email: str,
    role_id: uuid.UUID,
    department_id: uuid.UUID | None = None,
    expires_in_days: int | None = None,
) -> OrganizationInvitation:
    """Create an invitation and email its single-use acceptance link.

    The organization and the inviter both come from the caller's already
    authorized membership, never from the request body.

    The row is committed before the email is attempted, which mirrors what
    registration does when SMTP fails: the attempt is recorded and the caller
    gets a 503, so an administrator can see the invitation in the list and
    revoke it rather than wondering why it never arrived.
    """
    normalized_email = normalize_email(email)

    role = _require_role_in_organization(db, organization_id, role_id)

    if members_service.is_owner_role(role) and not members_service.membership_holds_owner_role(
        db,
        organization_id,
        actor_membership,
    ):
        raise OwnerRoleAssignmentForbiddenError(
            "Only an organization owner can invite somebody as an owner."
        )

    if department_id is not None:
        target_dept = db.scalar(
            select(Department).where(
                Department.id == department_id,
                Department.organization_id == organization_id,
            )
        )
        if target_dept is None:
            raise InvitationDepartmentNotFoundError(
                "Department not found in this organization."
            )
        if target_dept.status != DepartmentStatus.ACTIVE:
            raise InvitationDepartmentInactiveError(
                "Cannot assign member to an inactive department."
            )

    now = _now()

    if _find_live_invitation(db, organization_id, normalized_email, now) is not None:
        raise DuplicateInvitationError(
            "An active invitation already exists for this email address in "
            "this organization."
        )

    if _find_active_membership_by_email(
        db,
        organization_id,
        normalized_email,
    ) is not None:
        raise AlreadyMemberError(
            "This person is already an active member of this organization."
        )

    expires_at, _days_used = _resolve_expiration(expires_in_days)

    raw_token = generate_token()

    invitation = OrganizationInvitation(
        organization_id=organization_id,
        invited_by_user_id=actor_membership.user_id,
        email=normalized_email,
        role=legacy_invitation_role_for(role),
        organization_role_id=role.id,
        department_id=department_id,
        token_hash=hash_token(raw_token),
        expires_at=expires_at,
    )

    try:
        db.add(invitation)
        db.flush()
        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, actor_membership.user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="invitation.created",
            resource_type="invitation",
            resource_id=str(invitation.id),
            resource_name=invitation.email,
            details=f"Invited '{invitation.email}' with role '{role.name}'.",
            outcome="success",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(invitation)

    organization = db.get(Organization, organization_id)

    if organization is None:
        raise InvitationError("Organization not found.")

    try:
        email_service.send_invitation_email(
            recipient=normalized_email,
            organization_name=organization.name,
            invitation_url=_build_invitation_url(raw_token),
        )
    except EmailServiceError as exc:
        raise InvitationEmailDeliveryError(
            "The invitation was created, but the invitation email could not be "
            "sent. Revoke it and invite again once email delivery is working."
        ) from exc

    return invitation


def list_invitations(
    db: Session,
    organization_id: uuid.UUID,
) -> list[OrganizationInvitation]:
    """Every invitation ever issued in this organization, newest first.

    Revoked and expired invitations are included so the list answers "what
    happened to this invitation", not only "what is outstanding".
    """
    return list(
        db.scalars(
            select(OrganizationInvitation)
            .where(OrganizationInvitation.organization_id == organization_id)
            .order_by(
                OrganizationInvitation.created_at.desc(),
                OrganizationInvitation.id,
            )
        ).all()
    )


def revoke_invitation(
    db: Session,
    *,
    organization_id: uuid.UUID,
    invitation_id: uuid.UUID,
    current_user_id: uuid.UUID | None = None,
) -> OrganizationInvitation:
    """Revoke a pending invitation.

    Revocation stamps `revoked_at` rather than deleting the row, so the attempt
    stays auditable and the token remains permanently unusable rather than
    becoming reusable through some future reuse of its hash.
    """
    invitation = db.scalar(
        select(OrganizationInvitation).where(
            OrganizationInvitation.id == invitation_id,
            OrganizationInvitation.organization_id == organization_id,
        )
    )

    if invitation is None:
        raise InvitationNotFoundError(
            "Invitation not found in this organization."
        )

    if invitation.accepted_at is not None:
        raise InvitationAlreadyAcceptedError(
            "This invitation has already been accepted and cannot be revoked."
        )

    if invitation.revoked_at is None:
        invitation.revoked_at = _now()

        try:
            from app.services.audit_service import record_audit_event, resolve_actor
            actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
            record_audit_event(
                db=db,
                organization_id=organization_id,
                actor_user_id=actor_id,
                actor_name=actor_name,
                action="invitation.revoked",
                resource_type="invitation",
                resource_id=str(invitation.id),
                resource_name=invitation.email,
                details=f"Revoked invitation for '{invitation.email}'.",
                outcome="success",
            )
            db.commit()
        except Exception:
            db.rollback()
            raise

        db.refresh(invitation)

    return invitation


def get_invitation_by_token(
    db: Session,
    raw_token: str,
) -> OrganizationInvitation:
    """Resolve a raw acceptance token to its invitation, rejecting unusable ones.

    Used by acceptance. The lookup is by hash, and `with_for_update()` takes a
    row lock so two concurrent acceptances of the same invitation serialise: the
    second one waits, then re-reads the committed row and finds it already
    accepted.
    """
    invitation = db.scalar(
        select(OrganizationInvitation)
        .where(OrganizationInvitation.token_hash == hash_token(raw_token))
        .with_for_update()
    )

    if invitation is None:
        raise InvalidInvitationTokenError("Invalid or expired invitation link.")

    if invitation.accepted_at is not None:
        raise AcceptedInvitationError(
            "This invitation has already been accepted."
        )

    if invitation.revoked_at is not None:
        raise RevokedInvitationError("This invitation has been revoked.")

    if invitation.expires_at <= _now():
        raise InvalidInvitationTokenError("Invalid or expired invitation link.")

    return invitation


def _fulfill_invitation(
    db: Session,
    *,
    invitation: OrganizationInvitation,
    user: User,
) -> InvitationAcceptance:
    """Validate role and organization, upsert membership, assign primary department if invited, stamp accepted_at, and commit."""
    role = db.scalar(
        select(OrganizationRole).where(
            OrganizationRole.id == invitation.organization_role_id,
            OrganizationRole.organization_id == invitation.organization_id,
        )
    )

    if role is None:
        # The invited role must belong to the inviting organization. A deleted
        # role can never grant membership here.
        raise InvalidInvitationTokenError("Invalid or expired invitation link.")

    organization = db.get(Organization, invitation.organization_id)

    if organization is None:
        raise InvalidInvitationTokenError("Invalid or expired invitation link.")

    membership = db.scalar(
        select(OrganizationMembership)
        .where(
            OrganizationMembership.organization_id == invitation.organization_id,
            OrganizationMembership.user_id == user.id,
        )
        .with_for_update()
    )

    membership_reactivated = membership is not None

    if membership is None:
        membership = OrganizationMembership(
            user_id=user.id,
            organization_id=invitation.organization_id,
            role=members_service.legacy_role_for(role),
            organization_role_id=role.id,
            status=OrganizationMembershipStatus.ACTIVE,
        )

        db.add(membership)
    else:
        membership.organization_role_id = role.id
        membership.role = members_service.legacy_role_for(role)
        membership.status = OrganizationMembershipStatus.ACTIVE

    # Apply invited primary department if set and active
    if invitation.department_id is not None:
        target_dept = db.scalar(
            select(Department).where(
                Department.id == invitation.department_id,
                Department.organization_id == invitation.organization_id,
                Department.status == DepartmentStatus.ACTIVE,
            )
        )
        if target_dept is not None:
            db.flush()
            existing_mems = db.scalars(
                select(DepartmentMembership)
                .join(Department, Department.id == DepartmentMembership.department_id)
                .where(
                    Department.organization_id == invitation.organization_id,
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

    invitation.accepted_at = _now()

    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, user.id, fallback_name="User")
        record_audit_event(
            db=db,
            organization_id=invitation.organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="invitation.accepted",
            resource_type="invitation",
            resource_id=str(invitation.id),
            resource_name=invitation.email,
            details=f"User '{actor_name}' accepted invitation for '{invitation.email}' with role '{role.name}'.",
            outcome="success",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(membership)
    db.refresh(invitation)

    return InvitationAcceptance(
        invitation=invitation,
        organization=organization,
        membership=membership,
        role=role,
        membership_reactivated=membership_reactivated,
    )


def accept_invitation(
    db: Session,
    *,
    raw_token: str,
    user: User,
) -> InvitationAcceptance:
    """Accept an invitation on behalf of the authenticated user using raw token."""
    invitation = get_invitation_by_token(db, raw_token)

    if normalize_email(user.email) != normalize_email(invitation.email):
        raise InvitationEmailMismatchError(
            "This invitation was issued to a different email address."
        )

    return _fulfill_invitation(db, invitation=invitation, user=user)


def accept_invitation_by_id(
    db: Session,
    *,
    invitation_id: uuid.UUID,
    user: User,
) -> InvitationAcceptance:
    """Accept an invitation by ID on behalf of an authenticated, verified user."""
    if not user.is_email_verified:
        raise InvitationError("Please verify your email address before accepting invitations.")

    invitation = db.scalar(
        select(OrganizationInvitation)
        .where(OrganizationInvitation.id == invitation_id)
        .with_for_update()
    )

    if invitation is None:
        raise InvalidInvitationTokenError("Invitation not found.")

    if invitation.accepted_at is not None:
        raise AcceptedInvitationError("This invitation has already been accepted.")

    if invitation.revoked_at is not None:
        raise RevokedInvitationError("This invitation has been revoked.")

    if invitation.expires_at <= _now():
        raise InvalidInvitationTokenError("Invalid or expired invitation link.")

    if normalize_email(user.email) != normalize_email(invitation.email):
        raise InvitationEmailMismatchError(
            "This invitation was issued to a different email address."
        )

    return _fulfill_invitation(db, invitation=invitation, user=user)


def get_pending_invitations_for_email(
    db: Session,
    email: str,
) -> list[tuple[OrganizationInvitation, Organization, OrganizationRole, str | None, str | None]]:
    """Return all pending, valid invitations addressed to a user's email."""
    normalized = normalize_email(email)
    rows = db.execute(
        select(OrganizationInvitation, Organization, OrganizationRole, User.email, Department.name)
        .join(Organization, Organization.id == OrganizationInvitation.organization_id)
        .join(OrganizationRole, OrganizationRole.id == OrganizationInvitation.organization_role_id)
        .outerjoin(User, User.id == OrganizationInvitation.invited_by_user_id)
        .outerjoin(Department, Department.id == OrganizationInvitation.department_id)
        .where(
            OrganizationInvitation.email == normalized,
            OrganizationInvitation.accepted_at.is_(None),
            OrganizationInvitation.revoked_at.is_(None),
            OrganizationInvitation.expires_at > _now(),
            Organization.status == OrganizationStatus.ACTIVE,
        )
        .order_by(OrganizationInvitation.created_at.desc())
    ).all()

    return [(inv, org, role, inviter_email, dept_name) for inv, org, role, inviter_email, dept_name in rows]
