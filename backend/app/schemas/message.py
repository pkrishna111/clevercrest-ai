"""Schemas for CleverCrest AI Messages (Module 17: Messages).

Defines request and response structures for message persistence within conversation sessions.
Enforces that user-submitted payloads cannot spoof message role, author, or tenant boundaries.
"""

from datetime import datetime
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.message import MAX_MESSAGE_CONTENT_LENGTH, MessageRole


class MessageCreate(BaseModel):
    """Client payload for creating a new user message within a conversation."""

    content: str = Field(
        ...,
        min_length=1,
        max_length=MAX_MESSAGE_CONTENT_LENGTH,
        description="Text content of the message.",
    )

    @field_validator("content")
    @classmethod
    def validate_content(cls, v: str) -> str:
        trimmed = v.strip()
        if not trimmed:
            raise ValueError("Message content cannot be empty or whitespace-only.")
        return trimmed


class MessageResponse(BaseModel):
    """Client-facing representation of a message within a conversation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(..., description="Unique message identifier.")
    conversation_id: uuid.UUID = Field(..., description="Conversation identifier.")
    role: MessageRole = Field(..., description="Message role (user, assistant, system).")
    content: str = Field(..., description="Message content.")
    sources: list[dict[str, Any]] | None = Field(
        default=None,
        description="Optional grounded source citations for assistant messages.",
    )
    created_at: datetime = Field(..., description="Creation timestamp.")
    updated_at: datetime = Field(..., description="Last update timestamp.")


class MessageListResponse(BaseModel):
    """List of messages within a conversation session."""

    messages: list[MessageResponse] = Field(
        ..., description="Chronological list of messages."
    )
    total: int = Field(..., description="Total message count in the conversation.")
    skip: int = Field(default=0, ge=0, description="Offset used in pagination.")
    limit: int = Field(default=50, ge=1, le=200, description="Limit used in pagination.")
