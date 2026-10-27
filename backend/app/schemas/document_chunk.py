"""Pydantic schemas for Document Chunks (Module 11 - Document Processing Engine)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DocumentChunkResponse(BaseModel):
    """Schema representing a single deterministic document chunk."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    organization_id: UUID = Field(alias="organizationId")
    document_id: UUID = Field(alias="documentId")
    document_version_id: UUID = Field(alias="documentVersionId")
    collection_id: UUID | None = Field(default=None, alias="collectionId")
    chunk_index: int = Field(alias="chunkIndex")
    content: str
    char_count: int = Field(alias="charCount")
    token_count: int = Field(alias="tokenCount")
    provenance: dict[str, Any]
    metadata_snapshot: dict[str, Any] = Field(alias="metadataSnapshot")
    checksum: str
    created_at: datetime = Field(alias="createdAt")


class DocumentChunkListResponse(BaseModel):
    """Schema for paginated document chunks listing."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    chunks: list[DocumentChunkResponse]
    total: int
    document_id: UUID = Field(alias="documentId")
    version_id: UUID = Field(alias="versionId")
    version_number: int | None = Field(default=None, alias="versionNumber")
    generated_at: datetime = Field(alias="generatedAt")
