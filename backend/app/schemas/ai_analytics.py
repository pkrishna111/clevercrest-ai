"""Pydantic v2 response schemas for Owner-only AI Analytics."""

from datetime import date, datetime
from decimal import Decimal
import uuid

from pydantic import BaseModel, ConfigDict, Field


class AIAnalyticsCoverageSummary(BaseModel):
    """Coverage counts explaining partial token or pricing availability."""

    model_config = ConfigDict(populate_by_name=True)

    usage_known_count: int = Field(alias="usageKnownCount", default=0)
    usage_unavailable_count: int = Field(alias="usageUnavailableCount", default=0)
    cost_known_count: int = Field(alias="costKnownCount", default=0)
    cost_estimated_count: int = Field(alias="costEstimatedCount", default=0)
    cost_free_count: int = Field(alias="costFreeCount", default=0)
    cost_unavailable_count: int = Field(alias="costUnavailableCount", default=0)


class AIAnalyticsFilterOption(BaseModel):
    value: str
    label: str


class AIAnalyticsFilterOptions(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    providers: list[str] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)
    operation_types: list[str] = Field(alias="operationTypes", default_factory=list)
    departments: list[AIAnalyticsFilterOption] = Field(default_factory=list)
    users: list[AIAnalyticsFilterOption] = Field(default_factory=list)


