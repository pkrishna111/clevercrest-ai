from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload
from uuid import UUID

from app.core.permission_catalogue import SYSTEM_ROLE_PERMISSION_NAMES

from app.api.dependencies import (
    get_current_organization_membership,
    get_current_user,
    require_permission,
)
from app.db.session import get_db
from app.models.organization import Organization, OrganizationStatus
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole
from app.models.user import User
from app.schemas.organization import (
    OrganizationListResponse,
    OrganizationResponse,
    OrganizationSettingsResponse,
    OrganizationSettingsUpdateRequest,
    OrganizationStatusUpdateRequest,
    OrganizationSummaryResponse,
    OrganizationUpdateRequest,
)
from app.services.organization_service import (
    ForbiddenStatusTransitionError,
    OwnerRequiredError,
    OrganizationNotFoundError,
    OrganizationServiceError,
    get_organization_settings,
    transition_organization_status,
    update_organization_profile,
    update_organization_settings,
)


router = APIRouter(
    prefix="/organizations",
    tags=["Organizations"],
)


@router.get(
    "",
    response_model=OrganizationListResponse,
)
def list_organizations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrganizationListResponse:
    """List the organizations the caller can act in.

    Every other organization endpoint is addressed by an organization id in the
    path, and `/auth/me` deliberately carries no tenant, so this is the only way
    for a client to discover which id to use. A user may belong to more than one
    organization, so a single tenant on the session would be wrong.

    Only ACTIVE memberships in ACTIVE organizations are returned: an inactive
    or suspended organization cannot serve any of its scoped endpoints anyway,
    and listing it would advertise a tenant the caller cannot open.
    """
    rows = db.execute(
        select(OrganizationMembership, OrganizationRole, Organization)
        .join(
            OrganizationRole,
            OrganizationRole.id == OrganizationMembership.organization_role_id,
        )
        .join(
            Organization,
            Organization.id == OrganizationMembership.organization_id,
        )
        .options(
            joinedload(OrganizationRole.permissions),
        )
        .where(
            OrganizationMembership.user_id == current_user.id,
            OrganizationMembership.status == OrganizationMembershipStatus.ACTIVE,
            Organization.status == OrganizationStatus.ACTIVE,
        )
        .order_by(Organization.name)
    ).unique().all()

    org_summaries: list[OrganizationSummaryResponse] = []
    for membership, role, organization in rows:
        role_perms = [p.name for p in role.permissions] if role.permissions else []
        if not role_perms and role.is_system and role.name in SYSTEM_ROLE_PERMISSION_NAMES:
            role_perms = list(SYSTEM_ROLE_PERMISSION_NAMES[role.name])
        org_summaries.append(
            OrganizationSummaryResponse(
                id=str(organization.id),
                name=organization.name,
                slug=organization.slug,
                status=organization.status.value,
                logo_url=organization.logo_url,
                role_id=str(role.id),
                role_name=role.name,
                role_is_system=role.is_system,
                permissions=role_perms,
            )
        )

    return OrganizationListResponse(organizations=org_summaries)


@router.get(
    "/{organization_id}",
    response_model=OrganizationResponse,
)
def get_organization(
    current_membership: OrganizationMembership = Depends(
        require_permission("organization.view")
    ),
    db: Session = Depends(get_db),
) -> OrganizationResponse:
    organization = db.get(Organization, current_membership.organization_id)

    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found.",
        )

    return OrganizationResponse(
        id=str(organization.id),
        name=organization.name,
        slug=organization.slug,
        description=organization.description,
        logo_url=organization.logo_url,
        status=organization.status.value,
        created_at=organization.created_at,
        updated_at=organization.updated_at,
    )


@router.patch(
    "/{organization_id}",
    response_model=OrganizationResponse,
)
def update_organization(
    update_request: OrganizationUpdateRequest,
    current_membership: OrganizationMembership = Depends(
        require_permission("organization.manage")
    ),
    db: Session = Depends(get_db),
) -> OrganizationResponse:
    if not update_request.model_fields_set:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one field must be provided for update.",
        )

    if "name" in update_request.model_fields_set and update_request.name is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Organization name cannot be null.",
        )

    organization = db.get(Organization, current_membership.organization_id)

    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found.",
        )

    try:
        organization = update_organization_profile(
            db,
            organization=organization,
            fields_set=update_request.model_fields_set,
            current_user_id=current_membership.user_id,
            name=update_request.name,
            description=update_request.description,
            logo_url=update_request.logo_url,
        )
    except OrganizationServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    return OrganizationResponse(
        id=str(organization.id),
        name=organization.name,
        slug=organization.slug,
        description=organization.description,
        logo_url=organization.logo_url,
        status=organization.status.value,
        created_at=organization.created_at,
        updated_at=organization.updated_at,
    )


@router.get(
    "/{organization_id}/settings",
    response_model=OrganizationSettingsResponse,
)
def get_organization_settings_endpoint(
    current_membership: OrganizationMembership = Depends(
        require_permission("organization.view")
    ),
    db: Session = Depends(get_db),
) -> OrganizationSettingsResponse:
    organization = db.get(Organization, current_membership.organization_id)

    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found.",
        )

    settings_value = get_organization_settings(db, organization)

    return OrganizationSettingsResponse(settings=settings_value)


@router.patch(
    "/{organization_id}/settings",
    response_model=OrganizationSettingsResponse,
)
def update_organization_settings_endpoint(
    update_request: OrganizationSettingsUpdateRequest,
    current_membership: OrganizationMembership = Depends(
        require_permission("organization.manage")
    ),
    db: Session = Depends(get_db),
) -> OrganizationSettingsResponse:
    if not update_request.model_fields_set:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one field must be provided for update.",
        )

    organization = db.get(Organization, current_membership.organization_id)

    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found.",
        )

    if "settings" not in update_request.model_fields_set:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Settings object is required.",
        )

    settings_value = update_request.settings

    if settings_value is None:
        settings_value = {}

    if not isinstance(settings_value, dict):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Settings must be a JSON object.",
        )

    try:
        updated_settings = update_organization_settings(
            db,
            organization=organization,
            updates=settings_value,
            current_user_id=current_membership.user_id,
        )
    except OrganizationServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    return OrganizationSettingsResponse(settings=updated_settings)


@router.patch(
    "/{organization_id}/status",
    response_model=OrganizationResponse,
)
def update_organization_status(
    update_request: OrganizationStatusUpdateRequest,
    organization_id: UUID = Path(..., description="Organization identifier"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrganizationResponse:
    membership = db.scalar(
        select(OrganizationMembership).where(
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
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found.",
        )

    try:
        requested_status = OrganizationStatus(update_request.status)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid status value.",
        ) from exc

    try:
        organization, changed = transition_organization_status(
            db,
            organization=organization,
            membership=membership,
            requested_status=requested_status,
        )
    except OwnerRequiredError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except OrganizationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ForbiddenStatusTransitionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except OrganizationServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    return OrganizationResponse(
        id=str(organization.id),
        name=organization.name,
        slug=organization.slug,
        description=organization.description,
        logo_url=organization.logo_url,
        status=organization.status.value,
        created_at=organization.created_at,
        updated_at=organization.updated_at,
    )
