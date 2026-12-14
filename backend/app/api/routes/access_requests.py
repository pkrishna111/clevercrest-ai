"""API routes for collection access requests."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import check_user_permission, require_permission
from app.db.session import get_db
from app.models.access_request import AccessRequest
from app.models.organization_membership import OrganizationMembership
from app.schemas.access_request import (
    AccessRequestCreate,
    AccessRequestListResponse,
    AccessRequestResponse,
    AccessRequestReview,
    RequestableCollectionListResponse,
    RequestableCollectionResponse,
    RequestableDepartmentListResponse,
    RequestableDepartmentResponse,
)
from app.services import access_request_service
from app.services.access_request_service import (
    AccessRequestConflictError,
    AccessRequestError,
    AccessRequestNotFoundError,
)

router = APIRouter(
    prefix="/organizations",
    tags=["Access Requests"],
)


def _to_response(req: AccessRequest) -> AccessRequestResponse:
    col_name = req.collection.name if req.collection else "Unknown Collection"
    dept_name = None
    if req.department:
        dept_name = req.department.name
    elif req.collection and req.collection.department:
        dept_name = req.collection.department.name
    elif req.collection and req.collection.department_id is None:
        dept_name = "Organization-wide"

    requester_name = (
        f"{req.requester.first_name} {req.requester.last_name or ''}".strip()
        if req.requester
        else "Unknown"
    )
    requester_email = req.requester.email if req.requester else ""
    reviewer_name = None
    if req.reviewer:
        reviewer_name = f"{req.reviewer.first_name} {req.reviewer.last_name or ''}".strip()

    status_str = req.status.value if hasattr(req.status, "value") else str(req.status)

    return AccessRequestResponse(
        id=req.id,
        organization_id=req.organization_id,
        collection_id=req.collection_id,
        collection_name=col_name,
        department_id=req.department_id,
        department_name=dept_name,
        requester_user_id=req.requester_user_id,
        requester_name=requester_name,
        requester_email=requester_email,
        reason=req.reason,
        status=status_str,
        reviewed_by_user_id=req.reviewed_by_user_id,
        reviewed_by_name=reviewer_name,
        review_comment=req.review_comment,
        created_at=req.created_at,
        reviewed_at=req.reviewed_at,
    )


@router.get(
    "/{organization_id}/access-requests/requestable-departments",
    response_model=RequestableDepartmentListResponse,
)
def get_requestable_departments(
    organization_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("collections.view")
    ),
    db: Session = Depends(get_db),
) -> RequestableDepartmentListResponse:
    """List departments available for collection discovery in the access request modal."""
    departments = access_request_service.get_requestable_departments(
        db=db,
        organization_id=current_membership.organization_id,
        membership=current_membership,
    )
    items = [
        RequestableDepartmentResponse(
            id=d["id"],
            name=d["name"],
            is_org_wide=d["is_org_wide"],
            collection_count=d["collection_count"],
        )
        for d in departments
    ]
    return RequestableDepartmentListResponse(
        departments=items,
        total=len(items),
    )


@router.get(
    "/{organization_id}/access-requests/requestable-collections",
    response_model=RequestableCollectionListResponse,
)
def get_requestable_collections(
    organization_id: UUID,
    department_id: UUID | None = Query(None),
    is_org_wide: bool = Query(False),
    current_membership: OrganizationMembership = Depends(
        require_permission("collections.view")
    ),
    db: Session = Depends(get_db),
) -> RequestableCollectionListResponse:
    """List active collections that the caller can submit an access request for, optionally filtered by department."""
    cols = access_request_service.get_requestable_collections(
        db=db,
        organization_id=current_membership.organization_id,
        membership=current_membership,
        department_id=department_id,
        is_org_wide=is_org_wide,
    )
    items = [
        RequestableCollectionResponse(
            id=c.id,
            name=c.name,
            description=c.description,
            department_id=c.department_id,
            department_name=c.department.name if c.department else None,
        )
        for c in cols
    ]
    return RequestableCollectionListResponse(
        collections=items,
        total=len(items),
    )


@router.post(
    "/{organization_id}/access-requests",
    response_model=AccessRequestResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_access_request(
    organization_id: UUID,
    payload: AccessRequestCreate,
    current_membership: OrganizationMembership = Depends(
        require_permission("collections.view")
    ),
    db: Session = Depends(get_db),
) -> AccessRequestResponse:
    """Submit a collection access request for the calling member."""
    try:
        req = access_request_service.create_access_request(
            db=db,
            organization_id=current_membership.organization_id,
            membership=current_membership,
            collection_id=payload.collection_id,
            department_id=payload.department_id,
            reason=payload.reason,
        )
    except AccessRequestNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except AccessRequestConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except AccessRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    return _to_response(req)


@router.get(
    "/{organization_id}/access-requests",
    response_model=AccessRequestListResponse,
)
def list_access_requests(
    organization_id: UUID,
    status_filter: str | None = Query(None, alias="status"),
    department_id: UUID | None = Query(None),
    search: str | None = Query(None),
    skip: int = Query(0, ge=0),
    limit: int | None = Query(None, ge=1, le=500),
    current_membership: OrganizationMembership = Depends(
        require_permission("collections.view")
    ),
    db: Session = Depends(get_db),
) -> AccessRequestListResponse:
    """List access requests.

    Managers can view all requests in the organization; standard members can view
    their own submitted requests.
    """
    can_manage = (
        check_user_permission(db, current_membership, "collections.manage")
        or check_user_permission(db, current_membership, "organization.manage")
    )
    user_id = None if can_manage else current_membership.user_id

    requests = access_request_service.list_access_requests(
        db=db,
        organization_id=current_membership.organization_id,
        user_id=user_id,
        status_filter=status_filter,
        department_id=department_id,
        search=search,
        skip=skip,
        limit=limit,
    )
    total = access_request_service.count_access_requests(
        db=db,
        organization_id=current_membership.organization_id,
        user_id=user_id,
        status_filter=status_filter,
        department_id=department_id,
        search=search,
    )
    pending_count = access_request_service.count_access_requests(
        db=db,
        organization_id=current_membership.organization_id,
        user_id=user_id,
        status_filter="pending",
        department_id=department_id,
        search=search,
    )

    return AccessRequestListResponse(
        requests=[_to_response(r) for r in requests],
        total=total,
        pending_count=pending_count,
    )


@router.post(
    "/{organization_id}/access-requests/{request_id}/review",
    response_model=AccessRequestResponse,
)
def review_access_request(
    organization_id: UUID,
    request_id: UUID,
    payload: AccessRequestReview,
    current_membership: OrganizationMembership = Depends(
        require_permission("collections.manage")
    ),
    db: Session = Depends(get_db),
) -> AccessRequestResponse:
    """Approve, reject, or revoke a collection access request.

    Requires collections.manage permission. Approval grants individual access
    strictly to the requester.
    """
    try:
        req = access_request_service.review_access_request(
            db=db,
            organization_id=current_membership.organization_id,
            request_id=request_id,
            reviewer_membership=current_membership,
            decision=payload.decision,
            review_comment=payload.review_comment,
        )
    except AccessRequestNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except AccessRequestConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except AccessRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    return _to_response(req)


@router.post(
    "/{organization_id}/access-requests/{request_id}/revoke",
    response_model=AccessRequestResponse,
)
def revoke_access_request(
    organization_id: UUID,
    request_id: UUID,
    review_comment: str | None = Query(None),
    current_membership: OrganizationMembership = Depends(
        require_permission("collections.manage")
    ),
    db: Session = Depends(get_db),
) -> AccessRequestResponse:
    """Revoke an approved collection access request.

    Requires collections.manage permission. Immediately removes the user's access grant.
    """
    try:
        req = access_request_service.revoke_access_request(
            db=db,
            organization_id=current_membership.organization_id,
            request_id=request_id,
            reviewer_membership=current_membership,
            review_comment=review_comment,
        )
    except AccessRequestNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except AccessRequestConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except AccessRequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    return _to_response(req)
