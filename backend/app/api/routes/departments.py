"""Department endpoints for one organization.

Authorization for every endpoint runs through `require_permission`, which layers
on top of the existing authentication and tenancy dependencies:

    get_current_user -> get_current_organization_membership -> require_permission

so a non-member, a suspended or removed membership, an inactive or suspended
organization, and a missing permission are all rejected before a handler runs.
The organization is always taken from the authenticated membership, never from
the request body.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.dependencies import require_permission
from app.db.session import get_db
from app.models.department import Department, DepartmentStatus
from app.models.organization_membership import OrganizationMembership
from app.schemas.department import (
    DepartmentCreate,
    DepartmentDetailResponse,
    DepartmentListResponse,
    DepartmentMemberAssignment,
    DepartmentMemberListResponse,
    DepartmentMemberResponse,
    DepartmentMutationResponse,
    DepartmentResponse,
    DepartmentStatusUpdate,
    DepartmentUpdate,
)
from app.services import department_service
from app.services.department_service import (
    DepartmentError,
    DepartmentInactiveError,
    DepartmentMembershipExistsError,
    DepartmentNotFoundError,
    DuplicateDepartmentNameError,
    MembershipNotFoundError,
)


router = APIRouter(
    prefix="/organizations",
    tags=["Departments"],
)


def _to_department_response(department: Department) -> DepartmentResponse:
    return DepartmentResponse(
        id=department.id,
        organization_id=department.organization_id,
        name=department.name,
        description=department.description,
        status=department.status.value,
        created_at=department.created_at,
        updated_at=department.updated_at,
        member_count=getattr(department, "member_count", 0),
    )


def _to_department_detail_response(department: Department, member_count: int) -> DepartmentDetailResponse:
    return DepartmentDetailResponse(
        id=department.id,
        organization_id=department.organization_id,
        name=department.name,
        description=department.description,
        status=department.status.value,
        created_at=department.created_at,
        updated_at=department.updated_at,
        member_count=member_count,
    )


def _to_member_response(record: department_service.DepartmentMemberRecord) -> DepartmentMemberResponse:
    return DepartmentMemberResponse(
        membership_id=record.membership.id,
        user_id=record.user_id,
        email=record.email,
        first_name=record.first_name,
        last_name=record.last_name,
        role_id=record.role_id,
        role_name=record.role_name,
        role_is_system=record.role_is_system,
        membership_status=record.membership_status,
        joined_at=record.joined_at,
        is_email_verified=record.is_email_verified,
        is_primary=record.is_primary,
    )


def _raise_for_department_error(exc: Exception) -> None:
    """Translate a service error into its HTTP response."""
    if isinstance(exc, department_service.LeavePrimaryDepartmentForbiddenError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    if isinstance(exc, department_service.DepartmentAccessForbiddenError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    if isinstance(exc, DepartmentNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    if isinstance(exc, MembershipNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    if isinstance(exc, DuplicateDepartmentNameError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    if isinstance(exc, DepartmentMembershipExistsError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    if isinstance(exc, DepartmentInactiveError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    if isinstance(exc, DepartmentError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    raise exc


@router.get(
    "/{organization_id}/departments",
    response_model=DepartmentListResponse,
)
def list_departments(
    assigned_only: bool = False,
    current_membership: OrganizationMembership = Depends(
        require_permission("departments.view")
    ),
    db: Session = Depends(get_db),
) -> DepartmentListResponse:
    """List departments in this organization with member counts."""
    try:
        departments = department_service.list_departments(
            db,
            current_membership.organization_id,
            actor_membership=current_membership,
            assigned_membership_id=current_membership.id if assigned_only else None,
        )
    except department_service.DepartmentError as exc:
        _raise_for_department_error(exc)
        raise

    return DepartmentListResponse(
        departments=[_to_department_response(dept) for dept in departments],
    )


@router.get(
    "/{organization_id}/departments/{department_id}",
    response_model=DepartmentDetailResponse,
)
def get_department(
    department_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("departments.view")
    ),
    db: Session = Depends(get_db),
) -> DepartmentDetailResponse:
    """Get a single department by ID within the organization."""
    try:
        department = department_service.get_department(
            db,
            current_membership.organization_id,
            department_id,
        )
    except department_service.DepartmentError as exc:
        _raise_for_department_error(exc)
        raise

    member_count = department_service.get_department_member_count(db, department.id)

    return _to_department_detail_response(department, member_count)


@router.post(
    "/{organization_id}/departments",
    response_model=DepartmentMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_department(
    payload: DepartmentCreate,
    current_membership: OrganizationMembership = Depends(
        require_permission("departments.manage")
    ),
    db: Session = Depends(get_db),
) -> DepartmentMutationResponse:
    """Create a new department in the organization.

    The department starts with status ACTIVE. Name must be unique within
    the organization.
    """
    try:
        department = department_service.create_department(
            db,
            organization_id=current_membership.organization_id,
            name=payload.name,
            description=payload.description,
            current_user_id=current_membership.user_id,
        )
    except department_service.DepartmentError as exc:
        _raise_for_department_error(exc)
        raise

    member_count = department_service.get_department_member_count(db, department.id)

    return DepartmentMutationResponse(
        message=f"Department '{department.name}' created.",
        department=_to_department_detail_response(department, member_count),
    )


@router.patch(
    "/{organization_id}/departments/{department_id}",
    response_model=DepartmentMutationResponse,
)
def update_department(
    department_id: UUID,
    payload: DepartmentUpdate,
    current_membership: OrganizationMembership = Depends(
        require_permission("departments.manage")
    ),
    db: Session = Depends(get_db),
) -> DepartmentMutationResponse:
    """Partially update a department.

    Omitted fields are left untouched. `description` may be explicitly set to
    null to clear it. `status` is not accepted here; use the status endpoint.
    """
    if not payload.model_fields_set:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one field must be provided for update.",
        )

    if "name" in payload.model_fields_set and payload.name is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Department name cannot be null.",
        )

    try:
        department = department_service.get_department(
            db,
            current_membership.organization_id,
            department_id,
        )
        department = department_service.update_department(
            db,
            department=department,
            fields_set=payload.model_fields_set,
            current_user_id=current_membership.user_id,
            name=payload.name,
            description=payload.description,
        )
    except department_service.DepartmentError as exc:
        _raise_for_department_error(exc)
        raise

    member_count = department_service.get_department_member_count(db, department.id)

    return DepartmentMutationResponse(
        message=f"Department '{department.name}' updated.",
        department=_to_department_detail_response(department, member_count),
    )


@router.patch(
    "/{organization_id}/departments/{department_id}/status",
    response_model=DepartmentMutationResponse,
)
def update_department_status(
    department_id: UUID,
    payload: DepartmentStatusUpdate,
    current_membership: OrganizationMembership = Depends(
        require_permission("departments.manage")
    ),
    db: Session = Depends(get_db),
) -> DepartmentMutationResponse:
    """Transition a department between active and inactive.

    One endpoint covers both transitions. Inactive departments remain
    readable but cannot receive new member assignments.
    """
    try:
        requested_status = DepartmentStatus(payload.status)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid status value.",
        ) from exc

    try:
        department = department_service.get_department(
            db,
            current_membership.organization_id,
            department_id,
        )
        department, changed = department_service.transition_department_status(
            db,
            department=department,
            requested_status=requested_status,
            current_user_id=current_membership.user_id,
        )
    except department_service.DepartmentError as exc:
        _raise_for_department_error(exc)
        raise

    if not changed:
        message = f"Department '{department.name}' is already {department.status.value}."
    else:
        message = f"Department '{department.name}' is now {department.status.value}."

    member_count = department_service.get_department_member_count(db, department.id)

    return DepartmentMutationResponse(
        message=message,
        department=_to_department_detail_response(department, member_count),
    )


@router.get(
    "/{organization_id}/departments/{department_id}/members",
    response_model=DepartmentMemberListResponse,
)
def list_department_members(
    department_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("departments.view")
    ),
    db: Session = Depends(get_db),
) -> DepartmentMemberListResponse:
    """List every organization membership assigned to this department."""
    try:
        records = department_service.list_department_members(
            db,
            current_membership.organization_id,
            department_id,
            actor_membership=current_membership,
        )
    except department_service.DepartmentError as exc:
        _raise_for_department_error(exc)
        raise

    return DepartmentMemberListResponse(
        members=[_to_member_response(record) for record in records],
    )


@router.post(
    "/{organization_id}/departments/{department_id}/members",
    response_model=DepartmentMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_department_member(
    department_id: UUID,
    payload: DepartmentMemberAssignment,
    current_membership: OrganizationMembership = Depends(
        require_permission("departments.manage")
    ),
    db: Session = Depends(get_db),
) -> DepartmentMutationResponse:
    """Assign an existing organization membership to a department.

    The membership is identified by its membership id (the same id the Members
    UI returns). The service validates that the membership belongs to the same
    organization as the department.
    """
    try:
        dept_membership = department_service.add_department_member(
            db,
            organization_id=current_membership.organization_id,
            department_id=department_id,
            organization_membership_id=payload.organization_membership_id,
            current_user_id=current_membership.user_id,
        )
        department = department_service.get_department(
            db,
            current_membership.organization_id,
            department_id,
        )
    except department_service.DepartmentError as exc:
        _raise_for_department_error(exc)
        raise

    member_count = department_service.get_department_member_count(db, department.id)

    return DepartmentMutationResponse(
        message="Member added to department.",
        department=_to_department_detail_response(department, member_count),
    )


@router.post(
    "/{organization_id}/departments/{department_id}/leave",
    response_model=DepartmentMutationResponse,
)
def leave_department(
    department_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("departments.view")
    ),
    db: Session = Depends(get_db),
) -> DepartmentMutationResponse:
    """Allow an active member to leave their secondary department."""
    try:
        department = department_service.leave_department(
            db,
            organization_id=current_membership.organization_id,
            department_id=department_id,
            actor_membership=current_membership,
        )
    except department_service.DepartmentError as exc:
        _raise_for_department_error(exc)
        raise

    member_count = department_service.get_department_member_count(db, department.id)

    return DepartmentMutationResponse(
        message=f"You have left department '{department.name}'.",
        department=_to_department_detail_response(department, member_count),
    )


@router.delete(
    "/{organization_id}/departments/{department_id}/members/me",
    status_code=status.HTTP_204_NO_CONTENT,
)
def leave_department_me(
    department_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("departments.view")
    ),
    db: Session = Depends(get_db),
) -> None:
    """Allow an active member to leave their secondary department via DELETE /members/me."""
    try:
        department_service.leave_department(
            db,
            organization_id=current_membership.organization_id,
            department_id=department_id,
            actor_membership=current_membership,
        )
    except department_service.DepartmentError as exc:
        _raise_for_department_error(exc)
        raise


@router.delete(
    "/{organization_id}/departments/{department_id}/members/{membership_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_department_member(
    department_id: UUID,
    membership_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("departments.manage")
    ),
    db: Session = Depends(get_db),
) -> None:
    """Remove an organization membership from a department.

    Does NOT change the organization membership status or role.
    """
    try:
        removed = department_service.remove_department_member(
            db,
            organization_id=current_membership.organization_id,
            department_id=department_id,
            membership_id=membership_id,
            current_user_id=current_membership.user_id,
        )
    except department_service.DepartmentError as exc:
        _raise_for_department_error(exc)
        raise

    if not removed:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Member not assigned to this department.",
        )


@router.post(
    "/{organization_id}/departments/{department_id}/members/{membership_id}/primary",
    response_model=DepartmentMutationResponse,
)
def set_primary_department(
    department_id: UUID,
    membership_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("departments.manage")
    ),
    db: Session = Depends(get_db),
) -> DepartmentMutationResponse:
    """Designate a department as primary for an assigned member."""
    try:
        department_service.set_primary_department(
            db,
            organization_id=current_membership.organization_id,
            department_id=department_id,
            organization_membership_id=membership_id,
            current_user_id=current_membership.user_id,
        )
        department = department_service.get_department(
            db,
            current_membership.organization_id,
            department_id,
        )
    except department_service.DepartmentError as exc:
        _raise_for_department_error(exc)
        raise

    member_count = department_service.get_department_member_count(db, department.id)

    return DepartmentMutationResponse(
        message="Department set as primary.",
        department=_to_department_detail_response(department, member_count),
    )