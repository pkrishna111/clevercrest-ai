"""Pydantic v2 schemas for document management (Module 7 - Document Core).

Design rules:
- Organization always comes from the URL path, never from the request body.
- Write models forbid unknown fields (extra="forbid"), so clients cannot smuggle
  server-owned values.
- File upload is handled via multipart form fields.
- Responses expose clean metadata, version info, and status strings matching ORM enums.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


DOCUMENT_NAME_MAX_LENGTH = 255
DOCUMENT_DESCRIPTION_MAX_LENGTH = 5000


def _validate_name(value: str) -> str:
    if not value or not value.strip():
        raise ValueError("Document name cannot be empty.")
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


class DocumentVersionResponse(BaseModel):
    """Details of a single document version."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    version_number: int
    file_name: str
    file_size_bytes: int
    file_type: str
    mime_type: str
    checksum: str
    uploaded_by: UUID | None = None
    uploader_name: str | None = None
    is_current: bool = False
    approval_status: str = "draft"
    metadata_snapshot: dict | None = None
    created_at: datetime


class DocumentVersionListResponse(BaseModel):
    """List of versions for a document."""

    versions: list[DocumentVersionResponse]
    total: int
    current_version_id: UUID | None = None



class DocumentResponse(BaseModel):
    """Document metadata response."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    collection_id: UUID
    collection_name: str | None = None
    created_by_user_id: UUID | None = None
    created_by_name: str | None = None
    name: str
    file_type: str
    description: str | None = None
    tags: list[str] = Field(default_factory=list)
    language: str = "en"
    status: str
    approval_status: str = "draft"
    current_version_id: UUID | None = None
    current_version_number: int = 1
    published_version_id: UUID | None = None
    active_knowledge_version_id: UUID | None = None
    created_at: datetime
    updated_at: datetime
    expiry: datetime | None = None
    current_version: DocumentVersionResponse | None = None
    published_version: DocumentVersionResponse | None = None
    active_knowledge_version: DocumentVersionResponse | None = None


class DocumentListResponse(BaseModel):
    """List of documents in an organization."""

    documents: list[DocumentResponse]
    total: int


class DocumentMetadataUpdate(BaseModel):
    """Client request schema for updating document metadata."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=DOCUMENT_NAME_MAX_LENGTH)
    description: str | None = Field(default=None, max_length=DOCUMENT_DESCRIPTION_MAX_LENGTH)
    collection_id: UUID | None = None
    tags: list[str] | None = None
    language: str | None = Field(default=None, max_length=10)
    expiry: datetime | None = None

    @field_validator("name")
    @classmethod
    def validate_name_if_provided(cls, v: str | None) -> str | None:
        if v is not None:
            return _validate_name(v)
        return v

    @field_validator("tags")
    @classmethod
    def clean_tags_if_provided(cls, v: list[str] | None) -> list[str] | None:
        if v is not None:
            return _clean_tags(v)
        return v


class DocumentArchiveResponse(BaseModel):
    """Response returned upon archiving a document."""

    message: str
    id: UUID
    status: str


class DocumentMutationResponse(BaseModel):
    """Response returned upon document creation or update."""

    message: str
    document: DocumentResponse
