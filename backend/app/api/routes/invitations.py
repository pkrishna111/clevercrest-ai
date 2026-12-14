"""Invitation endpoints for one organization.

Authorization follows the same chain as every other organization-scoped route:

    get_current_user -> get_current_organization_membership -> require_permission

Creation, listing and revocation require `members.manage`. Acceptance is the one
exception: it is reached with `get_current_user` only, because the person
accepting an invitation is by definition not yet a member of the organization
that issued it. The organization for acceptance comes from the invitation row,
never from the path, and is re-validated against the invited role before any
membership is written.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, require_permission
from app.db.session import get_db
from app.models.department import Department
from app.models.organization import Organization
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import OrganizationMembership
from app.models.organization_role import OrganizationRole
from app.models.user import User
from app.schemas.invitation import (
    InvitationAcceptRequest,
    InvitationAcceptResponse,
    InvitationCreate,
    InvitationCreateResponse,
    InvitationDetailsResponse,
    InvitationListResponse,
    InvitationResponse,
    InvitationRevokeResponse,
    PendingUserInvitationResponse,
    PendingUserInvitationsListResponse,
)
from app.services import invitation_service
from app.services.invitation_service import (
    AcceptedInvitationError,
    AlreadyMemberError,
    DuplicateInvitationError,
    InvitationAlreadyAcceptedError,
    InvitationDepartmentInactiveError,
    InvitationDepartmentNotFoundError,
    InvitationEmailDeliveryError,
    InvitationEmailMismatchError,
    InvitationError,
    InvitationNotFoundError,
    InvitationRoleNotFoundError,
    InvalidInvitationTokenError,
    OwnerRoleAssignmentForbiddenError,
    RevokedInvitationError,
)


router = APIRouter(
    prefix="/organizations",
    tags=["Invitations"],
)


def _to_invitation_response(
    db: Session,
    invitation: OrganizationInvitation,
) -> InvitationResponse:
    role = db.get(OrganizationRole, invitation.organization_role_id)

    inviter_email = None

    if invitation.invited_by_user_id is not None:
        inviter = db.get(User, invitation.invited_by_user_id)

        if inviter is not None:
            inviter_email = inviter.email

    dept_name = None
    if invitation.department_id is not None:
        dept = db.get(Department, invitation.department_id)
        if dept is not None:
            dept_name = dept.name

    return InvitationResponse(
        id=invitation.id,
        organization_id=invitation.organization_id,
        email=invitation.email,
        role_id=invitation.organization_role_id,
        role_name=role.name if role is not None else "",
        role_is_system=role.is_system if role is not None else False,
        department_id=invitation.department_id,
        department_name=dept_name,
        invited_by_user_id=invitation.invited_by_user_id,
        invited_by_email=inviter_email,
        expires_at=invitation.expires_at,
        accepted_at=invitation.accepted_at,
        revoked_at=invitation.revoked_at,
        created_at=invitation.created_at,
        state=invitation_service.invitation_state(invitation),
    )


def _raise_for_invitation_error(exc: Exception) -> None:
    """Translate a service error into its HTTP response."""
    if isinstance(
        exc,
        (
            InvitationRoleNotFoundError,
            InvitationNotFoundError,
            InvitationDepartmentNotFoundError,
        ),
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    if isinstance(exc, OwnerRoleAssignmentForbiddenError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc

    if isinstance(exc, InvitationEmailMismatchError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc

    if isinstance(exc, InvitationDepartmentInactiveError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    if isinstance(
        exc,
        (
            DuplicateInvitationError,
            AlreadyMemberError,
            InvitationAlreadyAcceptedError,
        ),
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    if isinstance(
        exc,
        (
            InvalidInvitationTokenError,
            RevokedInvitationError,
            AcceptedInvitationError,
        ),
    ):
        # Matches how the auth module reports unusable tokens: a bad link is a
        # bad request, not a missing resource.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    if isinstance(exc, InvitationEmailDeliveryError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    if isinstance(exc, InvitationError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    raise exc


@router.get(
    "/invitations/details",
    response_model=InvitationDetailsResponse,
)
def get_invitation_details(
    token: str,
    db: Session = Depends(get_db),
) -> InvitationDetailsResponse:
    """Public endpoint to inspect an invitation token without an active session."""
    try:
        invitation = invitation_service.get_invitation_by_token(db, token)
    except InvitationError as exc:
        _raise_for_invitation_error(exc)
        raise

    organization = db.get(Organization, invitation.organization_id)
    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found.",
        )

    role = db.get(OrganizationRole, invitation.organization_role_id)
    role_name = role.name if role is not None else ""
    role_is_system = role.is_system if role is not None else False

    dept_name = None
    if invitation.department_id is not None:
        dept = db.get(Department, invitation.department_id)
        if dept is not None:
            dept_name = dept.name

    return InvitationDetailsResponse(
        organization_id=organization.id,
        organization_name=organization.name,
        email=invitation.email,
        role_name=role_name,
        role_is_system=role_is_system,
        department_id=invitation.department_id,
        department_name=dept_name,
        expires_at=invitation.expires_at,
    )


@router.get(
    "/invitations/my-pending",
    response_model=PendingUserInvitationsListResponse,
)
def get_my_pending_invitations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PendingUserInvitationsListResponse:
    """Return all pending, usable invitations addressed to the current user's email."""
    if not current_user.is_email_verified:
        return PendingUserInvitationsListResponse(invitations=[])

    items = invitation_service.get_pending_invitations_for_email(db, current_user.email)

    return PendingUserInvitationsListResponse(
        invitations=[
            PendingUserInvitationResponse(
                id=inv.id,
                organization_id=org.id,
                organization_name=org.name,
                organization_slug=org.slug,
                role_id=role.id,
                role_name=role.name,
                role_is_system=role.is_system,
                department_id=inv.department_id,
                department_name=dept_name,
                invited_by_email=inviter_email,
                expires_at=inv.expires_at,
                created_at=inv.created_at,
            )
            for inv, org, role, inviter_email, dept_name in items
        ]
    )


