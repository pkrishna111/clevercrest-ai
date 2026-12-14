"""Owner-only API routes for organization AI Analytics (metadata-only ledger)."""

from datetime import date
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import require_organization_owner
from app.db.session import get_db
from app.models.organization_membership import OrganizationMembership
from app.schemas.ai_analytics import (
    AIAnalyticsActivityResponse,
    AIAnalyticsDepartmentsResponse,
    AIAnalyticsModelsResponse,
    AIAnalyticsOperationsResponse,
    AIAnalyticsOverviewResponse,
    AIAnalyticsTrendsResponse,
    AIAnalyticsUsersResponse,
)
from app.services.ai_usage_service import (
    AIAnalyticsFilterParams,
    get_department_breakdown,
    get_model_breakdown,
    get_operation_breakdown,
    get_overview,
    get_trends,
    get_user_breakdown,
    list_recent_activity,
)

router = APIRouter(
    prefix="/organizations/{organization_id}/ai-analytics",
    tags=["AI Analytics"],
)


def _parse_analytics_filters(
    start_date: date | None = Query(None, description="Inclusive UTC start date (YYYY-MM-DD)"),
    end_date: date | None = Query(None, description="Inclusive UTC end date (YYYY-MM-DD)"),
    department_id: str | None = Query(
        None,
        description="Department UUID or 'unassigned' for events without a department snapshot",
    ),
    provider: str | None = Query(None, description="Normalized provider key"),
    model_name: str | None = Query(None, description="Exact model identifier"),
    operation_type: str | None = Query(None, description="Operation type identifier"),
    user_id: uuid.UUID | None = Query(None, description="Actor user UUID"),
    event_status: str | None = Query(None, alias="status", description="success or failed"),
) -> AIAnalyticsFilterParams:
    parsed_dept_id: uuid.UUID | None = None
    unassigned_only = False
    if department_id is not None and department_id.strip():
        normalized_dept = department_id.strip().lower()
        if normalized_dept == "unassigned":
            unassigned_only = True
        else:
            try:
                parsed_dept_id = uuid.UUID(department_id.strip())
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Invalid department_id filter. Expected UUID or 'unassigned'.",
                ) from exc

    return AIAnalyticsFilterParams(
        start_date=start_date,
        end_date=end_date,
        department_id=parsed_dept_id,
        unassigned_only=unassigned_only,
        provider=provider,
        model_name=model_name,
        operation_type=operation_type,
        user_id=user_id,
        status=event_status,
    )


@router.get(
    "/overview",
    response_model=AIAnalyticsOverviewResponse,
)
def get_ai_analytics_overview(
    organization_id: uuid.UUID,
    filters: AIAnalyticsFilterParams = Depends(_parse_analytics_filters),
    current_membership: OrganizationMembership = Depends(require_organization_owner),
    db: Session = Depends(get_db),
) -> AIAnalyticsOverviewResponse:
    """Return Owner-only summary KPIs, coverage transparency, trends, and filter options."""
    return get_overview(db, current_membership.organization_id, filters)


@router.get(
    "/trends",
    response_model=AIAnalyticsTrendsResponse,
)
def get_ai_analytics_trends(
    organization_id: uuid.UUID,
    filters: AIAnalyticsFilterParams = Depends(_parse_analytics_filters),
    current_membership: OrganizationMembership = Depends(require_organization_owner),
    db: Session = Depends(get_db),
) -> AIAnalyticsTrendsResponse:
    """Return Owner-only daily or monthly time-series usage buckets."""
    return get_trends(db, current_membership.organization_id, filters)


@router.get(
    "/departments",
    response_model=AIAnalyticsDepartmentsResponse,
)
def get_ai_analytics_departments(
    organization_id: uuid.UUID,
    filters: AIAnalyticsFilterParams = Depends(_parse_analytics_filters),
    current_membership: OrganizationMembership = Depends(require_organization_owner),
    db: Session = Depends(get_db),
) -> AIAnalyticsDepartmentsResponse:
    """Return Owner-only historical-snapshot department usage breakdown."""
    return get_department_breakdown(db, current_membership.organization_id, filters)


@router.get(
    "/models",
    response_model=AIAnalyticsModelsResponse,
)
def get_ai_analytics_models(
    organization_id: uuid.UUID,
    filters: AIAnalyticsFilterParams = Depends(_parse_analytics_filters),
    current_membership: OrganizationMembership = Depends(require_organization_owner),
    db: Session = Depends(get_db),
) -> AIAnalyticsModelsResponse:
    """Return Owner-only provider and model performance/cost breakdown."""
    return get_model_breakdown(db, current_membership.organization_id, filters)


@router.get(
    "/users",
    response_model=AIAnalyticsUsersResponse,
)
def get_ai_analytics_users(
    organization_id: uuid.UUID,
    filters: AIAnalyticsFilterParams = Depends(_parse_analytics_filters),
    current_membership: OrganizationMembership = Depends(require_organization_owner),
    db: Session = Depends(get_db),
) -> AIAnalyticsUsersResponse:
    """Return Owner-only per-user usage breakdown within the organization."""
    return get_user_breakdown(db, current_membership.organization_id, filters)


@router.get(
    "/activity",
    response_model=AIAnalyticsActivityResponse,
)
def get_ai_analytics_activity(
    organization_id: uuid.UUID,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    filters: AIAnalyticsFilterParams = Depends(_parse_analytics_filters),
    current_membership: OrganizationMembership = Depends(require_organization_owner),
    db: Session = Depends(get_db),
) -> AIAnalyticsActivityResponse:
    """Return paginated metadata-only AI activity log for the organization Owner."""
    return list_recent_activity(
        db,
        current_membership.organization_id,
        filters,
        skip=skip,
        limit=limit,
    )


@router.get(
    "/operations",
    response_model=AIAnalyticsOperationsResponse,
)
def get_ai_analytics_operations(
    organization_id: uuid.UUID,
    filters: AIAnalyticsFilterParams = Depends(_parse_analytics_filters),
    current_membership: OrganizationMembership = Depends(require_organization_owner),
    db: Session = Depends(get_db),
) -> AIAnalyticsOperationsResponse:
    """Return Owner-only request and token breakdown by AI operation type."""
    return get_operation_breakdown(db, current_membership.organization_id, filters)
