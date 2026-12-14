"""Failure-isolated AI usage recording and SQL analytics service."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import logging
from typing import Any
import uuid

from fastapi import HTTPException, status
from sqlalchemy import case, func, select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import SessionLocal, get_db
from app.models.ai_usage_event import (
    AICostStatus,
    AIOperationType,
    AIUsageEvent,
    AIUsageSource,
    AIUsageStatus,
)
from app.models.department import Department, DepartmentMembership, DepartmentStatus
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipStatus,
)
from app.models.user import User
from app.schemas.ai_analytics import (
    AIAnalyticsActivityItem,
    AIAnalyticsActivityResponse,
    AIAnalyticsCoverageSummary,
    AIAnalyticsDepartmentRow,
    AIAnalyticsDepartmentsResponse,
    AIAnalyticsFilterOption,
    AIAnalyticsFilterOptions,
    AIAnalyticsModelRow,
    AIAnalyticsModelsResponse,
    AIAnalyticsOperationRow,
    AIAnalyticsOperationsResponse,
    AIAnalyticsOverviewResponse,
    AIAnalyticsTrendBucket,
    AIAnalyticsTrendsResponse,
    AIAnalyticsUserRow,
    AIAnalyticsUsersResponse,
)
from app.services.ai_pricing import calculate_estimated_cost

logger = logging.getLogger(__name__)


@dataclass
class AIUsageContext:
    """Explicit invocation context passed from authenticated request boundaries."""

    operation_type: str = AIOperationType.RAG_QUERY
    conversation_id: uuid.UUID | None = None
    message_id: uuid.UUID | None = None
    idempotency_key: str | None = None
    defer_success_recording: bool = False
    captured_telemetry: dict[str, Any] | None = field(default=None, repr=False)


@dataclass(frozen=True)
class AIAnalyticsFilterParams:
    """Normalized filter criteria shared across all Owner AI analytics endpoints."""

    start_date: date | None = None
    end_date: date | None = None
    department_id: uuid.UUID | None = None
    unassigned_only: bool = False
    provider: str | None = None
    model_name: str | None = None
    operation_type: str | None = None
    user_id: uuid.UUID | None = None
    status: str | None = None


def _create_isolated_session(caller_db: Session | None = None) -> Session | None:
    """Open an independent SQLAlchemy session targeting the caller's verified database bind.

    Ensures analytics writes run in their own transaction and can never commit,
    roll back, or corrupt the caller's active conversation/request transaction,
    while honoring isolated test database engines (`clevercrest_test`).
    """
    from app.main import app

    if caller_db is not None and not isinstance(caller_db, Session):
        if get_db in app.dependency_overrides:
            gen = app.dependency_overrides[get_db]()
            return next(gen)
        return None

    if caller_db is not None and hasattr(caller_db, "get_bind"):
        try:
            bind = caller_db.get_bind()
            if isinstance(bind, Connection):
                return sessionmaker(bind=bind.engine, autoflush=False, autocommit=False)()
            if isinstance(bind, Engine):
                return sessionmaker(bind=bind, autoflush=False, autocommit=False)()
        except Exception:
            pass

    if get_db in app.dependency_overrides:
        gen = app.dependency_overrides[get_db]()
        return next(gen)
    return SessionLocal()


def resolve_department_snapshot(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID | None,
) -> tuple[uuid.UUID | None, str | None]:
    """Deterministically resolve the single snapshot department for an event.

    Order of precedence:
    1. Active primary department on the user's active organization membership.
    2. Deterministic fallback (alphabetical name, then UUID) among active secondary departments.
    3. `(None, None)` when the user has no active department assignments.
    """
    if user_id is None:
        return None, None

    membership_id = db.scalar(
        select(OrganizationMembership.id).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.status == OrganizationMembershipStatus.ACTIVE,
        )
    )
    if membership_id is None:
        return None, None

    row = db.execute(
        select(Department.id, Department.name)
        .join(DepartmentMembership, DepartmentMembership.department_id == Department.id)
        .where(
            DepartmentMembership.organization_membership_id == membership_id,
            Department.organization_id == organization_id,
            Department.status == DepartmentStatus.ACTIVE,
        )
        .order_by(
            DepartmentMembership.is_primary.desc(),
            Department.name.asc(),
            Department.id.asc(),
        )
        .limit(1)
    ).first()

    if row is None:
        return None, None

    return row[0], str(row[1])[:255]


def normalize_token_usage(
    token_usage: dict[str, Any] | None,
) -> tuple[int | None, int | None, int | None, str]:
    """Normalize provider token usage without inventing or zero-filling missing counts."""
    if not isinstance(token_usage, dict) or not token_usage:
        return None, None, None, AIUsageSource.UNAVAILABLE

    def _valid_int(key: str) -> int | None:
        val = token_usage.get(key)
        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
            return val
        return None

    input_tokens = _valid_int("prompt_tokens")
    if input_tokens is None:
        input_tokens = _valid_int("input_tokens")

    output_tokens = _valid_int("completion_tokens")
    if output_tokens is None:
        output_tokens = _valid_int("output_tokens")

    total_tokens = _valid_int("total_tokens")
    if total_tokens is None and input_tokens is not None and output_tokens is not None:
        total_tokens = input_tokens + output_tokens

    if input_tokens is not None and output_tokens is not None:
        return input_tokens, output_tokens, total_tokens, AIUsageSource.PROVIDER_REPORTED

    return input_tokens, output_tokens, total_tokens, AIUsageSource.UNAVAILABLE


def classify_error_code(exc: BaseException) -> str:
    """Map an upstream LLM exception to a sanitized canonical error code."""
    from app.services.rag.exceptions import (
        LLMProviderConfigurationError,
        LLMProviderError,
        LLMRateLimitError,
        LLMResponseMalformedError,
        LLMTimeoutError,
    )

    if isinstance(exc, LLMTimeoutError):
        return "llm_timeout"
    if isinstance(exc, LLMRateLimitError):
        return "llm_rate_limit"
    if isinstance(exc, LLMProviderConfigurationError):
        return "llm_configuration_error"
    if isinstance(exc, LLMResponseMalformedError):
        return "llm_response_malformed"
    if isinstance(exc, LLMProviderError):
        return "llm_provider_error"
    return "llm_unexpected_error"


def record_ai_usage_event(
    *,
    caller_db: Session | None = None,
    organization_id: uuid.UUID,
    user_id: uuid.UUID | None,
    operation_type: str,
    status_value: str,
    provider: str,
    model_name: str,
    provider_request_id: str | None = None,
    error_code: str | None = None,
    token_usage: dict[str, Any] | None = None,
    latency_ms: int | None = None,
    conversation_id: uuid.UUID | None = None,
    message_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
) -> AIUsageEvent | None:
    """Persist an AI usage event in a completely isolated transaction.

    Guarantees:
    - Never touches or aborts `caller_db`'s transaction.
    - Never raises exceptions back to the caller.
    - Never logs prompts, responses, credentials, or raw upstream payloads.
    """
    session: Session | None = None
    try:
        session = _create_isolated_session(caller_db)
        if session is None:
            return None

        dept_id, dept_name = resolve_department_snapshot(
            session,
            organization_id=organization_id,
            user_id=user_id,
        )

        input_tokens, output_tokens, total_tokens, usage_source = normalize_token_usage(token_usage)

        norm_provider = (provider or "unknown").strip().lower()[:64] or "unknown"
        norm_model = (model_name or "unknown").strip()[:255] or "unknown"

        cost_res = calculate_estimated_cost(
            provider=norm_provider,
            model_name=norm_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            usage_source=usage_source,
        )

        event = AIUsageEvent(
            id=uuid.uuid4(),
            organization_id=organization_id,
            user_id=user_id,
            department_id=dept_id,
            department_name_snapshot=dept_name,
            conversation_id=conversation_id,
            message_id=message_id,
            operation_type=(operation_type or AIOperationType.RAG_QUERY).strip()[:64],
            status=status_value,
            provider=norm_provider,
            model_name=norm_model,
            provider_request_id=provider_request_id[:255] if provider_request_id else None,
            error_code=error_code[:64] if error_code else None,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            usage_source=usage_source,
            estimated_cost_usd=cost_res.estimated_cost_usd,
            currency=cost_res.currency,
            input_price_per_1m_tokens=cost_res.input_price_per_1m_tokens,
            output_price_per_1m_tokens=cost_res.output_price_per_1m_tokens,
            cost_status=cost_res.cost_status,
            pricing_version=cost_res.pricing_version,
            pricing_effective_at=cost_res.pricing_effective_at,
            latency_ms=max(0, int(latency_ms)) if latency_ms is not None else None,
            idempotency_key=idempotency_key[:128] if idempotency_key else None,
        )
        session.add(event)
        session.commit()
        session.refresh(event)
        session.expunge(event)
        return event
    except Exception as exc:
        if session is not None:
            try:
                session.rollback()
            except Exception:
                pass
        logger.warning(
            "Failed to record AI usage event for org %s (operation=%s, status=%s): %s",
            organization_id,
            operation_type,
            status_value,
            type(exc).__name__,
        )
        return None
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Owner Analytics SQL Queries
# ---------------------------------------------------------------------------


def validate_date_range(start_date: date | None, end_date: date | None) -> None:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid date range: start_date must be less than or equal to end_date.",
        )


def _apply_filters(stmt, organization_id: uuid.UUID, filters: AIAnalyticsFilterParams):
    stmt = stmt.where(AIUsageEvent.organization_id == organization_id)

    if filters.start_date is not None:
        start_dt = datetime(
            filters.start_date.year,
            filters.start_date.month,
            filters.start_date.day,
            tzinfo=timezone.utc,
        )
        stmt = stmt.where(AIUsageEvent.created_at >= start_dt)

    if filters.end_date is not None:
        end_exclusive = datetime(
            filters.end_date.year,
            filters.end_date.month,
            filters.end_date.day,
            tzinfo=timezone.utc,
        ) + timedelta(days=1)
        stmt = stmt.where(AIUsageEvent.created_at < end_exclusive)

    if filters.unassigned_only:
        stmt = stmt.where(
            AIUsageEvent.department_id.is_(None),
            AIUsageEvent.department_name_snapshot.is_(None),
        )
    elif filters.department_id is not None:
        stmt = stmt.where(AIUsageEvent.department_id == filters.department_id)

    if filters.provider:
        stmt = stmt.where(AIUsageEvent.provider == filters.provider.strip().lower())

    if filters.model_name:
        stmt = stmt.where(AIUsageEvent.model_name == filters.model_name.strip())

    if filters.operation_type:
        stmt = stmt.where(AIUsageEvent.operation_type == filters.operation_type.strip())

    if filters.user_id is not None:
        stmt = stmt.where(AIUsageEvent.user_id == filters.user_id)

    if filters.status:
        stmt = stmt.where(AIUsageEvent.status == filters.status.strip().lower())

    return stmt


def _coverage_columns():
    usage_known = func.coalesce(
        func.sum(case((AIUsageEvent.usage_source == AIUsageSource.PROVIDER_REPORTED, 1), else_=0)),
        0,
    ).label("usage_known_count")
    usage_unavail = func.coalesce(
        func.sum(case((AIUsageEvent.usage_source != AIUsageSource.PROVIDER_REPORTED, 1), else_=0)),
        0,
    ).label("usage_unavailable_count")
    cost_est = func.coalesce(
        func.sum(case((AIUsageEvent.cost_status == AICostStatus.ESTIMATED, 1), else_=0)),
        0,
    ).label("cost_estimated_count")
    cost_free = func.coalesce(
        func.sum(case((AIUsageEvent.cost_status == AICostStatus.ZERO_FREE_TIER, 1), else_=0)),
        0,
    ).label("cost_free_count")
    cost_unavail = func.coalesce(
        func.sum(case((AIUsageEvent.cost_status == AICostStatus.UNAVAILABLE, 1), else_=0)),
        0,
    ).label("cost_unavailable_count")
    return usage_known, usage_unavail, cost_est, cost_free, cost_unavail


def _build_coverage(row: Any) -> AIAnalyticsCoverageSummary:
    cost_est = int(row.cost_estimated_count or 0)
    cost_free = int(row.cost_free_count or 0)
    return AIAnalyticsCoverageSummary(
        usage_known_count=int(row.usage_known_count or 0),
        usage_unavailable_count=int(row.usage_unavailable_count or 0),
        cost_known_count=cost_est + cost_free,
        cost_estimated_count=cost_est,
        cost_free_count=cost_free,
        cost_unavailable_count=int(row.cost_unavailable_count or 0),
    )


def _aggregate_metrics_columns():
    usage_known, usage_unavail, cost_est, cost_free, cost_unavail = _coverage_columns()
    return (
        func.count(AIUsageEvent.id).label("request_count"),
        func.coalesce(
            func.sum(case((AIUsageEvent.status == AIUsageStatus.SUCCESS, 1), else_=0)),
            0,
        ).label("success_count"),
        func.coalesce(
            func.sum(case((AIUsageEvent.status == AIUsageStatus.FAILED, 1), else_=0)),
            0,
        ).label("failed_count"),
        func.sum(AIUsageEvent.input_tokens).label("input_tokens"),
        func.sum(AIUsageEvent.output_tokens).label("output_tokens"),
        func.sum(AIUsageEvent.total_tokens).label("total_tokens"),
        func.sum(AIUsageEvent.estimated_cost_usd).label("estimated_cost_usd"),
        usage_known,
        usage_unavail,
        cost_est,
        cost_free,
        cost_unavail,
    )


def _resolve_bucket_granularity(filters: AIAnalyticsFilterParams) -> str:
    if filters.start_date and filters.end_date:
        span_days = (filters.end_date - filters.start_date).days + 1
        if span_days > 90:
            return "week"
    return "day"


def get_trends(
    db: Session,
    organization_id: uuid.UUID,
    filters: AIAnalyticsFilterParams,
) -> AIAnalyticsTrendsResponse:
    validate_date_range(filters.start_date, filters.end_date)
    granularity = _resolve_bucket_granularity(filters)
    bucket_expr = func.date_trunc(granularity, AIUsageEvent.created_at).label("bucket_ts")

    internal_ops = tuple(AIOperationType.INTERNAL_OPERATIONS)
    stmt = _apply_filters(
        select(
            bucket_expr,
            *_aggregate_metrics_columns(),
            func.coalesce(
                func.sum(case((AIUsageEvent.operation_type.in_(internal_ops), 1), else_=0)),
                0,
            ).label("internal_count"),
        ),
        organization_id,
        filters,
    ).group_by(bucket_expr).order_by(bucket_expr.asc())

    rows = db.execute(stmt).all()
    buckets: list[AIAnalyticsTrendBucket] = []
    for row in rows:
        bucket_dt: datetime = row.bucket_ts
        b_date = bucket_dt.date()
        req_count = int(row.request_count or 0)
        internal_cnt = int(row.internal_count or 0)
        cost_known = int(row.cost_estimated_count or 0) + int(row.cost_free_count or 0)
        buckets.append(
            AIAnalyticsTrendBucket(
                bucket_start=b_date,
                label=b_date.isoformat(),
                request_count=req_count,
                success_count=int(row.success_count or 0),
                failed_count=int(row.failed_count or 0),
                user_facing_count=max(0, req_count - internal_cnt),
                internal_count=internal_cnt,
                input_tokens=int(row.input_tokens) if row.input_tokens is not None else None,
                output_tokens=int(row.output_tokens) if row.output_tokens is not None else None,
                total_tokens=int(row.total_tokens) if row.total_tokens is not None else None,
                estimated_cost_usd=row.estimated_cost_usd if cost_known > 0 else None,
                usage_known_count=int(row.usage_known_count or 0),
                cost_known_count=cost_known,
            )
        )

    return AIAnalyticsTrendsResponse(bucket_granularity=granularity, buckets=buckets)


def get_filter_options(db: Session, organization_id: uuid.UUID) -> AIAnalyticsFilterOptions:
    providers = [
        p
        for p in db.scalars(
            select(AIUsageEvent.provider)
            .where(AIUsageEvent.organization_id == organization_id)
            .distinct()
            .order_by(AIUsageEvent.provider.asc())
        ).all()
        if p
    ]
    models = [
        m
        for m in db.scalars(
            select(AIUsageEvent.model_name)
            .where(AIUsageEvent.organization_id == organization_id)
            .distinct()
            .order_by(AIUsageEvent.model_name.asc())
        ).all()
        if m
    ]
    op_types = [
        op
        for op in db.scalars(
            select(AIUsageEvent.operation_type)
            .where(AIUsageEvent.organization_id == organization_id)
            .distinct()
            .order_by(AIUsageEvent.operation_type.asc())
        ).all()
        if op
    ]

    dept_rows = db.execute(
        select(
            AIUsageEvent.department_id,
            func.max(AIUsageEvent.department_name_snapshot).label("dept_name"),
        )
        .where(
            AIUsageEvent.organization_id == organization_id,
            AIUsageEvent.department_id.is_not(None),
        )
        .group_by(AIUsageEvent.department_id)
    ).all()
    departments: list[AIAnalyticsFilterOption] = [
        AIAnalyticsFilterOption(
            value=str(dept_id),
            label=dept_name or "Department",
        )
        for dept_id, dept_name in dept_rows
        if dept_id is not None
    ]
    departments.sort(key=lambda item: item.label.lower())
    has_unassigned = bool(
        db.scalar(
            select(AIUsageEvent.id)
            .where(
                AIUsageEvent.organization_id == organization_id,
                AIUsageEvent.department_id.is_(None),
                AIUsageEvent.department_name_snapshot.is_(None),
            )
            .limit(1)
        )
    )
    if has_unassigned:
        departments.append(AIAnalyticsFilterOption(value="unassigned", label="Unassigned"))

    user_rows = db.execute(
        select(
            AIUsageEvent.user_id,
            User.first_name,
            User.last_name,
            User.email,
        )
        .outerjoin(User, User.id == AIUsageEvent.user_id)
        .where(
            AIUsageEvent.organization_id == organization_id,
            AIUsageEvent.user_id.isnot(None),
        )
        .group_by(AIUsageEvent.user_id, User.first_name, User.last_name, User.email)
    ).all()
    users: list[AIAnalyticsFilterOption] = []
    for u_id, first_name, last_name, email in user_rows:
        if u_id is None:
            continue
        display = f"{first_name or ''} {last_name or ''}".strip() or email or "Member"
        users.append(AIAnalyticsFilterOption(value=str(u_id), label=display))
    users.sort(key=lambda item: item.label.lower())

    return AIAnalyticsFilterOptions(
        providers=providers,
        models=models,
        operation_types=op_types,
        departments=departments,
        users=users,
    )


def get_overview(
    db: Session,
    organization_id: uuid.UUID,
    filters: AIAnalyticsFilterParams,
) -> AIAnalyticsOverviewResponse:
    validate_date_range(filters.start_date, filters.end_date)
    internal_ops = tuple(AIOperationType.INTERNAL_OPERATIONS)

    agg_row = db.execute(
        _apply_filters(
            select(
                *_aggregate_metrics_columns(),
                func.coalesce(
                    func.sum(case((AIUsageEvent.operation_type.in_(internal_ops), 1), else_=0)),
                    0,
                ).label("internal_count"),
                func.coalesce(
                    func.sum(case((AIUsageEvent.provider == "test", 1), else_=0)),
                    0,
                ).label("test_count"),
                func.count(
                    func.distinct(func.concat(AIUsageEvent.provider, "::", AIUsageEvent.model_name))
                ).label("distinct_models_count"),
            ),
            organization_id,
            filters,
        )
    ).one()

    total_reqs = int(agg_row.request_count or 0)
    internal_reqs = int(agg_row.internal_count or 0)
    coverage = _build_coverage(agg_row)
    trends_res = get_trends(db, organization_id, filters)
    filter_options = get_filter_options(db, organization_id)

    return AIAnalyticsOverviewResponse(
        organization_id=organization_id,
        total_requests=total_reqs,
        successful_requests=int(agg_row.success_count or 0),
        failed_requests=int(agg_row.failed_count or 0),
        user_facing_requests=max(0, total_reqs - internal_reqs),
        internal_requests=internal_reqs,
        test_requests=int(agg_row.test_count or 0),
        input_tokens=int(agg_row.input_tokens) if agg_row.input_tokens is not None else None,
        output_tokens=int(agg_row.output_tokens) if agg_row.output_tokens is not None else None,
        total_tokens=int(agg_row.total_tokens) if agg_row.total_tokens is not None else None,
        estimated_cost_usd=(
            agg_row.estimated_cost_usd if coverage.cost_known_count > 0 else None
        ),
        currency="USD",
        distinct_models_count=int(agg_row.distinct_models_count or 0) if total_reqs > 0 else 0,
        coverage=coverage,
        bucket_granularity=trends_res.bucket_granularity,
        trends=trends_res.buckets,
        filter_options=filter_options,
    )


def get_department_breakdown(
    db: Session,
    organization_id: uuid.UUID,
    filters: AIAnalyticsFilterParams,
) -> AIAnalyticsDepartmentsResponse:
    validate_date_range(filters.start_date, filters.end_date)

    stmt = (
        _apply_filters(
            select(
                AIUsageEvent.department_id,
                AIUsageEvent.department_name_snapshot,
                *_aggregate_metrics_columns(),
            ),
            organization_id,
            filters,
        )
        .group_by(AIUsageEvent.department_id, AIUsageEvent.department_name_snapshot)
        .order_by(func.count(AIUsageEvent.id).desc())
    )

    rows = db.execute(stmt).all()
    items: list[AIAnalyticsDepartmentRow] = []
    for row in rows:
        coverage = _build_coverage(row)
        is_unassigned = row.department_id is None and not row.department_name_snapshot
        items.append(
            AIAnalyticsDepartmentRow(
                department_id=row.department_id,
                department_name=row.department_name_snapshot or "Unassigned",
                is_unassigned=is_unassigned,
                request_count=int(row.request_count or 0),
                success_count=int(row.success_count or 0),
                failed_count=int(row.failed_count or 0),
                input_tokens=int(row.input_tokens) if row.input_tokens is not None else None,
                output_tokens=int(row.output_tokens) if row.output_tokens is not None else None,
                total_tokens=int(row.total_tokens) if row.total_tokens is not None else None,
                estimated_cost_usd=(
                    row.estimated_cost_usd if coverage.cost_known_count > 0 else None
                ),
                currency="USD",
                coverage=coverage,
            )
        )

    return AIAnalyticsDepartmentsResponse(departments=items, total=len(items))


def get_model_breakdown(
    db: Session,
    organization_id: uuid.UUID,
    filters: AIAnalyticsFilterParams,
) -> AIAnalyticsModelsResponse:
    validate_date_range(filters.start_date, filters.end_date)

    stmt = (
        _apply_filters(
            select(
                AIUsageEvent.provider,
                AIUsageEvent.model_name,
                *_aggregate_metrics_columns(),
                func.avg(AIUsageEvent.latency_ms).label("avg_latency_ms"),
            ),
            organization_id,
            filters,
        )
        .group_by(AIUsageEvent.provider, AIUsageEvent.model_name)
        .order_by(func.count(AIUsageEvent.id).desc(), AIUsageEvent.provider.asc())
    )

    rows = db.execute(stmt).all()
    items: list[AIAnalyticsModelRow] = []
    for row in rows:
        coverage = _build_coverage(row)
        avg_lat = float(row.avg_latency_ms) if row.avg_latency_ms is not None else None
        items.append(
            AIAnalyticsModelRow(
                provider=row.provider,
                model_name=row.model_name,
                request_count=int(row.request_count or 0),
                success_count=int(row.success_count or 0),
                failed_count=int(row.failed_count or 0),
                input_tokens=int(row.input_tokens) if row.input_tokens is not None else None,
                output_tokens=int(row.output_tokens) if row.output_tokens is not None else None,
                total_tokens=int(row.total_tokens) if row.total_tokens is not None else None,
                estimated_cost_usd=(
                    row.estimated_cost_usd if coverage.cost_known_count > 0 else None
                ),
                currency="USD",
                avg_latency_ms=round(avg_lat, 1) if avg_lat is not None else None,
                coverage=coverage,
            )
        )

    return AIAnalyticsModelsResponse(models=items, total=len(items))


def get_user_breakdown(
    db: Session,
    organization_id: uuid.UUID,
    filters: AIAnalyticsFilterParams,
) -> AIAnalyticsUsersResponse:
    validate_date_range(filters.start_date, filters.end_date)

    stmt = (
        _apply_filters(
            select(
                AIUsageEvent.user_id,
                User.first_name,
                User.last_name,
                User.email,
                *_aggregate_metrics_columns(),
            ).outerjoin(User, User.id == AIUsageEvent.user_id),
            organization_id,
            filters,
        )
        .group_by(AIUsageEvent.user_id, User.first_name, User.last_name, User.email)
        .order_by(func.count(AIUsageEvent.id).desc())
    )
    rows = db.execute(stmt).all()

    dept_rows = db.execute(
        _apply_filters(
            select(
                AIUsageEvent.user_id,
                func.coalesce(AIUsageEvent.department_name_snapshot, "Unassigned").label("dept_label"),
            ),
            organization_id,
            filters,
        ).distinct()
    ).all()
    user_depts: dict[uuid.UUID | None, list[str]] = {}
    for u_id, dept_label in dept_rows:
        user_depts.setdefault(u_id, []).append(str(dept_label))

    items: list[AIAnalyticsUserRow] = []
    for row in rows:
        coverage = _build_coverage(row)
        if row.user_id is None:
            user_name = "Removed User"
            user_email = None
        else:
            full_name = f"{row.first_name or ''} {row.last_name or ''}".strip()
            user_name = full_name or row.email or "Member"
            user_email = row.email

        depts = sorted(set(user_depts.get(row.user_id, ["Unassigned"])))
        items.append(
            AIAnalyticsUserRow(
                user_id=row.user_id,
                user_name=user_name,
                user_email=user_email,
                department_names=depts,
                request_count=int(row.request_count or 0),
                success_count=int(row.success_count or 0),
                failed_count=int(row.failed_count or 0),
                input_tokens=int(row.input_tokens) if row.input_tokens is not None else None,
                output_tokens=int(row.output_tokens) if row.output_tokens is not None else None,
                total_tokens=int(row.total_tokens) if row.total_tokens is not None else None,
                estimated_cost_usd=(
                    row.estimated_cost_usd if coverage.cost_known_count > 0 else None
                ),
                currency="USD",
                coverage=coverage,
            )
        )

    return AIAnalyticsUsersResponse(users=items, total=len(items))


def list_recent_activity(
    db: Session,
    organization_id: uuid.UUID,
    filters: AIAnalyticsFilterParams,
    *,
    skip: int = 0,
    limit: int = 20,
) -> AIAnalyticsActivityResponse:
    validate_date_range(filters.start_date, filters.end_date)

    total = int(
        db.scalar(
            _apply_filters(
                select(func.count(AIUsageEvent.id)),
                organization_id,
                filters,
            )
        )
        or 0
    )

    stmt = (
        _apply_filters(
            select(
                AIUsageEvent,
                User.first_name,
                User.last_name,
                User.email,
            ).outerjoin(User, User.id == AIUsageEvent.user_id),
            organization_id,
            filters,
        )
        .order_by(AIUsageEvent.created_at.desc(), AIUsageEvent.id.desc())
        .offset(skip)
        .limit(limit)
    )
    rows = db.execute(stmt).all()

    items: list[AIAnalyticsActivityItem] = []
    for event, first_name, last_name, email in rows:
        if event.user_id is None:
            user_name = "Removed User"
            user_email = None
        else:
            full_name = f"{first_name or ''} {last_name or ''}".strip()
            user_name = full_name or email or "Member"
            user_email = email

        items.append(
            AIAnalyticsActivityItem(
                id=event.id,
                created_at=event.created_at,
                user_id=event.user_id,
                user_name=user_name,
                user_email=user_email,
                department_id=event.department_id,
                department_name=event.department_name_snapshot or "Unassigned",
                operation_type=event.operation_type,
                is_internal=event.operation_type in AIOperationType.INTERNAL_OPERATIONS,
                provider=event.provider,
                model_name=event.model_name,
                input_tokens=event.input_tokens,
                output_tokens=event.output_tokens,
                total_tokens=event.total_tokens,
                usage_source=event.usage_source,
                estimated_cost_usd=event.estimated_cost_usd,
                currency=event.currency,
                cost_status=event.cost_status,
                latency_ms=event.latency_ms,
                status=event.status,
                error_code=event.error_code,
            )
        )

    return AIAnalyticsActivityResponse(
        items=items,
        total=total,
        skip=skip,
        limit=limit,
    )


def get_operation_breakdown(
    db: Session,
    organization_id: uuid.UUID,
    filters: AIAnalyticsFilterParams,
) -> AIAnalyticsOperationsResponse:
    validate_date_range(filters.start_date, filters.end_date)

    stmt = (
        _apply_filters(
            select(
                AIUsageEvent.operation_type,
                func.count(AIUsageEvent.id).label("request_count"),
                func.coalesce(
                    func.sum(case((AIUsageEvent.status == AIUsageStatus.SUCCESS, 1), else_=0)),
                    0,
                ).label("success_count"),
                func.coalesce(
                    func.sum(case((AIUsageEvent.status == AIUsageStatus.FAILED, 1), else_=0)),
                    0,
                ).label("failed_count"),
                func.sum(AIUsageEvent.input_tokens).label("input_tokens"),
                func.sum(AIUsageEvent.output_tokens).label("output_tokens"),
                func.sum(AIUsageEvent.total_tokens).label("total_tokens"),
            ),
            organization_id,
            filters,
        )
        .group_by(AIUsageEvent.operation_type)
        .order_by(func.count(AIUsageEvent.id).desc(), AIUsageEvent.operation_type.asc())
    )

    rows = db.execute(stmt).all()
    items: list[AIAnalyticsOperationRow] = []
    total_requests = 0
    for row in rows:
        req_count = int(row.request_count or 0)
        total_requests += req_count
        items.append(
            AIAnalyticsOperationRow(
                operation_type=row.operation_type,
                is_internal=row.operation_type in AIOperationType.INTERNAL_OPERATIONS,
                request_count=req_count,
                success_count=int(row.success_count or 0),
                failed_count=int(row.failed_count or 0),
                input_tokens=int(row.input_tokens) if row.input_tokens is not None else None,
                output_tokens=int(row.output_tokens) if row.output_tokens is not None else None,
                total_tokens=int(row.total_tokens) if row.total_tokens is not None else None,
            )
        )

    return AIAnalyticsOperationsResponse(operations=items, total_requests=total_requests)
