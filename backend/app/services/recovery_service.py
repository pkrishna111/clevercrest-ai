"""Legacy published document recovery service for CleverCrest AI.

Recovers published documents that were processed before Module 12/13 existed,
advancing them to true 'Knowledge Ready' state with dense chunk embeddings
and vector store records, while strictly preserving:
- Multi-tenant boundaries.
- Active knowledge version governance.
- Idempotency (safe to rerun indefinitely without duplicate records).
- Non-modification of already-ready documents.
- Complete sanitization (zero secrets or credentials leaked).
"""

from datetime import datetime, timezone
import logging
from typing import Any
import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.chunk_embedding import ChunkEmbedding
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.document_chunk import DocumentChunk
from app.models.document_review import ReviewStatus
from app.models.processing_job import (
    ProcessingJob,
    ProcessingJobStatus,
    ProcessingStage,
)
from app.services.embedding import EmbeddingService
from app.services.vector_store import (
    VectorIndexService,
    get_vector_store,
)

logger = logging.getLogger(__name__)


def cleanup_premature_active_knowledge_versions(
    db: Session,
    organization_id: uuid.UUID | None = None,
) -> int:
    """Clear active_knowledge_version_id from any documents that are NOT in published status.

    Ensures that only published documents can hold an active knowledge version.
    """
    query = db.query(Document).filter(
        Document.approval_status != ReviewStatus.PUBLISHED.value,
        Document.active_knowledge_version_id.isnot(None),
    )
    if organization_id is not None:
        query = query.filter(Document.organization_id == organization_id)

    premature_docs = query.all()
    count = 0
    now = datetime.now(timezone.utc)
    for doc in premature_docs:
        logger.warning(
            "Clearing premature active_knowledge_version_id from non-published document '%s' (id: %s, status: %s)",
            doc.name,
            doc.id,
            doc.approval_status,
        )
        doc.active_knowledge_version_id = None
        doc.updated_at = now
        count += 1

    if count > 0:
        db.commit()
    return count


