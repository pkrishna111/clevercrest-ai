"""API route for CleverCrest AI Grounded RAG Question Answering (Module 15)."""

import logging
import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, require_permission
from app.db.session import get_db
from app.models.ai_usage_event import AIOperationType
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.schemas.rag import RAGQueryRequest, RAGQueryResponse
from app.services.ai_usage_service import AIUsageContext
from app.services.rag.service import RAGService

logger = logging.getLogger(__name__)

router = APIRouter(tags=["RAG & Knowledge Assistance"])


@router.post(
    "/organizations/{organization_id}/rag/query",
    response_model=RAGQueryResponse,
    status_code=status.HTTP_200_OK,
    summary="Ask a question grounded in authorized organizational knowledge",
    description="""
    Performs grounded semantic retrieval and answers user questions strictly using
    active published organizational knowledge.

    Security & Access Control:
    - User must be authenticated and an active member of `organization_id`.
    - User must hold the `documents.view` permission.
    - If `collection_id` or `document_id` are provided, verifies active ownership.
    - Public response strictly hides internal chunk IDs, raw embeddings, and internal similarity scores.
    """,
)
def ask_organizational_knowledge(
    organization_id: uuid.UUID,
    payload: RAGQueryRequest,
    current_user: User = Depends(get_current_user),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> RAGQueryResponse:
    """Execute grounded question answering over organizational knowledge."""
    rag_service = RAGService()
    return rag_service.answer_question(
        db=db,
        organization_id=organization_id,
        user_id=current_user.id,
        request=payload,
        usage_context=AIUsageContext(operation_type=AIOperationType.RAG_QUERY),
    )
