"""Vector Index Service implementation for CleverCrest AI (Module 13).

Orchestrates vector indexing, provenance preservation, lifecycle and governance safety,
idempotent re-indexing, metadata-filtered querying, and strict multi-tenant boundaries.
"""

from datetime import datetime, timezone
import logging
from typing import Any
import uuid

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.chunk_embedding import ChunkEmbedding
from app.models.collection import Collection, CollectionStatus
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.document_chunk import DocumentChunk
from app.models.document_review import ReviewStatus
from app.services.vector_store.base import (
    BaseVectorStore,
    VectorRecord,
    VectorSearchResult,
)
from app.services.vector_store.exceptions import (
    TenantIsolationError,
    VectorIndexingError,
    VectorValidationError,
)
from app.services.vector_store.factory import get_vector_store

logger = logging.getLogger(__name__)

ELIGIBLE_GOVERNANCE_STATUSES = {
    ReviewStatus.APPROVED.value,
    ReviewStatus.PUBLISHED.value,
    ReviewStatus.INDEXED.value,
}


class VectorIndexService:
    """Service managing vector store indexing, deletion, and tenant-scoped search."""

    def __init__(self, vector_store: BaseVectorStore | None = None) -> None:
        self._store = vector_store or get_vector_store()

    def index_version(
        self,
        db: Session,
        organization_id: uuid.UUID,
        document_version_id: uuid.UUID,
    ) -> int:
        """Index all embeddings for a document version into the vector store.

        Enforces:
        - Strict tenant boundary: document must belong to organization_id.
        - Governance eligibility: version must be approved or published.
        - Provenance preservation: full chunk and document metadata snapshot attached.
        - Idempotency: any pre-existing vectors for this version are removed before upsert.
        """
        # 1. Fetch document and version with tenancy check
        ver = (
            db.query(DocumentVersion)
            .join(Document, DocumentVersion.document_id == Document.id)
            .filter(
                DocumentVersion.id == document_version_id,
                Document.organization_id == organization_id,
            )
            .first()
        )
        if not ver:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document version not found or tenant mismatch.",
            )

        doc = (
            db.query(Document)
            .filter(
                Document.id == ver.document_id,
                Document.organization_id == organization_id,
            )
            .first()
        )
        if not doc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Associated document not found for this version.",
            )

        # 2. Enforce governance eligibility
        if ver.approval_status not in ELIGIBLE_GOVERNANCE_STATUSES:
            raise VectorIndexingError(
                f"Cannot index document version with governance status '{ver.approval_status}'. "
                f"Must be 'approved' or 'published'."
            )

        # 3. Retrieve chunks and embeddings
        chunks = (
            db.query(DocumentChunk)
            .filter(
                DocumentChunk.document_version_id == ver.id,
                DocumentChunk.organization_id == organization_id,
            )
            .order_by(DocumentChunk.chunk_index.asc())
            .all()
        )
        if not chunks:
            raise VectorIndexingError(
                f"No document chunks found for version {ver.id}. Extraction/chunking must complete before indexing."
            )

        chunk_ids = [c.id for c in chunks]
        embeddings = (
            db.query(ChunkEmbedding)
            .filter(ChunkEmbedding.chunk_id.in_(chunk_ids))
            .all()
        )
        embedding_map: dict[uuid.UUID, ChunkEmbedding] = {e.chunk_id: e for e in embeddings}

        missing_embeddings = [c.id for c in chunks if c.id not in embedding_map]
        if missing_embeddings:
            raise VectorIndexingError(
                f"Version {ver.id} has {len(missing_embeddings)} chunks without generated embeddings. "
                f"Embedding stage must complete before indexing."
            )

        # 4. Idempotency: remove existing vectors for this version
        try:
            self.delete_version_index(organization_id=organization_id, document_version_id=ver.id)
        except Exception as del_err:
            logger.warning(
                "Non-fatal error during pre-index cleanup for version %s: %s",
                ver.id,
                del_err,
            )

        # 5. Build vector records with provenance metadata
        records: list[VectorRecord] = []
        for chunk in chunks:
            chunk_emb = embedding_map[chunk.id]
            record_id = f"chunk_{chunk.id}"
            meta: dict[str, Any] = {
                "organization_id": str(organization_id),
                "collection_id": str(doc.collection_id) if doc.collection_id else "",
                "document_id": str(doc.id),
                "document_version_id": str(ver.id),
                "chunk_id": str(chunk.id),
                "chunk_index": int(chunk.chunk_index),
                "approval_status": str(ver.approval_status),
                "model_name": str(chunk_emb.model_name),
                "version_number": int(ver.version_number),
            }
            rec = VectorRecord(
                id=record_id,
                vector=chunk_emb.embedding_vector,
                document_text=chunk.content,
                metadata=meta,
            )
            rec.validate(require_provenance=True)
            records.append(rec)

        # 6. Upsert into vector store
        indexed_count = self._store.upsert(records)
        logger.info(
            "Successfully indexed %d chunks for version %s (document %s, org %s)",
            indexed_count,
            ver.id,
            doc.id,
            organization_id,
        )
        return indexed_count

    def delete_version_index(
        self,
        organization_id: uuid.UUID,
        document_version_id: uuid.UUID,
    ) -> int:
        """Purge all indexed vectors for a specific document version within an organization."""
        if not organization_id:
            raise TenantIsolationError("organization_id is mandatory for vector deletion.")
        where = {
            "organization_id": str(organization_id),
            "document_version_id": str(document_version_id),
        }
        return self._store.delete_by_filter(where)

    def delete_document_index(
        self,
        organization_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> int:
        """Purge all indexed vectors for a specific document within an organization."""
        if not organization_id:
            raise TenantIsolationError("organization_id is mandatory for vector deletion.")
        where = {
            "organization_id": str(organization_id),
            "document_id": str(document_id),
        }
        return self._store.delete_by_filter(where)

    def delete_organization_index(
        self,
        organization_id: uuid.UUID,
    ) -> int:
        """Purge all indexed vectors belonging to an organization."""
        if not organization_id:
            raise TenantIsolationError("organization_id is mandatory for vector deletion.")
        where = {
            "organization_id": str(organization_id),
        }
        return self._store.delete_by_filter(where)

    def query_organization_knowledge(
        self,
        db: Session,
        organization_id: uuid.UUID,
        query_vector: list[float],
        top_k: int = 5,
        collection_id: uuid.UUID | None = None,
        document_id: uuid.UUID | None = None,
        allowed_collection_ids: list[uuid.UUID] | None = None,
    ) -> list[VectorSearchResult]:
        """Perform tenant-isolated semantic search across indexed active knowledge.

        Strictly enforces:
        1. Mandatory organization_id boundary (raises TenantIsolationError if missing).
        2. Database session required to resolve active knowledge versions.
        3. Only documents that are ACTIVE (not archived) and in PUBLISHED approval_status.
        4. Only the active_knowledge_version_id of each published document.
        5. Versions must be in an approved governance state ('approved', 'published', 'indexed').
        6. Collection/document filters and user permission boundaries.

        Draft, unapproved, unpublished replacement versions, or rejected documents
        can NEVER be returned as active organizational knowledge.
        """
        if not organization_id:
            raise TenantIsolationError("organization_id is mandatory for vector search.")
        if db is None:
            raise VectorValidationError("Database session is required to verify active knowledge version boundaries.")
        if not query_vector:
            raise VectorValidationError("Query vector must be a non-empty sequence of floats.")

        # Query database authoritatively for active, published knowledge versions
        stmt = (
            select(Document.active_knowledge_version_id)
            .join(DocumentVersion, Document.active_knowledge_version_id == DocumentVersion.id)
            .join(Collection, Document.collection_id == Collection.id)
            .where(
                Document.organization_id == organization_id,
                Document.status == DocumentStatus.ACTIVE,
                Collection.status == CollectionStatus.ACTIVE.value,
                Document.active_knowledge_version_id.isnot(None),
                or_(
                    Document.approval_status == ReviewStatus.PUBLISHED.value,
                    Document.published_version_id.isnot(None),
                ),
                DocumentVersion.approval_status.in_([
                    ReviewStatus.PUBLISHED.value,
                    ReviewStatus.APPROVED.value,
                    ReviewStatus.INDEXED.value,
                ]),
            )
        )
        if collection_id:
            stmt = stmt.where(Document.collection_id == collection_id)
        if document_id:
            stmt = stmt.where(Document.id == document_id)
        if allowed_collection_ids is not None:
            stmt = stmt.where(Document.collection_id.in_(allowed_collection_ids))

        active_version_rows = db.scalars(stmt).all()
        active_version_ids = [str(v) for v in active_version_rows if v is not None]

        # If no active published versions exist, return immediately without querying vector store
        if not active_version_ids:
            return []

        where: dict[str, Any] = {
            "organization_id": str(organization_id),
            "approval_status": {"$in": list(ELIGIBLE_GOVERNANCE_STATUSES)},
        }
        if len(active_version_ids) == 1:
            where["document_version_id"] = active_version_ids[0]
        else:
            where["document_version_id"] = {"$in": active_version_ids}

        if collection_id:
            where["collection_id"] = str(collection_id)
        if document_id:
            where["document_id"] = str(document_id)

        return self._store.query(
            vector=query_vector,
            top_k=top_k,
            where=where,
        )

    def get_indexed_count_for_version(
        self,
        organization_id: uuid.UUID,
        document_version_id: uuid.UUID,
    ) -> int:
        """Return the number of vectors indexed for a specific version."""
        where = {
            "organization_id": str(organization_id),
            "document_version_id": str(document_version_id),
        }
        return self._store.count(where=where)