def recover_legacy_published_documents(
    db: Session,
    organization_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Identify and safely recover published documents lacking embeddings or vector store records.

    Guarantees:
    1. Tenant Isolation: Each document is processed strictly within its own organization.
    2. Idempotency: Documents that already have valid embeddings, vector index, and stage='ready'
       are skipped without modification.
    3. Stage Continuity: If valid chunks exist, only executes embedding and indexing stages.
       Never duplicates versions, chunks, or embeddings.
    4. Publication Guard: Cleans up premature active versions on unapproved/unpublished documents.
    """
    # 1. Clean up any premature active knowledge versions on unapproved/unpublished docs
    cleared_count = cleanup_premature_active_knowledge_versions(db, organization_id)

    # 2. Query active published documents
    query = db.query(Document).filter(
        Document.status == DocumentStatus.ACTIVE,
        Document.approval_status == ReviewStatus.PUBLISHED.value,
    )
    if organization_id is not None:
        query = query.filter(Document.organization_id == organization_id)

    published_docs = query.all()

    vector_store = get_vector_store()
    embedding_service = EmbeddingService()
    vector_index_service = VectorIndexService(vector_store=vector_store)

    recovered_docs: list[dict[str, Any]] = []
    skipped_docs: list[dict[str, Any]] = []

    for doc in published_docs:
        # Determine target version to verify/recover
        target_version_id = doc.active_knowledge_version_id or doc.published_version_id or doc.current_version_id
        if not target_version_id:
            logger.warning("Published document '%s' (%s) has no version pointer, skipping.", doc.name, doc.id)
            continue

        ver = db.get(DocumentVersion, target_version_id)
        if not ver or ver.document_id != doc.id:
            logger.warning("Version '%s' not found for document '%s', skipping.", target_version_id, doc.id)
            continue

        # Check existing chunks
        chunks = (
            db.query(DocumentChunk)
            .filter(
                DocumentChunk.document_version_id == ver.id,
                DocumentChunk.organization_id == doc.organization_id,
            )
            .order_by(DocumentChunk.chunk_index.asc())
            .all()
        )

        # Check existing embeddings
        embeddings_count = (
            db.query(func.count(ChunkEmbedding.id))
            .filter(
                ChunkEmbedding.document_version_id == ver.id,
                ChunkEmbedding.organization_id == doc.organization_id,
            )
            .scalar()
            or 0
        )

        # Check vector store count
        try:
            vector_count = vector_store.count(
                where={
                    "organization_id": str(doc.organization_id),
                    "document_version_id": str(ver.id),
                }
            )
        except Exception:
            vector_count = 0

        # Check processing job state
        job = (
            db.query(ProcessingJob)
            .filter(ProcessingJob.document_version_id == ver.id)
            .first()
        )

        # Evaluate if already Knowledge Ready
        is_already_ready = (
            job is not None
            and job.status == ProcessingJobStatus.COMPLETED.value
            and job.current_stage == ProcessingStage.READY.value
            and len(chunks) > 0
            and embeddings_count == len(chunks)
            and vector_count == len(chunks)
        )

        if is_already_ready:
            skipped_docs.append({
                "document_id": str(doc.id),
                "document_name": doc.name,
                "version_id": str(ver.id),
                "version_number": ver.version_number,
                "chunks": len(chunks),
                "embeddings": embeddings_count,
                "vector_count": vector_count,
                "reason": "already_knowledge_ready",
            })
            continue

        # Document requires recovery
        logger.info(
            "Recovering published document '%s' (version %s): chunks=%d, embeddings=%d, vectors=%d",
            doc.name,
            ver.id,
            len(chunks),
            embeddings_count,
            vector_count,
        )

        now = datetime.now(timezone.utc)

        if len(chunks) > 0:
            # Chunks exist: generate dense embeddings and index into vector store
            created_embeddings = embedding_service.generate_chunk_embeddings(
                db=db,
                organization_id=doc.organization_id,
                document_version_id=ver.id,
                chunks=chunks,
            )

            indexed_count = vector_index_service.index_version(
                db=db,
                organization_id=doc.organization_id,
                document_version_id=ver.id,
            )

            # Update or create processing job
            if not job:
                job = ProcessingJob(
                    id=uuid.uuid4(),
                    organization_id=doc.organization_id,
                    document_id=doc.id,
                    document_version_id=ver.id,
                    status=ProcessingJobStatus.COMPLETED.value,
                    current_stage=ProcessingStage.READY.value,
                    retry_count=0,
                    attempt_history=[],
                    created_at=now,
                    updated_at=now,
                    completed_at=now,
                )
                db.add(job)
            else:
                job.status = ProcessingJobStatus.COMPLETED.value
                job.current_stage = ProcessingStage.READY.value
                job.completed_at = now
                job.updated_at = now
                job.error_code = None
                job.error_message = None

            # Promote active knowledge version
            doc.active_knowledge_version_id = ver.id
            doc.updated_at = now
            db.commit()

            recovered_docs.append({
                "document_id": str(doc.id),
                "document_name": doc.name,
                "version_id": str(ver.id),
                "version_number": ver.version_number,
                "chunks": len(chunks),
                "embeddings": len(created_embeddings),
                "vectors": indexed_count,
                "recovery_mode": "embeddings_and_indexing",
            })
        else:
            # Chunks missing: execute end-to-end processing pipeline
            from app.services import processing_service

            if not job:
                job = ProcessingJob(
                    id=uuid.uuid4(),
                    organization_id=doc.organization_id,
                    document_id=doc.id,
                    document_version_id=ver.id,
                    status=ProcessingJobStatus.PENDING.value,
                    current_stage=ProcessingStage.UPLOAD.value,
                    retry_count=0,
                    attempt_history=[],
                    created_at=now,
                    updated_at=now,
                )
                db.add(job)
                db.commit()
                db.refresh(job)

            processing_service.execute_processing_pipeline(
                db=db,
                organization_id=doc.organization_id,
                job_id=job.id,
            )
            db.commit()

            final_chunk_count = (
                db.query(func.count(DocumentChunk.id))
                .filter(DocumentChunk.document_version_id == ver.id)
                .scalar()
                or 0
            )
            final_emb_count = (
                db.query(func.count(ChunkEmbedding.id))
                .filter(ChunkEmbedding.document_version_id == ver.id)
                .scalar()
                or 0
            )

            recovered_docs.append({
                "document_id": str(doc.id),
                "document_name": doc.name,
                "version_id": str(ver.id),
                "version_number": ver.version_number,
                "chunks": final_chunk_count,
                "embeddings": final_emb_count,
                "vectors": final_emb_count,
                "recovery_mode": "full_pipeline",
            })

    return {
        "recovered_count": len(recovered_docs),
        "skipped_count": len(skipped_docs),
        "cleared_premature_active_versions": cleared_count,
        "recovered_documents": recovered_docs,
        "skipped_documents": skipped_docs,
    }


if __name__ == "__main__":
    import json
    import os
    import sys

    # Ensure backend path is on sys.path
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

    from app.core.config import settings
    from sqlalchemy import create_engine
    from sqlalchemy.engine import URL
    from sqlalchemy.orm import sessionmaker

    db_url = URL.create(
        drivername="postgresql+psycopg",
        username=settings.db_user,
        password=settings.db_password,
        host=settings.db_host,
        port=settings.db_port,
        database="clevercrest_dev",
    )
    engine = create_engine(db_url)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as db_session:
        print("Starting legacy published document recovery on clevercrest_dev...")
        report = recover_legacy_published_documents(db_session)
        print("Recovery Report:")
        print(json.dumps(report, indent=2))
