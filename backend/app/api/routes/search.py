"""API routes for organizational management search."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_organization_membership
from app.db.session import get_db
from app.models.organization_membership import OrganizationMembership
from app.schemas.search import SearchResponse
from app.services import search_service

router = APIRouter(
    prefix="/organizations",
    tags=["Search"],
)


@router.get(
    "/{organization_id}/search",
    response_model=SearchResponse,
)
def search_organization(
    organization_id: UUID,
    q: str = Query("", description="Search term across resources"),
    type: str | None = Query(None, description="Resource filter (all, document, collection, user, role)"),
    limit: int = Query(50, ge=1, le=100),
    current_membership: OrganizationMembership = Depends(
        get_current_organization_membership
    ),
    db: Session = Depends(get_db),
) -> SearchResponse:
    """Perform authorized search across organizational resources."""
    filter_type = type if type and type != "all" else None
    results = search_service.search_organization(
        db=db,
        organization_id=current_membership.organization_id,
        membership=current_membership,
        query=q,
        resource_type_filter=filter_type,
        limit=limit,
    )

    return SearchResponse(
        query=q,
        results=results,
        total=len(results),
    )
