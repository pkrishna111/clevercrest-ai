"""Conversation Service implementation for CleverCrest AI (Module 16: Conversations).

Coordinates CRUD operations, pagination, and multi-tenant security for user conversation sessions.
Strictly guarantees that conversations are private to their creator within the organization.
"""

from datetime import datetime, timezone
import logging
from typing import Sequence
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.conversation import Conversation, DEFAULT_CONVERSATION_TITLE
from app.models.organization import Organization, OrganizationStatus
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipStatus,
)
from app.schemas.conversation import ConversationCreate, ConversationUpdate

logger = logging.getLogger(__name__)


class ConversationService:
    """Service managing conversation sessions with strict ownership and tenant isolation."""

    def __init__(self, db: Session) -> None:
        self.db = db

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

    def create_conversation(
        self,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        data: ConversationCreate,
    ) -> Conversation:
        """Create a new private conversation session for the authenticated user."""
        self._require_active_membership(organization_id, user_id)

        conversation = Conversation(
            id=uuid.uuid4(),
            organization_id=organization_id,
            user_id=user_id,
            title=data.title or DEFAULT_CONVERSATION_TITLE,
        )

        try:
            self.db.add(conversation)
            self.db.commit()
            self.db.refresh(conversation)
            logger.info(
                "Created conversation %s for user %s in org %s",
                conversation.id,
                user_id,
                organization_id,
            )
            return conversation
        except Exception as exc:
            self.db.rollback()
            logger.error("Failed to create conversation: %s", exc, exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to create conversation session.",
            ) from exc

    def list_conversations(
        self,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[Sequence[Conversation], int]:
        """List all conversations owned by the user in this organization with stable ordering."""
        self._require_active_membership(organization_id, user_id)

        base_filter = [
            Conversation.organization_id == organization_id,
            Conversation.user_id == user_id,
        ]

        # Total count
        total = self.db.scalar(
            select(func.count(Conversation.id)).where(*base_filter)
        ) or 0

        # Paginated items ordered descending by last updated, then id for determinism
        stmt = (
            select(Conversation)
            .where(*base_filter)
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
            .offset(max(0, skip))
            .limit(max(1, min(100, limit)))
        )
        conversations = self.db.scalars(stmt).all()

        return conversations, total

    def get_conversation(
        self,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
    ) -> Conversation:
        """Retrieve a specific conversation owned by the authenticated user.

        Non-Disclosure Policy:
        Returns 404 if the conversation does not exist, belongs to another user,
        or belongs to another organization, to avoid leaking private state.
        """
        self._require_active_membership(organization_id, user_id)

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

    def update_conversation_title(
        self,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
        data: ConversationUpdate,
    ) -> Conversation:
        """Update the title of a user's private conversation."""
        conversation = self.get_conversation(organization_id, user_id, conversation_id)

        conversation.title = data.title

        try:
            self.db.commit()
            self.db.refresh(conversation)
            logger.info(
                "Updated title for conversation %s to '%s'",
                conversation.id,
                conversation.title,
            )
            return conversation
        except Exception as exc:
            self.db.rollback()
            logger.error("Failed to update conversation title: %s", exc, exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to update conversation title.",
            ) from exc

    def delete_conversation(
        self,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID,
    ) -> None:
        """Delete a user's private conversation."""
        conversation = self.get_conversation(organization_id, user_id, conversation_id)

        try:
            self.db.delete(conversation)
            self.db.commit()
            logger.info("Deleted conversation %s", conversation_id)
        except Exception as exc:
            self.db.rollback()
            logger.error("Failed to delete conversation: %s", exc, exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to delete conversation session.",
            ) from exc
