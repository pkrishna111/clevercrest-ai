"""API routes for CleverCrest AI Chat Orchestration (Module 18: AI Chat).

Exposes full-turn conversational RAG endpoints:
- POST /organizations/{organization_id}/conversations/{conversation_id}/chat
- POST /ai/conversations/{conversation_id}/messages (authoritative roadmap specification)

Coordinates user message persistence, authorized knowledge retrieval, LLM generation,
and assistant message persistence with verified source citations.
"""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, require_permission
from app.db.session import get_db
from app.models.conversation import Conversation
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipStatus,
)
from app.models.user import User
from app.schemas.chat import ChatMessageRequest, ChatMessageResponse
from app.services.chat_orchestration_service import ChatOrchestrationService

logger = logging.getLogger(__name__)

router = APIRouter(tags=["AI Chat"])


@router.post(
    "/organizations/{organization_id}/conversations/{conversation_id}/chat",
    response_model=ChatMessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Submit question and receive grounded AI answer",
    description="""
    Coordinates an end-to-end conversational AI turn:
    1. Persists the user message in the specified conversation.
    2. Performs permission-aware retrieval over authorized organizational knowledge.
    3. Synthesizes a grounded answer using the configured LLM provider.
    4. Persists the assistant message with verified source citations.
    5. Returns both persisted turns and citation metadata.

    Permissions:
    - User must be an active member of the organization with 'documents.view' permission.
    - User must be the owner of the conversation.
    """,
)
def chat_turn(
    organization_id: UUID,
    conversation_id: UUID,
    payload: ChatMessageRequest,
    idempotency_key_header: str | None = Header(None, alias="Idempotency-Key"),
    current_user: User = Depends(get_current_user),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> ChatMessageResponse:
    """Execute a complete conversational AI turn."""
    if not payload.idempotency_key and idempotency_key_header:
        payload.idempotency_key = idempotency_key_header

    service = ChatOrchestrationService(db)
    return service.send_message(
        organization_id=organization_id,
        conversation_id=conversation_id,
        user_id=current_user.id,
        request=payload,
    )


@router.post(
    "/ai/conversations/{conversation_id}/messages",
    response_model=ChatMessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Submit message to conversation (Authoritative Roadmap Route)",
    description="""
    Authoritative specification endpoint for conversational AI turns.
    Resolves organization context directly from the verified owned conversation.
    """,
)
def chat_turn_authoritative(
    conversation_id: UUID,
    payload: ChatMessageRequest,
    idempotency_key_header: str | None = Header(None, alias="Idempotency-Key"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatMessageResponse:
    """Execute conversational turn resolving organization tenancy from conversation ownership."""
    # Find owned conversation to determine organization_id
    conversation = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == current_user.id,
        )
    )
    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )

    # Verify active membership in the conversation's organization
    membership = db.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == conversation.organization_id,
            OrganizationMembership.user_id == current_user.id,
            OrganizationMembership.status == OrganizationMembershipStatus.ACTIVE,
        )
    )
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have active access to this organization.",
        )

    if not payload.idempotency_key and idempotency_key_header:
        payload.idempotency_key = idempotency_key_header

    service = ChatOrchestrationService(db)
    return service.send_message(
        organization_id=conversation.organization_id,
        conversation_id=conversation_id,
        user_id=current_user.id,
        request=payload,
    )
