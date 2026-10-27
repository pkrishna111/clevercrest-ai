"""Schemas for Knowledge Retrieval Engine (Module 14).

Defines request and response structures for permission-aware semantic search,
top-K vector retrieval, provenance citations, and confidence scoring.
"""

from datetime import datetime, timezone
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeRetrievalRequest(BaseModel):
    """Request payload for semantic knowledge retrieval."""

    query: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="Natural language search query or question.",
    )
    top_k: int = Field(
        default=5,
        ge=1,
        le=50,
        description="Maximum number of relevant chunks to retrieve.",
    )
    collection_id: uuid.UUID | None = Field(
        default=None,
        description="Optional collection filter to restrict retrieval scope.",
    )
    document_id: uuid.UUID | None = Field(
        default=None,
        description="Optional document filter to restrict retrieval to a single document.",
    )
    min_score: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Optional minimum similarity score threshold (0.0 to 1.0).",
    )


class RetrievalProvenance(BaseModel):
    """Detailed structural provenance for a retrieved chunk."""

    page_start: int | None = None
    page_end: int | None = None
    section: str | None = None
    token_count: int | None = None
    char_count: int | None = None


class KnowledgeRetrievalHit(BaseModel):
    """Individual chunk match returned from semantic retrieval with provenance."""

    model_config = ConfigDict(from_attributes=True)

    chunk_id: uuid.UUID = Field(..., description="Unique chunk identifier.")
    chunk_index: int = Field(..., description="0-indexed position within the document version.")
    content: str = Field(..., description="Extracted text chunk content.")
    score: float = Field(..., description="Cosine similarity score (0.0 to 1.0).")
    document_id: uuid.UUID = Field(..., description="Parent document identifier.")
    document_name: str = Field(..., description="Document title/filename.")
    document_version_id: uuid.UUID = Field(..., description="Exact active version identifier.")
    version_number: int = Field(..., description="Version number of the document.")
    collection_id: uuid.UUID = Field(..., description="Collection identifier.")
    collection_name: str = Field(..., description="Collection name.")
    approval_status: str = Field(..., description="Governance approval status (always approved/published/indexed).")
    provenance: dict[str, Any] = Field(default_factory=dict, description="Structural and page provenance.")


class KnowledgeRetrievalResponse(BaseModel):
    """Response returned from semantic knowledge retrieval."""

    query: str = Field(..., description="Original search query.")
    hits: list[KnowledgeRetrievalHit] = Field(..., description="Ranked list of matching knowledge chunks.")
    total_hits: int = Field(..., description="Number of returned hits.")
    model_name: str = Field(..., description="Embedding model used for query vectorization.")
    execution_time_ms: float = Field(..., description="Total retrieval latency in milliseconds.")
    retrieved_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp when retrieval was executed.",
    )
