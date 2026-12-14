"""Schemas for CleverCrest AI Conversations (Module 16).

Defines request and response structures for conversation session management.
"""

from datetime import datetime
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.conversation import (
    DEFAULT_CONVERSATION_TITLE,
    MAX_CONVERSATION_TITLE_LENGTH,
)


class ConversationCreate(BaseModel):
    """Payload to create a new conversation."""

    title: str | None = Field(
        default=None,
        max_length=MAX_CONVERSATION_TITLE_LENGTH,
        description="Optional title for the conversation. Defaults to 'New Conversation'.",
    )

    @field_validator("title")
    @classmethod
    def normalize_title(cls, v: str | None) -> str:
        if v is None:
            return DEFAULT_CONVERSATION_TITLE
        trimmed = v.strip()
        if not trimmed:
            return DEFAULT_CONVERSATION_TITLE
        return trimmed


class ConversationUpdate(BaseModel):
    """Payload to update an existing conversation title."""

    title: str = Field(
        ...,
        min_length=1,
        max_length=MAX_CONVERSATION_TITLE_LENGTH,
        description="New title for the conversation.",
    )

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str) -> str:
        trimmed = v.strip()
        if not trimmed:
            raise ValueError("Conversation title cannot be empty or whitespace-only.")
        return trimmed


class ConversationResponse(BaseModel):
    """Client-facing representation of a conversation session."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(..., description="Unique conversation identifier.")
    organization_id: uuid.UUID = Field(..., description="Organization identifier.")
    user_id: uuid.UUID = Field(..., description="Owner user identifier.")
    title: str = Field(..., description="Conversation title.")
    created_at: datetime = Field(..., description="Creation timestamp.")
    updated_at: datetime = Field(..., description="Last update timestamp.")


class ConversationListResponse(BaseModel):
    """List of conversations belonging to the caller within the organization."""

    conversations: list[ConversationResponse] = Field(
        ..., description="User's conversations in the organization."
    )
    total: int = Field(..., description="Total count of conversations.")
    skip: int = Field(default=0, ge=0, description="Offset used in pagination.")
    limit: int = Field(default=50, ge=1, le=100, description="Limit used in pagination.")
