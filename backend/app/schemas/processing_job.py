"""Pydantic schemas for Document Processing Jobs (Module 10).

Adheres to CleverCrest AI API conventions:
- Strict typing with Pydantic v2
- CamelCase JSON serialization aliases matching frontend expectations
- Clear distinction between overall job status and sequential operational stages
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ProcessingStageResponse(BaseModel):
    """Presentation state for one of the six sequential processing stages."""

    model_config = ConfigDict(populate_by_name=True)

    id: str
    label: str
    state: str = Field(description="Stage state: 'completed' | 'current' | 'upcoming' | 'failed'")


class ProcessingJobResponse(BaseModel):
    """Processing job summary returned in lists and mutation responses."""

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)

    id: UUID
    organization_id: UUID = Field(alias="organizationId")
    document_id: UUID = Field(alias="documentId")
    document_name: str = Field(alias="documentName")
    file_type: str = Field(alias="fileType")
    version: str
    version_id: UUID = Field(alias="versionId")
    collection_id: UUID | None = Field(alias="collectionId", default=None)
    collection_name: str = Field(alias="collectionName", default="Shelf")
    status: str
    current_stage: str = Field(alias="currentStage")
    active_stage: ProcessingStageResponse | None = Field(alias="activeStage", default=None)
    stages: list[ProcessingStageResponse] = Field(default_factory=list)
    retry_count: int = Field(alias="retryCount", default=0)
    error_message: str | None = Field(alias="errorMessage", default=None)
    is_owner: bool = Field(alias="isOwner", default=False)
    can_execute: bool = Field(alias="canExecute", default=False)
    can_retry: bool = Field(alias="canRetry", default=False)
    started_at: datetime | None = Field(alias="startedAt", default=None)
    completed_at: datetime | None = Field(alias="completedAt", default=None)
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")


class ProcessingJobListResponse(BaseModel):
    """Collection of processing jobs with operational queue metrics."""

    model_config = ConfigDict(populate_by_name=True)

    jobs: list[ProcessingJobResponse]
    total: int
    queued_count: int = Field(alias="queuedCount", default=0)
    running_count: int = Field(alias="runningCount", default=0)
    completed_count: int = Field(alias="completedCount", default=0)
    failed_count: int = Field(alias="failedCount", default=0)
    generated_at: datetime = Field(
        alias="generatedAt",
        default_factory=datetime.utcnow,
    )


class ProcessingJobDetailResponse(BaseModel):
    """Detailed processing job state including attempt history and owner context."""

    model_config = ConfigDict(populate_by_name=True, from_attributes=True)

    id: UUID
    organization_id: UUID = Field(alias="organizationId")
    document_id: UUID = Field(alias="documentId")
    document_name: str = Field(alias="documentName")
    file_type: str = Field(alias="fileType")
    version: str
    version_id: UUID = Field(alias="versionId")
    collection_id: UUID | None = Field(alias="collectionId", default=None)
    collection_name: str = Field(alias="collectionName", default="Shelf")
    status: str
    current_stage: str = Field(alias="currentStage")
    active_stage: ProcessingStageResponse | None = Field(alias="activeStage", default=None)
    stages: list[ProcessingStageResponse] = Field(default_factory=list)
    retry_count: int = Field(alias="retryCount", default=0)
    error_code: str | None = Field(alias="errorCode", default=None)
    error_message: str | None = Field(alias="errorMessage", default=None)
    attempt_history: list[dict[str, Any]] = Field(alias="attemptHistory", default_factory=list)
    uploader_name: str | None = Field(alias="uploaderName", default=None)
    is_owner: bool = Field(alias="isOwner", default=False)
    can_execute: bool = Field(alias="canExecute", default=False)
    can_retry: bool = Field(alias="canRetry", default=False)
    started_at: datetime | None = Field(alias="startedAt", default=None)
    completed_at: datetime | None = Field(alias="completedAt", default=None)
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")
    generated_at: datetime = Field(
        alias="generatedAt",
        default_factory=datetime.utcnow,
    )


class ProcessingJobRetryResponse(BaseModel):
    """Response returned upon successfully requesting job retry."""

    model_config = ConfigDict(populate_by_name=True)

    message: str
    job: ProcessingJobResponse
