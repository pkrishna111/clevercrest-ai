"""Pydantic schemas for Document Governance & Approvals (Module 9).

Matches both the backend domain standards and the frontend Approval Queue contract.
Supports camelCase serialization aliases so the frontend receives exact expected keys.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ApprovalHistoryEventResponse(BaseModel):
    """A single recorded event in the review audit timeline."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    action: str
    actor_name: str = Field(alias="actorName", default="System")
    occurred_at: datetime = Field(alias="occurredAt")
    comment: str | None = None
    from_status: str | None = Field(alias="fromStatus", default=None)
    to_status: str = Field(alias="toStatus", default="submitted")


class ApprovalQueueItemResponse(BaseModel):
    """Document awaiting review, presented to the governance console."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    document_id: UUID = Field(alias="documentId")
    document_name: str = Field(alias="documentName")
    file_type: str = Field(alias="fileType")
    version: str
    version_id: UUID = Field(alias="versionId")
    uploader_name: str = Field(alias="uploaderName")
    collection_id: UUID = Field(alias="collectionId")
    collection_name: str = Field(alias="collectionName")
    updated_at: datetime = Field(alias="updatedAt")
    submitted_at: datetime = Field(alias="submittedAt")
    uploaded_at: datetime = Field(alias="uploadedAt")
    status: str
    reviewer_name: str | None = Field(alias="reviewerName", default=None)
    requester_id: UUID | None = Field(alias="requesterId", default=None)
    approval_history: list[ApprovalHistoryEventResponse] = Field(
        alias="approvalHistory",
        default_factory=list,
    )


class ApprovalQueueListResponse(BaseModel):
    """List of documents awaiting review in an organization."""

    model_config = ConfigDict(populate_by_name=True)

    items: list[ApprovalQueueItemResponse]
    total: int
    generated_at: datetime = Field(
        alias="generatedAt",
        default_factory=datetime.utcnow,
    )


class ApprovalDetailResponse(BaseModel):
    """Detailed review information for a specific document version."""

    model_config = ConfigDict(populate_by_name=True)

    item: ApprovalQueueItemResponse
    review_id: UUID = Field(alias="reviewId")
    requester_id: UUID | None = Field(alias="requesterId", default=None)
    reviewer_id: UUID | None = Field(alias="reviewerId", default=None)
    status: str
    decision: str | None = None
    comment: str | None = None
    current_review: dict | None = Field(alias="currentReview", default=None)
    version_details: dict | None = Field(alias="versionDetails", default=None)
    generated_at: datetime = Field(
        alias="generatedAt",
        default_factory=datetime.utcnow,
    )


class SubmitForReviewRequest(BaseModel):
    """Payload to submit a document version for governance review."""

    model_config = ConfigDict(extra="forbid")

    version_id: UUID | None = None
    comment: str | None = Field(default=None, max_length=2000)


class ReviewDecisionRequest(BaseModel):
    """Payload to decide or transition a review."""

    model_config = ConfigDict(extra="forbid")

    action: str = Field(
        description="Review decision action: 'approve', 'reject', 'request_revision', or 'claim'",
    )
    comment: str | None = Field(
        default=None,
        max_length=2000,
        description="Mandatory for 'reject' and 'request_revision'. Optional for 'approve'.",
    )


class ResubmitReviewRequest(BaseModel):
    """Payload to resubmit a revision-requested version."""

    model_config = ConfigDict(extra="forbid")

    comment: str | None = Field(
        default=None,
        max_length=2000,
        description="Explanation of corrections made in this submission.",
    )
