"""Schemas for CleverCrest AI Chat Orchestration (Module 18: AI Chat).

Defines client request and response structures for full-turn conversational RAG interactions.
"""

from datetime import datetime, timezone
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.message import MessageResponse
from app.schemas.rag import RAGSourceCitation


class ChatMessageRequest(BaseModel):
    """Client request to submit a question/message to the AI Assistant within a conversation."""

    message: str | None = Field(
        default=None,
        max_length=5000,
        description="Natural language question or query to ask the AI assistant.",
    )
    content: str | None = Field(
        default=None,
        max_length=5000,
        description="Alternative field name for the user question.",
    )
    idempotency_key: str | None = Field(
        default=None,
        max_length=128,
        description="Optional client turn identifier to guarantee idempotency across retries.",
    )
    collection_id: uuid.UUID | None = Field(
        default=None,
        description="Optional collection filter to restrict retrieval context scope.",
    )
    document_id: uuid.UUID | None = Field(
        default=None,
        description="Optional document filter to restrict retrieval context to a single document.",
    )
    top_k: int = Field(
        default=5,
        ge=1,
        le=20,
        description="Maximum number of relevant context passages to retrieve.",
    )
    min_score: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Optional minimum similarity score threshold (0.0 to 1.0).",
    )

    @model_validator(mode="after")
    def validate_content_payload(self) -> "ChatMessageRequest":
        raw = self.message or self.content
        if not raw:
            raise ValueError("Message content cannot be empty.")
        trimmed = raw.strip()
        if not trimmed:
            raise ValueError("Message content cannot be empty or whitespace-only.")
        self.message = trimmed
        return self


class ChatMessageResponse(BaseModel):
    """Full-turn conversational response containing persisted user and assistant messages with citations."""

    model_config = ConfigDict(from_attributes=True)

    conversation_id: uuid.UUID = Field(..., description="Conversation session identifier.")
    conversation_title: str | None = Field(
        default=None,
        description="Current or auto-generated title of the conversation.",
    )
    user_message: MessageResponse = Field(..., description="Persisted user message turn.")
    assistant_message: MessageResponse = Field(..., description="Persisted assistant message turn.")
    sources: list[RAGSourceCitation] = Field(
        default_factory=list,
        description="Verified source citations grounding the assistant answer.",
    )
    context_utilized: bool = Field(
        ...,
        description="Whether relevant organizational knowledge was discovered and utilized.",
    )
    response_mode: str = Field(
        default="grounded",
        description="Response mode classification: 'grounded', 'general_knowledge', 'partial', or 'insufficient_knowledge'.",
    )
    execution_time_ms: float = Field(
        ...,
        description="Total end-to-end processing latency in milliseconds.",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp when the chat turn was completed.",
    )
