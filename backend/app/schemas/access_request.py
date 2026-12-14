"""Pydantic v2 schemas for collection-level access requests."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AccessRequestCreate(BaseModel):
    """Payload to submit a request for collection access."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    collection_id: UUID
    department_id: UUID | None = Field(
        default=None,
        description="The selected department ID, or None for organization-wide collections.",
    )
    reason: str = Field(
        min_length=3,
        max_length=2000,
        description="Justification for needing access to the collection.",
    )


class AccessRequestReview(BaseModel):
    """Payload to review an access request."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["approved", "rejected", "revoked"]
    review_comment: str | None = Field(
        default=None,
        max_length=2000,
        description="Optional reviewer comment or rationale.",
    )


class RequestableDepartmentResponse(BaseModel):
    """Department available for selection in the access request modal."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID | None = None
    name: str
    is_org_wide: bool = False
    collection_count: int = 0


class RequestableDepartmentListResponse(BaseModel):
    """List of departments for access request collection discovery."""

    departments: list[RequestableDepartmentResponse]
    total: int


class RequestableCollectionResponse(BaseModel):
    """Collection that a member can request access to."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str | None = None
    department_id: UUID | None = None
    department_name: str | None = None


class RequestableCollectionListResponse(BaseModel):
    """List of requestable collections."""

    collections: list[RequestableCollectionResponse]
    total: int


class AccessRequestResponse(BaseModel):
    """One access request record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    collection_id: UUID
    collection_name: str
    department_id: UUID | None = None
    department_name: str | None = None
    requester_user_id: UUID
    requester_name: str
    requester_email: str
    reason: str
    status: str
    reviewed_by_user_id: UUID | None = None
    reviewed_by_name: str | None = None
    review_comment: str | None = None
    created_at: datetime
    reviewed_at: datetime | None = None


class AccessRequestListResponse(BaseModel):
    """List of access requests."""

    requests: list[AccessRequestResponse]
    total: int
    pending_count: int | None = None
