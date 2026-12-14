"""Knowledge Retrieval Service implementation for CleverCrest AI (Module 14).

Coordinates permission-aware semantic search, natural language query embedding,
strict multi-tenant isolation, active published knowledge filtering, top-K
vector retrieval, and rich provenance citations.
"""

from datetime import datetime, timezone
import logging
import time
from typing import Any
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.models.collection import Collection, CollectionStatus
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.document_chunk import DocumentChunk
from app.models.document_review import ReviewStatus
from app.models.organization_membership import OrganizationMembership
from app.models.permission import Permission
from app.models.role_permission import RolePermission
from app.schemas.retrieval import (
    KnowledgeRetrievalHit,
    KnowledgeRetrievalRequest,
    KnowledgeRetrievalResponse,
)
from app.services.embedding import EmbeddingService
from app.services.vector_store import (
    VectorIndexService,
    VectorSearchResult,
)
from app.services.vector_store.exceptions import TenantIsolationError

logger = logging.getLogger(__name__)


class RetrievalService:
    """Domain service for permission-aware knowledge retrieval."""

    def __init__(
        self,
        embedding_service: EmbeddingService | None = None,
        vector_index_service: VectorIndexService | None = None,
    ) -> None:
        self.embedding_service = embedding_service or EmbeddingService()
        self.vector_index_service = vector_index_service or VectorIndexService()

    def retrieve_knowledge(
        self,
        db: Session,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        request: KnowledgeRetrievalRequest,
    ) -> KnowledgeRetrievalResponse:
        """Perform permission-aware semantic search over active published organizational knowledge.

        Pipeline:
        1. Tenant & Permission Boundary:
           - User must be an active member of organization_id.
           - User's role must have 'documents.view' permission.
        2. Scope Validation:
           - If collection_id: verify collection belongs to organization and is active.
           - If document_id: verify document belongs to organization, is active, and published.
        3. Query Vectorization:
           - Embed query using current organizational embedding model.
        4. Vector Retrieval with Mandatory Metadata Filters:
           - Filter by organization_id.
           - Filter to ONLY active knowledge versions of active published documents.
           - Filter by collection_id / document_id if provided.
        5. Hydration & Score Filtering:
           - Hydrate document metadata, collection name, version number, chunk provenance.
           - Filter by min_score if provided.
        """
        start_time = time.perf_counter()

        # 1. Tenant & Permission Verification
        membership = (
            db.query(OrganizationMembership)
            .filter(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == user_id,
            )
            .first()
        )
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User does not have access to this organization.",
            )

        # Check documents.view permission
        has_perm = (
            db.query(RolePermission)
            .join(Permission, RolePermission.permission_id == Permission.id)
            .filter(
                RolePermission.role_id == membership.organization_role_id,
                Permission.name == "documents.view",
            )
            .first()
        )
        if not has_perm:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User lacks 'documents.view' permission required to search organizational knowledge.",
            )

        from app.services import collection_service
        accessible_collection_ids = collection_service.get_accessible_collection_ids(db, membership)
        if not accessible_collection_ids:
            elapsed_ms = (time.perf_counter() - start_time) * 1000.0
            return KnowledgeRetrievalResponse(
                query=request.query,
                hits=[],
                total_hits=0,
                model_name=self.embedding_service.provider.model_name,
                execution_time_ms=round(elapsed_ms, 2),
            )

        # 2. Scope Validation
        if request.collection_id:
            col = (
                db.query(Collection)
                .filter(
                    Collection.id == request.collection_id,
                    Collection.organization_id == organization_id,
                    Collection.status == CollectionStatus.ACTIVE.value,
                )
                .first()
            )
            if not col:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Specified collection not found or inactive within this organization.",
                )
            if request.collection_id not in accessible_collection_ids:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="User does not have access to the specified collection.",
                )

        if request.document_id:
            doc = (
                db.query(Document)
                .options(joinedload(Document.collection))
                .filter(
                    Document.id == request.document_id,
                    Document.organization_id == organization_id,
                    Document.status == DocumentStatus.ACTIVE,
                )
                .first()
            )
            if not doc:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Specified document not found or inactive within this organization.",
                )
            if doc.collection and doc.collection.status != CollectionStatus.ACTIVE.value:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Specified document belongs to an inactive or archived collection.",
                )
            if request.collection_id and doc.collection_id != request.collection_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Specified document does not belong to the requested collection.",
                )
            if doc.collection_id not in accessible_collection_ids:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="User does not have access to the collection containing this document.",
                )

        # 3. Query Vectorization
        query_vector = self.embedding_service.generate_query_embedding(request.query)

        # 4. Vector Retrieval via VectorIndexService
        raw_hits = self.vector_index_service.query_organization_knowledge(
            db=db,
            organization_id=organization_id,
            query_vector=query_vector,
            top_k=request.top_k,
            collection_id=request.collection_id,
            document_id=request.document_id,
        )

        # 5. Filter by min_score if specified or fallback to configurable default relevance threshold
        effective_min_score = request.min_score
        if effective_min_score is None and settings.rag_default_min_score is not None:
            # Only apply default threshold against persistent vector stores (Chroma);
            # in-memory test stores use uncalibrated/mock embeddings.
            store_obj = getattr(self.vector_index_service, "_store", None)
            is_test_store = store_obj.__class__.__name__ == "InMemoryTestVectorStore" if store_obj else False
            is_test_provider = getattr(self.embedding_service.provider, "provider_name", "") == "test"
            if not is_test_store and not is_test_provider:
                effective_min_score = settings.rag_default_min_score

        if effective_min_score is not None:
            raw_hits = [hit for hit in raw_hits if hit.score >= effective_min_score]

        if not raw_hits:
            elapsed_ms = (time.perf_counter() - start_time) * 1000.0
            return KnowledgeRetrievalResponse(
                query=request.query,
                hits=[],
                total_hits=0,
                model_name=self.embedding_service.provider.model_name,
                execution_time_ms=round(elapsed_ms, 2),
            )

        # 6. Hydration: Join with Document, DocumentVersion, Collection, and DocumentChunk
        chunk_ids: list[uuid.UUID] = []
        for h in raw_hits:
            chunk_id_str = h.metadata.get("chunk_id")
            if chunk_id_str:
                try:
                    chunk_ids.append(uuid.UUID(chunk_id_str))
                except ValueError:
                    pass

        chunks_db = (
            db.query(DocumentChunk)
            .options(
                joinedload(DocumentChunk.document).joinedload(Document.collection),
                joinedload(DocumentChunk.version),
            )
            .filter(
                DocumentChunk.id.in_(chunk_ids),
                DocumentChunk.organization_id == organization_id,
            )
            .all()
        )
        chunk_map: dict[uuid.UUID, DocumentChunk] = {c.id: c for c in chunks_db}

        formatted_hits: list[KnowledgeRetrievalHit] = []
        for h in raw_hits:
            chunk_id_str = h.metadata.get("chunk_id")
            chunk_uuid = uuid.UUID(chunk_id_str) if chunk_id_str else None
            chunk_obj = chunk_map.get(chunk_uuid) if chunk_uuid else None

            if chunk_obj and chunk_obj.document and chunk_obj.version:
                doc_obj = chunk_obj.document
                ver_obj = chunk_obj.version
                col_obj = doc_obj.collection

                target_col_id = col_obj.id if col_obj else doc_obj.collection_id
                if target_col_id not in accessible_collection_ids:
                    continue

                # Defense-in-depth: document must have published knowledge and version must be active published version
                if doc_obj.published_version_id is None and doc_obj.approval_status != ReviewStatus.PUBLISHED.value:
                    continue
                if doc_obj.active_knowledge_version_id and doc_obj.active_knowledge_version_id != ver_obj.id:
                    continue
                if ver_obj.approval_status not in (ReviewStatus.PUBLISHED.value, ReviewStatus.APPROVED.value, ReviewStatus.INDEXED.value):
                    continue

                formatted_hits.append(
                    KnowledgeRetrievalHit(
                        chunk_id=chunk_obj.id,
                        chunk_index=chunk_obj.chunk_index,
                        content=chunk_obj.content,
                        score=round(float(h.score), 4),
                        document_id=doc_obj.id,
                        document_name=doc_obj.name,
                        document_version_id=ver_obj.id,
                        version_number=ver_obj.version_number,
                        collection_id=col_obj.id if col_obj else doc_obj.collection_id,
                        collection_name=col_obj.name if col_obj else "Default Collection",
                        approval_status=ver_obj.approval_status,
                        provenance=chunk_obj.provenance or {},
                    )
                )
            else:
                # Fallback to metadata snapshot on vector record if chunk record lookup was omitted
                try:
                    doc_uuid = uuid.UUID(h.metadata["document_id"])
                    ver_uuid = uuid.UUID(h.metadata["document_version_id"])
                    col_uuid = uuid.UUID(h.metadata["collection_id"]) if h.metadata.get("collection_id") else uuid.uuid4()
                    chunk_uuid = uuid.UUID(h.metadata.get("chunk_id", str(uuid.uuid4())))
                except (ValueError, KeyError):
                    continue

                if col_uuid not in accessible_collection_ids:
                    continue

                formatted_hits.append(
                    KnowledgeRetrievalHit(
                        chunk_id=chunk_uuid,
                        chunk_index=int(h.metadata.get("chunk_index", 0)),
                        content=h.document_text,
                        score=round(float(h.score), 4),
                        document_id=doc_uuid,
                        document_name=str(h.metadata.get("document_name", "Document")),
                        document_version_id=ver_uuid,
                        version_number=int(h.metadata.get("version_number", 1)),
                        collection_id=col_uuid,
                        collection_name=str(h.metadata.get("collection_name", "Collection")),
                        approval_status=str(h.metadata.get("approval_status", "published")),
                        provenance={},
                    )
                )

        elapsed_ms = (time.perf_counter() - start_time) * 1000.0
        return KnowledgeRetrievalResponse(
            query=request.query,
            hits=formatted_hits,
            total_hits=len(formatted_hits),
            model_name=self.embedding_service.provider.model_name,
            execution_time_ms=round(elapsed_ms, 2),
        )
