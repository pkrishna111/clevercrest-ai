"""Role and permission endpoints for one organization.

Authorization for every endpoint runs through `require_permission`, which layers
on top of the existing authentication and tenancy dependencies:

    get_current_user -> get_current_organization_membership -> require_permission

The legacy `OrganizationMembership.role` enum is never consulted here.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_current_organization_membership,
    require_permission,
)
from app.db.session import get_db
from app.models.organization_membership import OrganizationMembership
from app.schemas.rbac import (
    PermissionListResponse,
    PermissionResponse,
    RoleCreate,
    RoleDetailResponse,
    RoleListResponse,
    RoleMutationResponse,
    RoleResponse,
    RoleUpdate,
)
from app.services import rbac_service
from app.services.rbac_service import (
    DuplicateRoleNameError,
    OrganizationNotFoundError,
    ReservedRoleNameError,
    RoleInUseError,
    RoleNotFoundError,
    RbacError,
    SystemRoleModificationError,
    UnknownPermissionError,
)


router = APIRouter(
    prefix="/organizations",
    tags=["Roles & Permissions"],
)


def _to_permission_response(permission) -> PermissionResponse:
    return PermissionResponse(
        id=permission.id,
        name=permission.name,
        description=permission.description,
    )


def _to_detail_response(role) -> RoleDetailResponse:
    permissions = sorted(role.permissions, key=lambda item: item.name)

    return RoleDetailResponse(
        id=role.id,
        organization_id=role.organization_id,
        name=role.name,
        description=role.description,
        is_system=role.is_system,
        created_at=role.created_at,
        updated_at=role.updated_at,
        permissions=[_to_permission_response(permission) for permission in permissions],
    )


def _raise_for_rbac_error(exc: Exception) -> None:
    """Translate a service error into its HTTP response."""
    if isinstance(exc, OrganizationNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    if isinstance(exc, RoleNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    if isinstance(exc, (DuplicateRoleNameError, ReservedRoleNameError, RoleInUseError)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    if isinstance(exc, SystemRoleModificationError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc

    if isinstance(exc, UnknownPermissionError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    if isinstance(exc, RbacError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    raise exc


@router.get(
    "/{organization_id}/permissions",
    response_model=PermissionListResponse,
)
def list_permissions(
    current_membership: OrganizationMembership = Depends(
        require_permission("roles.view")
    ),
    db: Session = Depends(get_db),
) -> PermissionListResponse:
    """Return the global permission catalogue.

    These are global definition rows shared by every organization, which is why
    the response carries no organization-specific data.
    """
    permissions = rbac_service.list_permissions(db)

    return PermissionListResponse(
        permissions=[
            _to_permission_response(permission) for permission in permissions
        ]
    )


@router.get(
    "/{organization_id}/roles",
    response_model=RoleListResponse,
)
def list_roles(
    current_membership: OrganizationMembership = Depends(
        require_permission("roles.view")
    ),
    db: Session = Depends(get_db),
) -> RoleListResponse:
    """List the roles defined in this organization."""
    roles = rbac_service.list_organization_roles(
        db,
        current_membership.organization_id,
    )

    return RoleListResponse(
        roles=[
            RoleResponse(
                id=role.id,
                organization_id=role.organization_id,
                name=role.name,
                description=role.description,
                is_system=role.is_system,
                created_at=role.created_at,
                updated_at=role.updated_at,
                permission_count=len(role.permissions),
                permissions=[_to_permission_response(p) for p in role.permissions],
            )
            for role in roles
        ]
    )


@router.post(
    "/{organization_id}/roles",
    response_model=RoleMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_role(
    payload: RoleCreate,
    current_membership: OrganizationMembership = Depends(
        require_permission("roles.manage")
    ),
    db: Session = Depends(get_db),
) -> RoleMutationResponse:
    """Create a custom role with its permission set."""
    try:
        role = rbac_service.create_organization_role(
            db,
            current_membership.organization_id,
            name=payload.name,
            description=payload.description,
            permission_ids=payload.permissions,
        )
    except RbacError as exc:
        _raise_for_rbac_error(exc)
        raise

    return RoleMutationResponse(
        message=f"Custom role '{role.name}' was created.",
        role=_to_detail_response(role),
    )


@router.get(
    "/{organization_id}/roles/{role_id}",
    response_model=RoleDetailResponse,
)
def get_role(
    role_id: UUID,
    current_membership: OrganizationMembership = Depends(
        get_current_organization_membership
    ),
    db: Session = Depends(get_db),
) -> RoleDetailResponse:
    """Read one role and its permissions.

    A member can always inspect the role assigned to their own membership.
    Inspecting any other role in the organization requires `roles.view`.
    """
    if current_membership.organization_role_id != role_id:
        require_permission("roles.view")(
            organization_id=current_membership.organization_id,
            current_membership=current_membership,
            db=db,
        )

    try:
        role = rbac_service.get_organization_role(
            db,
            current_membership.organization_id,
            role_id,
        )
    except RbacError as exc:
        _raise_for_rbac_error(exc)
        raise

    return _to_detail_response(role)


@router.patch(
    "/{organization_id}/roles/{role_id}",
    response_model=RoleMutationResponse,
)
def update_role(
    role_id: UUID,
    payload: RoleUpdate,
    current_membership: OrganizationMembership = Depends(
        require_permission("roles.manage")
    ),
    db: Session = Depends(get_db),
) -> RoleMutationResponse:
    """Update a custom role's name, description or permission set."""
    try:
        role = rbac_service.get_organization_role(
            db,
            current_membership.organization_id,
            role_id,
        )

        role = rbac_service.update_organization_role(
            db,
            role,
            fields_set=frozenset(payload.model_fields_set),
            name=payload.name,
            description=payload.description,
            permission_ids=payload.permissions,
        )
    except RbacError as exc:
        _raise_for_rbac_error(exc)
        raise

    return RoleMutationResponse(
        message=f"Custom role '{role.name}' was updated.",
        role=_to_detail_response(role),
    )


@router.delete(
    "/{organization_id}/roles/{role_id}",
    response_model=RoleMutationResponse,
)
def delete_role(
    role_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("roles.manage")
    ),
    db: Session = Depends(get_db),
) -> RoleMutationResponse:
    """Delete an unused custom role."""
    try:
        role = rbac_service.get_organization_role(
            db,
            current_membership.organization_id,
            role_id,
        )

        role_name = role.name
        rbac_service.delete_organization_role(db, role)
    except RbacError as exc:
        _raise_for_rbac_error(exc)
        raise

    return RoleMutationResponse(
        message=f"Custom role '{role_name}' was deleted.",
        role=None,
    )