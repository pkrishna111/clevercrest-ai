"""Message Service implementation for CleverCrest AI (Module 17: Messages).

Coordinates CRUD operations, pagination, and multi-tenant security for messages within conversations.
Guarantees:
- Messages inherit conversation ownership and organization scope.
- Strict non-disclosure policy: 404 returned if conversation does not exist or belongs to another user.
- Messages are retrieved in deterministic chronological order with stable secondary sort key.
- Clients cannot spoof roles, authors, or organization tenants.
"""

from datetime import datetime, timezone
import logging
from typing import Any, Sequence
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.conversation import Conversation
from app.models.message import Message, MessageRole
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipStatus,
)
from app.schemas.message import MessageCreate

logger = logging.getLogger(__name__)


class MessageService:
    """Service managing message persistence with strict conversation ownership and tenant isolation."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _require_owned_conversation(
        self,
        organization_id: uuid.UUID,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> Conversation:
        """Validate that the conversation exists, belongs to the organization, and is owned by the user.

        Adheres strictly to the non-disclosure policy: returns 404 if not found or owned by another user.
        """
        conversation = self.db.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.organization_id == organization_id,
                Conversation.user_id == user_id,
            )
        )
        if not conversation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found in this organization.",
            )
        return conversation

    def _require_active_membership(
        self,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> OrganizationMembership:
        """Verify the user is an active member of the organization."""
        membership = self.db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.status == OrganizationMembershipStatus.ACTIVE,
            )
        )
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have active access to this organization.",
            )
        return membership

    def create_user_message(
        self,
        organization_id: uuid.UUID,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        data: MessageCreate,
    ) -> Message:
        """Create a user message in an owned conversation.

        The message role is strictly set to 'user' server-side.
        """
        self._require_active_membership(organization_id, user_id)
        conversation = self._require_owned_conversation(
            organization_id, conversation_id, user_id
        )

        message = Message(
            id=uuid.uuid4(),
            conversation_id=conversation.id,
            role=MessageRole.USER.value,
            content=data.content,
            sources=None,
        )

        try:
            self.db.add(message)
            # Bump conversation updated_at
            conversation.updated_at = datetime.now(timezone.utc)
            self.db.commit()
            self.db.refresh(message)
            logger.info(
                "Created user message %s in conversation %s",
                message.id,
                conversation.id,
            )
            return message
        except Exception as exc:
            self.db.rollback()
            logger.exception("Failed to create message: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to persist message.",
            ) from exc

    def create_assistant_message(
        self,
        organization_id: uuid.UUID,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        content: str,
        sources: list[dict[str, Any]] | None = None,
    ) -> Message:
        """Create an assistant message in an owned conversation (for service-level orchestration)."""
        self._require_active_membership(organization_id, user_id)
        conversation = self._require_owned_conversation(
            organization_id, conversation_id, user_id
        )

        serialized_sources = None
        if sources is not None:
            serialized_sources = []
            for item in sources:
                if isinstance(item, dict):
                    serialized_sources.append({
                        k: str(v) if isinstance(v, uuid.UUID) else v
                        for k, v in item.items()
                    })
                else:
                    serialized_sources.append(item)

        message = Message(
            id=uuid.uuid4(),
            conversation_id=conversation.id,
            role=MessageRole.ASSISTANT.value,
            content=content,
            sources=serialized_sources,
        )

        try:
            self.db.add(message)
            # Bump conversation updated_at
            conversation.updated_at = datetime.now(timezone.utc)
            self.db.commit()
            self.db.refresh(message)
            logger.info(
                "Created assistant message %s in conversation %s",
                message.id,
                conversation.id,
            )
            return message
        except Exception as exc:
            self.db.rollback()
            logger.exception("Failed to create assistant message: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to persist assistant message.",
            ) from exc

    def list_messages(
        self,
        organization_id: uuid.UUID,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[Sequence[Message], int]:
        """List messages in an owned conversation in deterministic chronological order."""
        self._require_active_membership(organization_id, user_id)
        self._require_owned_conversation(organization_id, conversation_id, user_id)

        count_query = select(func.count(Message.id)).where(
            Message.conversation_id == conversation_id
        )
        total = self.db.scalar(count_query) or 0

        query = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc(), Message.id.asc())
            .offset(skip)
            .limit(limit)
        )
        messages = self.db.scalars(query).all()
        return messages, total

    def get_message(
        self,
        organization_id: uuid.UUID,
        conversation_id: uuid.UUID,
        message_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> Message:
        """Retrieve a specific message within an owned conversation."""
        self._require_active_membership(organization_id, user_id)
        self._require_owned_conversation(organization_id, conversation_id, user_id)

        message = self.db.scalar(
            select(Message).where(
                Message.id == message_id,
                Message.conversation_id == conversation_id,
            )
        )
        if not message:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Message not found in this conversation.",
            )
        return message
