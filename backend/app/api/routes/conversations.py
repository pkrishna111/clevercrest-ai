"""API routes for CleverCrest AI Conversations (Module 16).

Provides endpoints for private, multi-tenant user conversation sessions.
Enforces:
1. Authentication & Active Organization Membership.
2. 'documents.view' RBAC permission.
3. Strict creator/owner-only conversation isolation.
4. Non-disclosure 404 policy for missing or foreign conversations.
"""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, require_permission
from app.db.session import get_db
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.schemas.conversation import (
    ConversationCreate,
    ConversationListResponse,
    ConversationResponse,
    ConversationUpdate,
)
from app.services.conversation_service import ConversationService

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/organizations",
    tags=["Conversations"],
)


@router.post(
    "/{organization_id}/conversations",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new conversation",
    description="""
    Creates a new private conversation session for the authenticated user within the organization.

    Permissions:
    - User must be an active member with 'documents.view' permission.
    """,
)
def create_conversation(
    organization_id: UUID,
    payload: ConversationCreate,
    current_user: User = Depends(get_current_user),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> ConversationResponse:
    """Create a new conversation session."""
    service = ConversationService(db)
    return service.create_conversation(
        organization_id=organization_id,
        user_id=current_user.id,
        data=payload,
    )


@router.get(
    "/{organization_id}/conversations",
    response_model=ConversationListResponse,
    status_code=status.HTTP_200_OK,
    summary="List conversations",
    description="""
    Lists all private conversations owned by the authenticated user in this organization.
    Ordered by last update timestamp (most recent first).

    Permissions:
    - User must be an active member with 'documents.view' permission.
    """,
)
def list_conversations(
    organization_id: UUID,
    skip: int = Query(0, ge=0, description="Offset for pagination"),
    limit: int = Query(50, ge=1, le=100, description="Page size limit"),
    current_user: User = Depends(get_current_user),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> ConversationListResponse:
    """List the authenticated user's conversations in the organization."""
    service = ConversationService(db)
    conversations, total = service.list_conversations(
        organization_id=organization_id,
        user_id=current_user.id,
        skip=skip,
        limit=limit,
    )
    return ConversationListResponse(
        conversations=[ConversationResponse.model_validate(c) for c in conversations],
        total=total,
        skip=skip,
        limit=limit,
    )


@router.get(
    "/{organization_id}/conversations/{conversation_id}",
    response_model=ConversationResponse,
    status_code=status.HTTP_200_OK,
    summary="Get conversation details",
    description="""
    Retrieves a single conversation owned by the authenticated user.

    Permissions & Non-Disclosure:
    - Only the conversation owner can access it.
    - Returns 404 if the conversation does not exist, belongs to another user, or belongs to another organization.
    """,
)
def get_conversation(
    organization_id: UUID,
    conversation_id: UUID,
    current_user: User = Depends(get_current_user),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> ConversationResponse:
    """Retrieve a specific conversation."""
    service = ConversationService(db)
    conversation = service.get_conversation(
        organization_id=organization_id,
        user_id=current_user.id,
        conversation_id=conversation_id,
    )
    return ConversationResponse.model_validate(conversation)


@router.patch(
    "/{organization_id}/conversations/{conversation_id}",
    response_model=ConversationResponse,
    status_code=status.HTTP_200_OK,
    summary="Rename conversation",
    description="""
    Updates the title of a private conversation owned by the authenticated user.

    Permissions & Non-Disclosure:
    - Only the conversation owner can update it.
    - Returns 404 if the conversation does not exist, belongs to another user, or belongs to another organization.
    """,
)
def update_conversation(
    organization_id: UUID,
    conversation_id: UUID,
    payload: ConversationUpdate,
    current_user: User = Depends(get_current_user),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> ConversationResponse:
    """Update conversation title."""
    service = ConversationService(db)
    updated = service.update_conversation_title(
        organization_id=organization_id,
        user_id=current_user.id,
        conversation_id=conversation_id,
        data=payload,
    )
    return ConversationResponse.model_validate(updated)


@router.delete(
    "/{organization_id}/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete conversation",
    description="""
    Deletes a private conversation owned by the authenticated user.

    Permissions & Non-Disclosure:
    - Only the conversation owner can delete it.
    - Returns 404 if the conversation does not exist, belongs to another user, or belongs to another organization.
    """,
)
def delete_conversation(
    organization_id: UUID,
    conversation_id: UUID,
    current_user: User = Depends(get_current_user),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> None:
    """Delete a conversation session."""
    service = ConversationService(db)
    service.delete_conversation(
        organization_id=organization_id,
        user_id=current_user.id,
        conversation_id=conversation_id,
    )
