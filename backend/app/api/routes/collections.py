"""Collection endpoints for an organization.

Authorization runs through `require_permission`, layering on top of authentication
and tenancy dependencies:

    get_current_user -> get_current_organization_membership -> require_permission

Tenant boundary:
The organization is always derived from the authenticated membership context,
never trusted from client payloads. Cross-tenant access is rejected before
any handler runs.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.dependencies import check_user_permission, require_permission
from app.db.session import get_db
from app.models.collection import Collection
from app.models.organization_membership import OrganizationMembership
from app.schemas.collection import (
    CollectionCreate,
    CollectionDepartmentResponse,
    CollectionListResponse,
    CollectionMutationResponse,
    CollectionOwnerResponse,
    CollectionResponse,
    CollectionShareCreate,
    CollectionShareListResponse,
    CollectionShareResponse,
    CollectionUpdate,
)
from app.services import collection_service
from app.services.collection_service import (
    CollectionError,
    CollectionNotEmptyError,
    CollectionNotFoundError,
    DuplicateCollectionNameError,
    DuplicateCollectionShareError,
    InvalidDepartmentError,
    InvalidOwnerError,
    InvalidStatusError,
    InvalidVisibilityError,
)


router = APIRouter(
    prefix="/organizations",
    tags=["Collections"],
)


def _to_collection_response(
    collection: Collection,
    counts: dict[str, int] | None = None,
) -> CollectionResponse:
    owner_resp = CollectionOwnerResponse(
        id=collection.owner.id,
        email=collection.owner.email,
        first_name=collection.owner.first_name,
        last_name=collection.owner.last_name,
    )
    dept_resp = None
    if collection.department is not None:
        dept_resp = CollectionDepartmentResponse(
            id=collection.department.id,
            name=collection.department.name,
        )

    shared_ids: list[UUID] = []
    if hasattr(collection, "shared_departments") and collection.shared_departments:
        shared_ids = [s.department_id for s in collection.shared_departments]

    doc_metrics = counts or {"total": 0, "approved": 0, "pending": 0}

    return CollectionResponse(
        id=collection.id,
        organization_id=collection.organization_id,
        name=collection.name,
        description=collection.description,
        owner_id=collection.owner_id,
        owner=owner_resp,
        department_id=collection.department_id,
        department=dept_resp,
        tags=collection.tags or [],
        status=collection.status.value,
        visibility=collection.visibility.value,
        created_at=collection.created_at,
        updated_at=collection.updated_at,
        document_count=doc_metrics.get("total", 0),
        approved_document_count=doc_metrics.get("approved", 0),
        pending_approval_document_count=doc_metrics.get("pending", 0),
        shared_department_ids=shared_ids,
    )


def _raise_for_collection_error(exc: Exception) -> None:
    if isinstance(exc, CollectionNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    if isinstance(exc, (DuplicateCollectionNameError, DuplicateCollectionShareError, CollectionNotEmptyError)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    if isinstance(
        exc,
        (
            InvalidOwnerError,
            InvalidDepartmentError,
            InvalidStatusError,
            InvalidVisibilityError,
            CollectionError,
        ),
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    raise exc


@router.get(
    "/{organization_id}/collections",
    response_model=CollectionListResponse,
)
def list_collections(
    current_membership: OrganizationMembership = Depends(
        require_permission("collections.view")
    ),
    db: Session = Depends(get_db),
) -> CollectionListResponse:
    """List every collection in this organization.

    Requires collections.view permission. Ordered by name.
    """
    try:
        all_collections = collection_service.list_collections(
            db,
            current_membership.organization_id,
        )
        can_manage = (
            check_user_permission(db, current_membership, "collections.manage")
            or check_user_permission(db, current_membership, "organization.manage")
        )
        if can_manage:
            collections = all_collections
        else:
            accessible_ids = collection_service.get_accessible_collection_ids(
                db, current_membership
            )
            collections = [c for c in all_collections if c.id in accessible_ids]

        counts_map = collection_service.get_collection_document_counts(
            db,
            current_membership.organization_id,
            collection_ids=[c.id for c in collections],
            only_published=not can_manage,
        )
    except CollectionError as exc:
        _raise_for_collection_error(exc)
        raise

    return CollectionListResponse(
        collections=[
            _to_collection_response(col, counts_map.get(col.id))
            for col in collections
        ]
    )


@router.post(
    "/{organization_id}/collections",
    response_model=CollectionMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_collection(
    payload: CollectionCreate,
    current_membership: OrganizationMembership = Depends(
        require_permission("collections.manage")
    ),
    db: Session = Depends(get_db),
) -> CollectionMutationResponse:
    """Create a new collection in the organization.

    Requires collections.manage permission.
    """
    try:
        if payload.owner_id is not None:
            collection_service._validate_owner(db, current_membership.organization_id, payload.owner_id)
            if payload.owner_id != current_membership.user_id:
                raise InvalidOwnerError(
                    "Owner must be an active member of this organization matching the authenticated creator."
                )

        collection = collection_service.create_collection(
            db,
            organization_id=current_membership.organization_id,
            name=payload.name,
            description=payload.description,
            owner_id=current_membership.user_id,
            department_id=payload.department_id,
            tags=payload.tags,
            status=payload.status,
            visibility=payload.visibility,
            current_user_id=current_membership.user_id,
        )
    except CollectionError as exc:
        _raise_for_collection_error(exc)
        raise

    return CollectionMutationResponse(
        message=f"Collection '{collection.name}' created.",
        collection=_to_collection_response(collection),
    )


@router.get(
    "/{organization_id}/collections/{collection_id}",
    response_model=CollectionResponse,
)
def get_collection(
    collection_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("collections.view")
    ),
    db: Session = Depends(get_db),
) -> CollectionResponse:
    """Retrieve one collection by ID in the organization.

    Requires collections.view permission.
    """
    try:
        collection = collection_service.get_collection(
            db,
            organization_id=current_membership.organization_id,
            collection_id=collection_id,
        )
        can_manage = (
            check_user_permission(db, current_membership, "collections.manage")
            or check_user_permission(db, current_membership, "organization.manage")
        )
        if not can_manage:
            accessible_ids = collection_service.get_accessible_collection_ids(
                db, current_membership
            )
            if collection.id not in accessible_ids:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You do not have access to this collection.",
                )

        counts_map = collection_service.get_collection_document_counts(
            db,
            current_membership.organization_id,
            collection_ids=[collection.id],
            only_published=not can_manage,
        )
    except CollectionError as exc:
        _raise_for_collection_error(exc)
        raise

    return _to_collection_response(collection, counts_map.get(collection.id))


@router.patch(
    "/{organization_id}/collections/{collection_id}",
    response_model=CollectionMutationResponse,
)
def update_collection(
    collection_id: UUID,
    payload: CollectionUpdate,
    current_membership: OrganizationMembership = Depends(
        require_permission("collections.manage")
    ),
    db: Session = Depends(get_db),
) -> CollectionMutationResponse:
    """Partially update a collection.

    Requires collections.manage permission.
    """
    if not payload.model_fields_set:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one field must be provided for update.",
        )

    if "name" in payload.model_fields_set and payload.name is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Collection name cannot be null.",
        )

    try:
        collection = collection_service.get_collection(
            db,
            organization_id=current_membership.organization_id,
            collection_id=collection_id,
        )
        updated = collection_service.update_collection(
            db,
            collection=collection,
            fields_set=payload.model_fields_set,
            current_user_id=current_membership.user_id,
            name=payload.name,
            description=payload.description,
            owner_id=payload.owner_id,
            department_id=payload.department_id,
            tags=payload.tags,
            status=payload.status,
            visibility=payload.visibility,
        )
    except CollectionError as exc:
        _raise_for_collection_error(exc)
        raise

    counts_map = collection_service.get_collection_document_counts(
        db,
        current_membership.organization_id,
        collection_ids=[updated.id],
    )
    return CollectionMutationResponse(
        message=f"Collection '{updated.name}' updated.",
        collection=_to_collection_response(updated, counts_map.get(updated.id)),
    )


@router.delete(
    "/{organization_id}/collections/{collection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_collection(
    collection_id: UUID,
    cascade: bool = False,
    current_membership: OrganizationMembership = Depends(
        require_permission("collections.manage")
    ),
    db: Session = Depends(get_db),
) -> None:
    """Delete a collection from the organization.

    Requires collections.manage permission.
    If the collection contains documents and cascade is False, returns 409 Conflict.
    If cascade is True, deletes all documents, versions, and physical files.
    """
    try:
        collection_service.delete_collection(
            db,
            organization_id=current_membership.organization_id,
            collection_id=collection_id,
            cascade=cascade,
            current_user_id=current_membership.user_id,
        )
    except CollectionError as exc:
        _raise_for_collection_error(exc)
        raise



@router.get(
    "/{organization_id}/collections/{collection_id}/shares",
    response_model=CollectionShareListResponse,
)
def list_collection_shares(
    collection_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("collections.view")
    ),
    db: Session = Depends(get_db),
) -> CollectionShareListResponse:
    """List all departments with which this collection is shared."""
    shares = collection_service.list_collection_shares(
        db,
        organization_id=current_membership.organization_id,
        collection_id=collection_id,
    )
    return CollectionShareListResponse(
        shares=[
            CollectionShareResponse(
                id=s.id,
                organization_id=s.organization_id,
                collection_id=s.collection_id,
                department_id=s.department_id,
                department_name=s.department.name if s.department else "",
                created_at=s.created_at,
                created_by_user_id=s.created_by_user_id,
            )
            for s in shares
        ]
    )


@router.post(
    "/{organization_id}/collections/{collection_id}/shares",
    response_model=CollectionShareResponse,
    status_code=status.HTTP_201_CREATED,
)
def share_collection(
    collection_id: UUID,
    payload: CollectionShareCreate,
    current_membership: OrganizationMembership = Depends(
        require_permission("collections.manage")
    ),
    db: Session = Depends(get_db),
) -> CollectionShareResponse:
    """Share a collection with another department."""
    try:
        share = collection_service.share_collection_with_department(
            db,
            organization_id=current_membership.organization_id,
            collection_id=collection_id,
            department_id=payload.department_id,
            created_by_user_id=current_membership.user_id,
        )
    except CollectionError as exc:
        _raise_for_collection_error(exc)
        raise

    return CollectionShareResponse(
        id=share.id,
        organization_id=share.organization_id,
        collection_id=share.collection_id,
        department_id=share.department_id,
        department_name=share.department.name if share.department else "",
        created_at=share.created_at,
        created_by_user_id=share.created_by_user_id,
    )


@router.delete(
    "/{organization_id}/collections/{collection_id}/shares/{department_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def revoke_collection_share(
    collection_id: UUID,
    department_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("collections.manage")
    ),
    db: Session = Depends(get_db),
) -> None:
    """Revoke sharing of a collection with a department."""
    try:
        collection_service.revoke_collection_share(
            db,
            organization_id=current_membership.organization_id,
            collection_id=collection_id,
            department_id=department_id,
            current_user_id=current_membership.user_id,
        )
    except CollectionError as exc:
        _raise_for_collection_error(exc)
        raise
