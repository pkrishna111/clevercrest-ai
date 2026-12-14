"""Knowledge Retrieval API routes for CleverCrest AI (Module 14: Retrieval Engine).

Exposes permission-aware semantic search endpoints for active organizational knowledge.
"""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import require_permission
from app.db.session import get_db
from app.models.organization_membership import OrganizationMembership
from app.schemas.retrieval import (
    KnowledgeRetrievalRequest,
    KnowledgeRetrievalResponse,
)
from app.services.retrieval_service import RetrievalService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="", tags=["Knowledge Retrieval"])


@router.post(
    "/organizations/{organization_id}/knowledge/retrieve",
    response_model=KnowledgeRetrievalResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve active published knowledge using semantic vector search",
    description=(
        "Performs permission-aware semantic retrieval over active published document chunks "
        "within the specified organization. Strictly isolates tenants and enforces governance boundaries."
    ),
)
def retrieve_organization_knowledge(
    organization_id: UUID,
    payload: KnowledgeRetrievalRequest,
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> KnowledgeRetrievalResponse:
    """Execute semantic vector retrieval for the authenticated user and organization."""
    service = RetrievalService()
    return service.retrieve_knowledge(
        db=db,
        organization_id=organization_id,
        user_id=current_membership.user_id,
        request=payload,
    )
