"""Member endpoints for one organization.

Authorization for every endpoint runs through `require_permission`, which layers
on top of the existing authentication and tenancy dependencies:

    get_current_user -> get_current_organization_membership -> require_permission

so a non-member, a suspended or removed membership, an inactive or suspended
organization, and a missing permission are all rejected before a handler runs.
The organization is always taken from the authenticated membership, never from
the request body.

The legacy `OrganizationMembership.role` enum is never consulted or written.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import require_permission
from app.db.session import get_db
from app.models.organization_membership import OrganizationMembership
from app.schemas.member import (
    DepartmentAssignmentSummary,
    MemberDepartmentUpdate,
    MemberListResponse,
    MemberMutationResponse,
    MemberResponse,
    MemberRoleUpdate,
    MemberStatusUpdate,
)
from app.services import members_service
from app.services.members_service import (
    LastActiveOwnerError,
    MemberNotFoundError,
    MemberRoleNotFoundError,
    MembershipStatusConflictError,
    OwnerRoleAssignmentForbiddenError,
    SelfManagementForbiddenError,
)


router = APIRouter(
    prefix="/organizations",
    tags=["Members"],
)


def _to_member_response(record: members_service.MemberRecord) -> MemberResponse:
    dept_id = record.department.id if record.department else None
    dept_name = record.department.name if record.department else None
    departments = [
        DepartmentAssignmentSummary(
            id=d.id,
            name=d.name,
            is_primary=d.is_primary,
        )
        for d in (record.departments or [])
    ]
    email = None if record.is_masked else record.user.email
    is_email_verified = None if record.is_masked else record.user.is_email_verified
    return MemberResponse(
        id=record.membership.id,
        user_id=record.user.id,
        email=email,
        first_name=record.user.first_name,
        last_name=record.user.last_name,
        membership_status=record.membership.status.value,
        role_id=record.role.id,
        role_name=record.role.name,
        role_is_system=record.role.is_system,
        joined_at=record.membership.created_at,
        is_email_verified=is_email_verified,
        department_id=dept_id,
        department_name=dept_name,
        departments=departments,
    )


def _raise_for_members_error(exc: Exception) -> None:
    """Translate a service error into its HTTP response.

    A resource that belongs to another organization is reported as 404, matching
    the policy `app/api/routes/roles.py` applies to role ids: the caller has
    already proved membership, so a 403 would confirm that the id exists
    somewhere.
    """
    if isinstance(exc, MemberNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    if isinstance(exc, MemberRoleNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    if isinstance(
        exc,
        (
            SelfManagementForbiddenError,
            OwnerRoleAssignmentForbiddenError,
        ),
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc

    if isinstance(
        exc,
        (
            LastActiveOwnerError,
            MembershipStatusConflictError,
        ),
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    raise exc


@router.get(
    "/{organization_id}/members",
    response_model=MemberListResponse,
)
def list_members(
    query: str | None = Query(default=None, alias="query"),
    search: str | None = Query(default=None, alias="search"),
    department_id: UUID | None = Query(default=None),
    status: str | None = Query(default=None),
    current_membership: OrganizationMembership = Depends(
        require_permission("members.view")
    ),
    db: Session = Depends(get_db),
) -> MemberListResponse:
    """List memberships in this organization based on role visibility rules."""
    search_term = search or query
    records = members_service.list_members(
        db,
        current_membership.organization_id,
        actor_membership=current_membership,
        search=search_term,
        department_id=department_id,
        status_filter=status,
    )

    return MemberListResponse(
        members=[_to_member_response(record) for record in records],
    )


@router.patch(
    "/{organization_id}/members/{member_id}/role",
    response_model=MemberMutationResponse,
)
def update_member_role(
    member_id: UUID,
    payload: MemberRoleUpdate,
    current_membership: OrganizationMembership = Depends(
        require_permission("members.manage")
    ),
    db: Session = Depends(get_db),
) -> MemberMutationResponse:
    """Assign an organization role to a member.

    `member_id` is the membership id returned as `id` by the members list.
    Only `organization_role_id` is written: the membership status and its
    original join date are untouched.
    """
    try:
        record = members_service.update_member_role(
            db,
            organization_id=current_membership.organization_id,
            actor_membership=current_membership,
            membership_id=member_id,
            role_id=payload.role_id,
        )
    except members_service.MembersError as exc:
        _raise_for_members_error(exc)
        raise

    return MemberMutationResponse(
        message=(
            f"{record.user.first_name} {record.user.last_name or ''}".strip()
            + f" is now a {record.role.name}."
        ),
        member=_to_member_response(record),
    )


@router.patch(
    "/{organization_id}/members/{member_id}/status",
    response_model=MemberMutationResponse,
)
def update_member_status(
    member_id: UUID,
    payload: MemberStatusUpdate,
    current_membership: OrganizationMembership = Depends(
        require_permission("members.manage")
    ),
    db: Session = Depends(get_db),
) -> MemberMutationResponse:
    """Activate, suspend or remove a member.

    One endpoint covers the whole lifecycle rather than three near-identical
    ones, so the transition rules live in exactly one place. Removal sets
    `status` to `removed`; the membership row is never deleted.
    """
    try:
        record, changed = members_service.update_member_status(
            db,
            organization_id=current_membership.organization_id,
            actor_membership=current_membership,
            membership_id=member_id,
            status=members_service.MEMBERSHIP_STATUS_BY_LITERAL[payload.status],
        )
    except members_service.MembersError as exc:
        _raise_for_members_error(exc)
        raise

    if not changed:
        message = (
            f"{record.user.first_name} {record.user.last_name or ''}".strip()
            + f" is already {record.membership.status.value}."
        )
    else:
        message = (
            f"{record.user.first_name} {record.user.last_name or ''}".strip()
            + f" is now {record.membership.status.value}."
        )

    return MemberMutationResponse(
        message=message,
        member=_to_member_response(record),
    )


@router.patch(
    "/{organization_id}/members/{member_id}/department",
    response_model=MemberMutationResponse,
)
def update_member_department(
    organization_id: UUID,
    member_id: UUID,
    payload: MemberDepartmentUpdate,
    current_membership: OrganizationMembership = Depends(
        require_permission("members.manage")
    ),
    db: Session = Depends(get_db),
) -> MemberMutationResponse:
    """Assign or unassign a member's primary department.

    Requires members.manage permission. Setting department_id to null unassigns
    the member from their department.
    """
    try:
        record = members_service.set_member_department(
            db,
            current_membership.organization_id,
            member_id,
            payload.department_id,
            current_user_id=current_membership.user_id,
        )
    except Exception as exc:
        _raise_for_members_error(exc)
        raise

    return MemberMutationResponse(
        message="Member department updated successfully.",
        member=_to_member_response(record),
    )
