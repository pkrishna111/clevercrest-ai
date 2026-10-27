"""API routes for CleverCrest AI Messages (Module 17: Messages).

Endpoints for posting and listing messages within user conversations.
Strictly guarantees private ownership, organization tenancy, and non-disclosure.
"""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, require_permission
from app.db.session import get_db
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.schemas.message import (
    MessageCreate,
    MessageListResponse,
    MessageResponse,
)
from app.services.message_service import MessageService

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/organizations/{organization_id}/conversations/{conversation_id}/messages",
    tags=["Messages"],
)


@router.post(
    "",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Post a message to a conversation",
    description="""
    Posts a new user message to the specified conversation.

    Permissions:
    - User must be an active member of the organization with 'documents.view' permission.
    - User must be the owner of the conversation.
    - Role is strictly set to 'user' server-side.
    """,
)
def create_message(
    organization_id: UUID,
    conversation_id: UUID,
    payload: MessageCreate,
    current_user: User = Depends(get_current_user),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Create a new user message within the owned conversation."""
    service = MessageService(db)
    return service.create_user_message(
        organization_id=organization_id,
        conversation_id=conversation_id,
        user_id=current_user.id,
        data=payload,
    )


@router.get(
    "",
    response_model=MessageListResponse,
    status_code=status.HTTP_200_OK,
    summary="List messages in a conversation",
    description="""
    Retrieves the chronological message history for a conversation.

    Permissions:
    - User must be an active member of the organization with 'documents.view' permission.
    - User must be the owner of the conversation.
    """,
)
def list_messages(
    organization_id: UUID,
    conversation_id: UUID,
    skip: int = Query(0, ge=0, description="Offset for pagination"),
    limit: int = Query(50, ge=1, le=200, description="Limit for pagination"),
    current_user: User = Depends(get_current_user),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> MessageListResponse:
    """List messages within the owned conversation."""
    service = MessageService(db)
    messages, total = service.list_messages(
        organization_id=organization_id,
        conversation_id=conversation_id,
        user_id=current_user.id,
        skip=skip,
        limit=limit,
    )
    return MessageListResponse(
        messages=messages,
        total=total,
        skip=skip,
        limit=limit,
    )


@router.get(
    "/{message_id}",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Get a message by ID",
    description="""
    Retrieves a single message by ID within an owned conversation.

    Permissions:
    - User must be an active member of the organization with 'documents.view' permission.
    - User must be the owner of the conversation.
    """,
)
def get_message(
    organization_id: UUID,
    conversation_id: UUID,
    message_id: UUID,
    current_user: User = Depends(get_current_user),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Retrieve a single message within the owned conversation."""
    service = MessageService(db)
    return service.get_message(
        organization_id=organization_id,
        conversation_id=conversation_id,
        message_id=message_id,
        user_id=current_user.id,
    )