@router.post(
    "/invitations/{invitation_id}/accept",
    response_model=InvitationAcceptResponse,
)
def accept_invitation_by_id(
    invitation_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InvitationAcceptResponse:
    """Accept an invitation by ID for the authenticated user whose verified email matches."""
    try:
        acceptance = invitation_service.accept_invitation_by_id(
            db,
            invitation_id=invitation_id,
            user=current_user,
        )
    except InvitationError as exc:
        _raise_for_invitation_error(exc)
        raise

    dept_name = None
    if acceptance.invitation.department_id is not None:
        dept = db.get(Department, acceptance.invitation.department_id)
        if dept is not None:
            dept_name = dept.name

    return InvitationAcceptResponse(
        message=(
            f"You joined {acceptance.organization.name} as a "
            f"{acceptance.role.name}."
        ),
        organization_id=acceptance.organization.id,
        organization_name=acceptance.organization.name,
        organization_slug=acceptance.organization.slug,
        role_id=acceptance.role.id,
        role_name=acceptance.role.name,
        department_id=acceptance.invitation.department_id,
        department_name=dept_name,
        membership_status=acceptance.membership.status.value,
        joined_at=acceptance.membership.created_at,
        membership_reactivated=acceptance.membership_reactivated,
    )


@router.post(
    "/invitations/accept",
    response_model=InvitationAcceptResponse,
)
def accept_invitation(
    payload: InvitationAcceptRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InvitationAcceptResponse:
    """Accept an invitation using the token from the emailed link or invitation_id."""
    try:
        if payload.token:
            acceptance = invitation_service.accept_invitation(
                db,
                raw_token=payload.token,
                user=current_user,
            )
        elif payload.invitation_id is not None:
            acceptance = invitation_service.accept_invitation_by_id(
                db,
                invitation_id=payload.invitation_id,
                user=current_user,
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Either token or invitation_id must be provided.",
            )
    except InvitationError as exc:
        _raise_for_invitation_error(exc)
        raise

    dept_name = None
    if acceptance.invitation.department_id is not None:
        dept = db.get(Department, acceptance.invitation.department_id)
        if dept is not None:
            dept_name = dept.name

    return InvitationAcceptResponse(
        message=(
            f"You joined {acceptance.organization.name} as a "
            f"{acceptance.role.name}."
        ),
        organization_id=acceptance.organization.id,
        organization_name=acceptance.organization.name,
        organization_slug=acceptance.organization.slug,
        role_id=acceptance.role.id,
        role_name=acceptance.role.name,
        department_id=acceptance.invitation.department_id,
        department_name=dept_name,
        membership_status=acceptance.membership.status.value,
        joined_at=acceptance.membership.created_at,
        membership_reactivated=acceptance.membership_reactivated,
    )


@router.post(
    "/{organization_id}/invitations",
    response_model=InvitationCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_invitation(
    payload: InvitationCreate,
    current_membership: OrganizationMembership = Depends(
        require_permission("members.manage")
    ),
    db: Session = Depends(get_db),
) -> InvitationCreateResponse:
    """Invite one email address into this organization with a chosen role.

    The raw token appears only in the emailed link; it is stored hashed and is
    never part of this response.
    """
    try:
        invitation = invitation_service.create_invitation(
            db,
            organization_id=current_membership.organization_id,
            actor_membership=current_membership,
            email=payload.email,
            role_id=payload.role_id,
            department_id=payload.department_id,
            expires_in_days=payload.expires_in_days,
        )
    except InvitationError as exc:
        _raise_for_invitation_error(exc)
        raise

    return InvitationCreateResponse(
        message=(
            f"An invitation was sent to {invitation.email}. It expires on "
            f"{invitation.expires_at.date().isoformat()}."
        ),
        invitation=_to_invitation_response(db, invitation),
    )


@router.get(
    "/{organization_id}/invitations",
    response_model=InvitationListResponse,
)
def list_invitations(
    current_membership: OrganizationMembership = Depends(
        require_permission("members.manage")
    ),
    db: Session = Depends(get_db),
) -> InvitationListResponse:
    """List every invitation issued in this organization.

    Revoked and expired invitations are included so the UI can show the final
    state of each one rather than only what is outstanding.
    """
    invitations = invitation_service.list_invitations(
        db,
        current_membership.organization_id,
    )

    return InvitationListResponse(
        invitations=[
            _to_invitation_response(db, invitation)
            for invitation in invitations
        ],
    )


@router.post(
    "/{organization_id}/invitations/{invitation_id}/revoke",
    response_model=InvitationRevokeResponse,
)
def revoke_invitation(
    invitation_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("members.manage")
    ),
    db: Session = Depends(get_db),
) -> InvitationRevokeResponse:
    """Revoke a pending invitation so its link can never be accepted."""
    try:
        invitation = invitation_service.revoke_invitation(
            db,
            organization_id=current_membership.organization_id,
            invitation_id=invitation_id,
            current_user_id=current_membership.user_id,
        )
    except InvitationError as exc:
        _raise_for_invitation_error(exc)
        raise

    return InvitationRevokeResponse(
        message=f"The invitation for {invitation.email} was revoked.",
        invitation=_to_invitation_response(db, invitation),
    )
