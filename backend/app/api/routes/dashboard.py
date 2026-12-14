"""API routes for organization dashboard overview."""

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_organization_membership
from app.db.session import get_db
from app.models.organization_membership import OrganizationMembership
from app.schemas.dashboard import DashboardOverview
from app.services import dashboard_service

router = APIRouter(
    prefix="/organizations",
    tags=["Dashboard"],
)


@router.get(
    "/{organization_id}/dashboard",
    response_model=DashboardOverview,
)
def get_dashboard(
    organization_id: UUID,
    current_membership: OrganizationMembership = Depends(
        get_current_organization_membership
    ),
    db: Session = Depends(get_db),
) -> DashboardOverview:
    """Retrieve aggregate overview metrics, activity, and operational summaries."""
    return dashboard_service.get_dashboard_overview(
        db=db,
        organization_id=current_membership.organization_id,
        membership=current_membership,
    )
