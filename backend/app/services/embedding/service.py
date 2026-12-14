"""Embedding orchestration service for CleverCrest AI (Module 12: Embedding Layer).

Coordinates batch chunk vectorization, tenant-isolated persistence, model metadata
tracking, and content checksum staleness verification.
"""

from datetime import datetime, timezone
import logging
from typing import Sequence
import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.chunk_embedding import ChunkEmbedding
from app.models.document_chunk import DocumentChunk
from app.services.embedding.base import BaseEmbeddingProvider
from app.services.embedding.exceptions import EmbeddingError
from app.services.embedding.factory import get_embedding_provider

logger = logging.getLogger(__name__)


class EmbeddingService:
    """Service for generating and persisting chunk embeddings with tenant isolation."""

    def __init__(self, provider: BaseEmbeddingProvider | None = None) -> None:
        self.provider = provider or get_embedding_provider()

    def generate_chunk_embeddings(
        self,
        db: Session,
        organization_id: uuid.UUID,
        document_version_id: uuid.UUID,
        chunks: Sequence[DocumentChunk] | None = None,
    ) -> list[ChunkEmbedding]:
        """Generate and persist embeddings for all chunks of a document version.

        Guarantees:
        - Strict organization tenant isolation.
        - Idempotent execution (replaces existing embeddings for the same version and model).
        - Content checksum recording for staleness tracking.
        - Atomic session persistence.
        """
        if chunks is None:
            chunks = (
                db.query(DocumentChunk)
                .filter(
                    DocumentChunk.document_version_id == document_version_id,
                    DocumentChunk.organization_id == organization_id,
                )
                .order_by(DocumentChunk.chunk_index.asc())
                .all()
            )

        if not chunks:
            raise EmbeddingError(
                f"No chunks found for document version '{document_version_id}' to embed."
            )

        # Enforce multi-tenant isolation across all provided chunks
        for chunk in chunks:
            if chunk.organization_id != organization_id:
                raise EmbeddingError(
                    f"Chunk '{chunk.id}' belongs to organization '{chunk.organization_id}', "
                    f"not target organization '{organization_id}'."
                )

        # Atomic replacement: remove previous embeddings for this version and current model
        db.execute(
            delete(ChunkEmbedding).where(
                ChunkEmbedding.document_version_id == document_version_id,
                ChunkEmbedding.organization_id == organization_id,
                ChunkEmbedding.model_name == self.provider.model_name,
            )
        )

        texts = [chunk.content for chunk in chunks]
        batch_result = self.provider.embed_batch(texts)

        if len(batch_result.embeddings) != len(chunks):
            raise EmbeddingError(
                f"Batch embedding size mismatch: received {len(batch_result.embeddings)} "
                f"embeddings for {len(chunks)} chunks."
            )

        now = datetime.now(timezone.utc)
        created_embeddings: list[ChunkEmbedding] = []

        for chunk, emb_res in zip(chunks, batch_result.embeddings):
            chunk_embedding = ChunkEmbedding(
                id=uuid.uuid4(),
                organization_id=organization_id,
                document_id=chunk.document_id,
                document_version_id=chunk.document_version_id,
                chunk_id=chunk.id,
                provider=self.provider.provider_name,
                model_name=self.provider.model_name,
                dimensions=self.provider.dimensions,
                embedding_vector=emb_res.vector,
                content_checksum=chunk.checksum,
                created_at=now,
                updated_at=now,
            )
            db.add(chunk_embedding)
            created_embeddings.append(chunk_embedding)

        db.flush()
        logger.info(
            "Generated %d chunk embeddings for version '%s' using '%s' (%s)",
            len(created_embeddings),
            document_version_id,
            self.provider.model_name,
            self.provider.provider_name,
        )
        return created_embeddings

    def get_embeddings_for_version(
        self,
        db: Session,
        organization_id: uuid.UUID,
        document_version_id: uuid.UUID,
        model_name: str | None = None,
    ) -> list[ChunkEmbedding]:
        """Retrieve embeddings for a document version filtered by organization and model."""
        stmt = (
            select(ChunkEmbedding)
            .join(DocumentChunk, ChunkEmbedding.chunk_id == DocumentChunk.id)
            .filter(
                ChunkEmbedding.organization_id == organization_id,
                ChunkEmbedding.document_version_id == document_version_id,
            )
            .order_by(DocumentChunk.chunk_index.asc())
        )
        if model_name:
            stmt = stmt.filter(ChunkEmbedding.model_name == model_name)

        return list(db.scalars(stmt).all())

    def detect_stale_embeddings(
        self,
        db: Session,
        organization_id: uuid.UUID,
        document_version_id: uuid.UUID,
    ) -> list[uuid.UUID]:
        """Detect chunk IDs that lack current embeddings or have checksum discrepancies."""
        chunks = (
            db.query(DocumentChunk)
            .filter(
                DocumentChunk.organization_id == organization_id,
                DocumentChunk.document_version_id == document_version_id,
            )
            .all()
        )
        if not chunks:
            return []

        embeddings = (
            db.query(ChunkEmbedding)
            .filter(
                ChunkEmbedding.organization_id == organization_id,
                ChunkEmbedding.document_version_id == document_version_id,
                ChunkEmbedding.model_name == self.provider.model_name,
            )
            .all()
        )
        emb_by_chunk_id = {emb.chunk_id: emb for emb in embeddings}

        stale_chunk_ids: list[uuid.UUID] = []
        for chunk in chunks:
            emb = emb_by_chunk_id.get(chunk.id)
            if emb is None or emb.content_checksum != chunk.checksum:
                stale_chunk_ids.append(chunk.id)

        return stale_chunk_ids

    def generate_query_embedding(self, query_text: str) -> list[float]:
        """Generate a dense embedding vector for a natural language search query."""
        if not query_text or not query_text.strip():
            raise EmbeddingError("Search query text cannot be empty.")
        res = self.provider.embed_text(query_text.strip())
        return res.vector