class AIAnalyticsTrendBucket(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    bucket_start: date = Field(alias="bucketStart")
    label: str
    request_count: int = Field(alias="requestCount")
    success_count: int = Field(alias="successCount")
    failed_count: int = Field(alias="failedCount")
    user_facing_count: int = Field(alias="userFacingCount")
    internal_count: int = Field(alias="internalCount")
    input_tokens: int | None = Field(alias="inputTokens", default=None)
    output_tokens: int | None = Field(alias="outputTokens", default=None)
    total_tokens: int | None = Field(alias="totalTokens", default=None)
    estimated_cost_usd: Decimal | None = Field(alias="estimatedCostUsd", default=None)
    usage_known_count: int = Field(alias="usageKnownCount", default=0)
    cost_known_count: int = Field(alias="costKnownCount", default=0)


class AIAnalyticsOverviewResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    organization_id: uuid.UUID = Field(alias="organizationId")
    total_requests: int = Field(alias="totalRequests")
    successful_requests: int = Field(alias="successfulRequests")
    failed_requests: int = Field(alias="failedRequests")
    user_facing_requests: int = Field(alias="userFacingRequests")
    internal_requests: int = Field(alias="internalRequests")
    test_requests: int = Field(alias="testRequests", default=0)
    input_tokens: int | None = Field(alias="inputTokens", default=None)
    output_tokens: int | None = Field(alias="outputTokens", default=None)
    total_tokens: int | None = Field(alias="totalTokens", default=None)
    estimated_cost_usd: Decimal | None = Field(alias="estimatedCostUsd", default=None)
    currency: str = "USD"
    distinct_models_count: int = Field(alias="distinctModelsCount", default=0)
    coverage: AIAnalyticsCoverageSummary
    bucket_granularity: str = Field(alias="bucketGranularity", default="day")
    trends: list[AIAnalyticsTrendBucket] = Field(default_factory=list)
    filter_options: AIAnalyticsFilterOptions = Field(
        alias="filterOptions",
        default_factory=AIAnalyticsFilterOptions,
    )


class AIAnalyticsTrendsResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    bucket_granularity: str = Field(alias="bucketGranularity", default="day")
    buckets: list[AIAnalyticsTrendBucket] = Field(default_factory=list)


class AIAnalyticsDepartmentRow(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    department_id: uuid.UUID | None = Field(alias="departmentId", default=None)
    department_name: str = Field(alias="departmentName")
    is_unassigned: bool = Field(alias="isUnassigned", default=False)
    request_count: int = Field(alias="requestCount")
    success_count: int = Field(alias="successCount")
    failed_count: int = Field(alias="failedCount")
    input_tokens: int | None = Field(alias="inputTokens", default=None)
    output_tokens: int | None = Field(alias="outputTokens", default=None)
    total_tokens: int | None = Field(alias="totalTokens", default=None)
    estimated_cost_usd: Decimal | None = Field(alias="estimatedCostUsd", default=None)
    currency: str = "USD"
    coverage: AIAnalyticsCoverageSummary


class AIAnalyticsDepartmentsResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    departments: list[AIAnalyticsDepartmentRow] = Field(default_factory=list)
    total: int = 0


class AIAnalyticsModelRow(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    provider: str
    model_name: str = Field(alias="modelName")
    request_count: int = Field(alias="requestCount")
    success_count: int = Field(alias="successCount")
    failed_count: int = Field(alias="failedCount")
    input_tokens: int | None = Field(alias="inputTokens", default=None)
    output_tokens: int | None = Field(alias="outputTokens", default=None)
    total_tokens: int | None = Field(alias="totalTokens", default=None)
    estimated_cost_usd: Decimal | None = Field(alias="estimatedCostUsd", default=None)
    currency: str = "USD"
    avg_latency_ms: float | None = Field(alias="avgLatencyMs", default=None)
    coverage: AIAnalyticsCoverageSummary


class AIAnalyticsModelsResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    models: list[AIAnalyticsModelRow] = Field(default_factory=list)
    total: int = 0


class AIAnalyticsUserRow(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    user_id: uuid.UUID | None = Field(alias="userId", default=None)
    user_name: str = Field(alias="userName")
    user_email: str | None = Field(alias="userEmail", default=None)
    department_names: list[str] = Field(alias="departmentNames", default_factory=list)
    request_count: int = Field(alias="requestCount")
    success_count: int = Field(alias="successCount")
    failed_count: int = Field(alias="failedCount")
    input_tokens: int | None = Field(alias="inputTokens", default=None)
    output_tokens: int | None = Field(alias="outputTokens", default=None)
    total_tokens: int | None = Field(alias="totalTokens", default=None)
    estimated_cost_usd: Decimal | None = Field(alias="estimatedCostUsd", default=None)
    currency: str = "USD"
    coverage: AIAnalyticsCoverageSummary


class AIAnalyticsUsersResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    users: list[AIAnalyticsUserRow] = Field(default_factory=list)
    total: int = 0


class AIAnalyticsActivityItem(BaseModel):
    """Metadata-only AI activity item (no prompts, messages, chunks, or answers)."""

    model_config = ConfigDict(populate_by_name=True)

    id: uuid.UUID
    created_at: datetime = Field(alias="createdAt")
    user_id: uuid.UUID | None = Field(alias="userId", default=None)
    user_name: str = Field(alias="userName")
    user_email: str | None = Field(alias="userEmail", default=None)
    department_id: uuid.UUID | None = Field(alias="departmentId", default=None)
    department_name: str = Field(alias="departmentName")
    operation_type: str = Field(alias="operationType")
    is_internal: bool = Field(alias="isInternal", default=False)
    provider: str
    model_name: str = Field(alias="modelName")
    input_tokens: int | None = Field(alias="inputTokens", default=None)
    output_tokens: int | None = Field(alias="outputTokens", default=None)
    total_tokens: int | None = Field(alias="totalTokens", default=None)
    usage_source: str = Field(alias="usageSource")
    estimated_cost_usd: Decimal | None = Field(alias="estimatedCostUsd", default=None)
    currency: str = "USD"
    cost_status: str = Field(alias="costStatus")
    latency_ms: int | None = Field(alias="latencyMs", default=None)
    status: str
    error_code: str | None = Field(alias="errorCode", default=None)


class AIAnalyticsActivityResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    items: list[AIAnalyticsActivityItem] = Field(default_factory=list)
    total: int = 0
    skip: int = 0
    limit: int = 20


class AIAnalyticsOperationRow(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    operation_type: str = Field(alias="operationType")
    is_internal: bool = Field(alias="isInternal", default=False)
    request_count: int = Field(alias="requestCount")
    success_count: int = Field(alias="successCount")
    failed_count: int = Field(alias="failedCount")
    input_tokens: int | None = Field(alias="inputTokens", default=None)
    output_tokens: int | None = Field(alias="outputTokens", default=None)
    total_tokens: int | None = Field(alias="totalTokens", default=None)


class AIAnalyticsOperationsResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    operations: list[AIAnalyticsOperationRow] = Field(default_factory=list)
    total_requests: int = Field(alias="totalRequests", default=0)
