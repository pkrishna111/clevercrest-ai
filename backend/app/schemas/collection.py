"""Pydantic v2 schemas for collection management.

Design rules enforced here:
- Organization always comes from the URL path, never from the request body.
- Write models forbid unknown fields (extra="forbid"), so clients cannot smuggle
  server-owned values.
- Responses expose clean nested objects for owner and department alongside their IDs.
- Status and visibility are lowercase string enums matching the ORM values.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


COLLECTION_NAME_MAX_LENGTH = 255
COLLECTION_DESCRIPTION_MAX_LENGTH = 2000

# Accepted lifecycle statuses and visibility levels
CollectionStatusValue = str
CollectionVisibilityValue = str


def _validate_name(value: str) -> str:
    if not value or not value.strip():
        raise ValueError("Collection name cannot be empty.")
    return value.strip()


def _clean_tags(value: list[str]) -> list[str]:
    cleaned: list[str] = []
    for tag in value:
        if not isinstance(tag, str):
            continue
        trimmed = tag.strip()
        if trimmed and trimmed not in cleaned:
            cleaned.append(trimmed)
    return cleaned


class CollectionOwnerResponse(BaseModel):
    """Owner details embedded in collection responses."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    first_name: str
    last_name: str | None = None


class CollectionDepartmentResponse(BaseModel):
    """Department details embedded in collection responses."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str


class CollectionResponse(BaseModel):
    """One collection within an organization."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    name: str
    description: str | None = None
    owner_id: UUID
    owner: CollectionOwnerResponse
    department_id: UUID | None = None
    department: CollectionDepartmentResponse | None = None
    tags: list[str] = Field(default_factory=list)
    status: str
    visibility: str
    created_at: datetime
    updated_at: datetime
    document_count: int = 0
    approved_document_count: int = 0
    pending_approval_document_count: int = 0
    shared_department_ids: list[UUID] = Field(default_factory=list)


class CollectionShareCreate(BaseModel):
    """Payload to share a collection with another department."""

    model_config = ConfigDict(extra="forbid")

    department_id: UUID


class CollectionShareResponse(BaseModel):
    """Details of a collection department share."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    collection_id: UUID
    department_id: UUID
    department_name: str
    created_at: datetime
    created_by_user_id: UUID | None = None


class CollectionShareListResponse(BaseModel):
    """List of department shares for a collection."""

    shares: list[CollectionShareResponse]


class CollectionDetailResponse(CollectionResponse):
    """A collection detail view."""
    pass


class CollectionListResponse(BaseModel):
    """List of collections in the organization."""

    collections: list[CollectionResponse]


class CollectionMutationResponse(BaseModel):
    """Returned by create and update endpoints."""

    message: str
    collection: CollectionResponse | None = None


class CollectionCreate(BaseModel):
    """Payload to create a new collection.

    `organization_id` is supplied in the URL path.
    If `owner_id` is omitted, defaults to the current authenticated user.
    """

    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
    )

    name: str = Field(
        min_length=1,
        max_length=COLLECTION_NAME_MAX_LENGTH,
    )
    description: str | None = Field(
        default=None,
        max_length=COLLECTION_DESCRIPTION_MAX_LENGTH,
    )
    owner_id: UUID | None = None
    department_id: UUID | None = None
    tags: list[str] = Field(default_factory=list)
    status: CollectionStatusValue | None = None
    visibility: CollectionVisibilityValue | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_name(value)

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed or None

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str]) -> list[str]:
        return _clean_tags(value)


class CollectionUpdate(BaseModel):
    """Payload to partially update a collection.

    Omitted fields are left untouched.
    """

    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
    )

    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=COLLECTION_NAME_MAX_LENGTH,
    )
    description: str | None = Field(
        default=None,
        max_length=COLLECTION_DESCRIPTION_MAX_LENGTH,
    )
    owner_id: UUID | None = None
    department_id: UUID | None = None
    tags: list[str] | None = None
    status: CollectionStatusValue | None = None
    visibility: CollectionVisibilityValue | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_name(value)

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed or None

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return _clean_tags(value)
