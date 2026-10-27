"""Pydantic schemas for CleverCrest AI RAG Service (Module 15).

Defines public, client-facing request and response models for authorized,
grounded question answering over organizational knowledge.

Public Contract Principle:
Strictly excludes internal chunk IDs, raw vector embeddings, internal similarity
scores, and raw system prompts from public API responses, while cleanly preserving
complete document and version provenance for reliable citations.
"""

from datetime import datetime, timezone
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field


class RAGQueryRequest(BaseModel):
    """Client request model for asking questions against organizational knowledge."""

    question: str = Field(
        ...,
        min_length=1,
        max_length=1000,
        description="Natural language question to answer using organizational knowledge.",
    )
    collection_id: uuid.UUID | None = Field(
        default=None,
        description="Optional collection filter to restrict RAG context scope.",
    )
    document_id: uuid.UUID | None = Field(
        default=None,
        description="Optional document filter to restrict RAG context to a single document.",
    )
    top_k: int = Field(
        default=5,
        ge=1,
        le=20,
        description="Maximum number of relevant context chunks to retrieve.",
    )
    min_score: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Optional minimum similarity score threshold (0.0 to 1.0).",
    )
    conversation_history: list[dict[str, str]] | None = Field(
        default=None,
        description="Optional recent conversation turns for multi-turn conversational grounding.",
    )
    allow_general_knowledge: bool = Field(
        default=False,
        description="Whether to permit Option C general knowledge fallback when no organizational knowledge matches.",
    )


class RAGSourceCitation(BaseModel):
    """Public citation model representing a grounded source reference.

    Excludes internal chunk IDs, token counts, and internal vector similarity scores.
    """

    model_config = ConfigDict(from_attributes=True)

    document_id: uuid.UUID = Field(..., description="Unique document identifier.")
    document_name: str = Field(..., description="Document title/filename.")
    document_version_id: uuid.UUID = Field(..., description="Exact active version identifier.")
    version_number: int = Field(..., description="Version number of the document.")
    collection_id: uuid.UUID = Field(..., description="Collection identifier.")
    collection_name: str = Field(..., description="Collection name.")
    page_number: int | None = Field(default=None, description="Page number where the passage was found.")
    snippet: str = Field(..., description="Exemplar excerpt or passage utilized from the source.")


class RAGQueryResponse(BaseModel):
    """Client-facing response model returning the grounded answer and citations."""

    question: str = Field(..., description="Original user question.")
    answer: str = Field(..., description="Grounded natural language answer synthesized from organizational knowledge.")
    sources: list[RAGSourceCitation] = Field(
        default_factory=list,
        description="Verified source citations grounding the answer.",
    )
    total_sources: int = Field(..., description="Total count of distinct cited sources.")
    model_name: str = Field(..., description="LLM model identifier used for synthesis.")
    execution_time_ms: float = Field(..., description="Total end-to-end processing latency in milliseconds.")
    context_utilized: bool = Field(
        ...,
        description="Whether sufficient relevant organizational knowledge was discovered to answer the question.",
    )
    response_mode: str = Field(
        default="grounded",
        description="Response mode classification: 'grounded', 'general_knowledge', 'partial', or 'insufficient_knowledge'.",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp when the RAG response was generated.",
    )
