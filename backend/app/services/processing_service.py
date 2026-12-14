"""Processing job service implementation for CleverCrest AI (Modules 10 & 11).

Manages the lifecycle, queuing, metrics, stage progression, deterministic extraction,
structure-aware chunking, chunk persistence, and retries of document processing jobs.
Enforces strict multi-tenant boundaries and exact version integrity.
"""

import concurrent.futures
from datetime import datetime, timezone
import logging
import re
from typing import Any
import uuid

from fastapi import HTTPException, status
from sqlalchemy import delete, desc, func, select
from sqlalchemy.orm import Session

from app.core.storage import StorageError, get_storage_backend
from app.models.document import Document, DocumentVersion
from app.models.document_chunk import DocumentChunk
from app.models.document_review import ReviewStatus
from app.models.processing_job import (
    ProcessingJob,
    ProcessingJobStatus,
    ProcessingStage,
)
from app.schemas.document_chunk import (
    DocumentChunkListResponse,
    DocumentChunkResponse,
)
from app.schemas.processing_job import (
    ProcessingJobDetailResponse,
    ProcessingJobListResponse,
    ProcessingJobResponse,
    ProcessingStageResponse,
)
from app.services.chunking import StructureAwareChunker
from app.services.embedding import (
    EmbeddingError,
    EmbeddingProviderError,
    EmbeddingService,
)
from app.services.vector_store import (
    VectorIndexService,
    VectorStoreError,
)
from app.services.extraction import (
    CorruptedFileError,
    EmptyDocumentError,
    ExtractorFactory,
    OcrExecutionError,
    OcrUnavailableError,
    PasswordProtectedFileError,
    UnsupportedFileTypeError,
)

logger = logging.getLogger(__name__)

STAGE_DEFINITIONS: tuple[tuple[str, str], ...] = (
    (ProcessingStage.UPLOAD.value, "Upload"),
    (ProcessingStage.EXTRACT.value, "Extract"),
    (ProcessingStage.CHUNK.value, "Chunk"),
    (ProcessingStage.EMBED.value, "Embed"),
    (ProcessingStage.INDEX.value, "Index"),
    (ProcessingStage.READY.value, "Knowledge Ready"),
)

STAGE_ORDER: list[str] = [stage_id for stage_id, _ in STAGE_DEFINITIONS]


def _sanitize_error_message(message: str, error_code: str) -> str:
    """Sanitize error messages to eliminate local filesystem paths, internal stack traces, and sensitive details."""
    if error_code == "ERR_STORAGE_READ_FAILED":
        return "Storage read failed: file content could not be retrieved from storage."

    # Take first line only to avoid multi-line stack trace leaks
    lines = [ln.strip() for ln in message.strip().splitlines() if ln.strip()]
    first_line = lines[0] if lines else "Operation failed"

    # Redact Windows drives and paths (e.g., C:\foo\bar or H:\KP Folder\...)
    sanitized = re.sub(r"[a-zA-Z]:\\[^:\n\r\t\"']+", "[redacted_path]", first_line)
    # Redact Unix absolute paths (e.g., /home/... or /storage_data/...)
    sanitized = re.sub(r"(?:/[a-zA-Z0-9_\.\-]+){2,}", "[redacted_path]", sanitized)
    # Redact database connection URIs
    sanitized = re.sub(r"(sqlite|postgres|postgresql|http|https)://[^\s]+", "[redacted_uri]", sanitized)
    # Redact sensitive token, bearer, or password patterns
    sanitized = re.sub(r"(?i)bearer\s+\S+", "Bearer [redacted]", sanitized)
    sanitized = re.sub(r"(?i)(key|token|secret|password)\s*[:=]\s*\S+", r"\1=[redacted]", sanitized)

    return sanitized


def _build_stages(job_status: str, current_stage: str) -> list[ProcessingStageResponse]:
    """Calculate the presentation state for each of the six processing stages."""
    stages: list[ProcessingStageResponse] = []
    current_index = STAGE_ORDER.index(current_stage) if current_stage in STAGE_ORDER else 0

    for idx, (stage_id, label) in enumerate(STAGE_DEFINITIONS):
        if job_status == ProcessingJobStatus.COMPLETED.value:
            if idx <= current_index:
                state = "completed"
            else:
                state = "upcoming"
        elif job_status == ProcessingJobStatus.FAILED.value:
            if idx < current_index:
                state = "completed"
            elif idx == current_index:
                state = "failed"
            else:
                state = "upcoming"
        elif job_status in (
            ProcessingJobStatus.PROCESSING.value,
            ProcessingJobStatus.OCR.value,
            ProcessingJobStatus.CHUNKING.value,
            ProcessingJobStatus.EMBEDDING.value,
        ):
            if idx < current_index:
                state = "completed"
            elif idx == current_index:
                state = "current"
            else:
                state = "upcoming"
        else:
            # Pending or Retry: upload is finished, next is extract
            if idx == 0:
                state = "completed"
            elif idx == 1:
                state = "upcoming"
            else:
                state = "upcoming"

        stages.append(ProcessingStageResponse(id=stage_id, label=label, state=state))

    return stages


def _to_job_response(
    job: ProcessingJob,
    current_user_id: uuid.UUID | None = None,
    can_manage: bool = False,
    can_upload: bool = False,
    can_retry_perm: bool = False,
) -> ProcessingJobResponse:
    """Map a ProcessingJob ORM instance to a ProcessingJobResponse schema."""
    doc = job.document
    ver = job.version
    col = doc.collection if doc else None

    doc_name = doc.name if doc else "Document"
    file_type = (ver.file_type.upper() if ver else (doc.file_type.upper() if doc else "FILE"))
    version_str = f"v{ver.version_number}" if ver else "v1"
    col_id = doc.collection_id if doc else None
    col_name = col.name if col else "Shelf"

    stages = _build_stages(job.status, job.current_stage)
    active_stage: ProcessingStageResponse | None = None

    if job.status == ProcessingJobStatus.FAILED.value:
        active_stage = next((s for s in stages if s.state == "failed"), None)
    elif job.status in (
        ProcessingJobStatus.PROCESSING.value,
        ProcessingJobStatus.OCR.value,
        ProcessingJobStatus.CHUNKING.value,
        ProcessingJobStatus.EMBEDDING.value,
    ):
        active_stage = next((s for s in stages if s.state == "current"), None)

    is_owner = bool(doc and current_user_id and doc.created_by_user_id == current_user_id)
    can_execute = (job.status in (ProcessingJobStatus.PENDING.value, ProcessingJobStatus.RETRY.value)) and (
        can_manage or (can_upload and is_owner)
    )
    can_retry = (
        job.status == ProcessingJobStatus.FAILED.value
        and job.retry_count < 5
        and can_retry_perm
    )

    return ProcessingJobResponse(
        id=job.id,
        organization_id=job.organization_id,
        document_id=job.document_id,
        document_name=doc_name,
        file_type=file_type,
        version=version_str,
        version_id=job.document_version_id,
        collection_id=col_id,
        collection_name=col_name,
        status=job.status,
        current_stage=job.current_stage,
        active_stage=active_stage,
        stages=stages,
        retry_count=job.retry_count,
        error_message=job.error_message,
        is_owner=is_owner,
        can_execute=can_execute,
        can_retry=can_retry,
        started_at=job.started_at,
        completed_at=job.completed_at,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


# ---------------------------------------------------------------------------
# Public Processing Service Operations
# ---------------------------------------------------------------------------

def create_job_for_approved_version(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    version_id: uuid.UUID,
) -> ProcessingJob:
    """Create or return a processing job for an approved document version."""
    doc = (
        db.query(Document)
        .filter(Document.id == document_id, Document.organization_id == organization_id)
        .first()
    )
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )

    ver = (
        db.query(DocumentVersion)
        .filter(DocumentVersion.id == version_id, DocumentVersion.document_id == document_id)
        .first()
    )
    if not ver:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document version not found.",
        )

    # Verification: must be approved or published to enter processing
    if ver.approval_status not in (ReviewStatus.APPROVED.value, ReviewStatus.PUBLISHED.value):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot create processing job for document version with status '{ver.approval_status}'. Must be approved.",
        )

    # Check for existing job for this exact version
    existing_job = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.document_version_id == version_id)
        .first()
    )
    if existing_job:
        if existing_job.organization_id != organization_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Processing job tenant mismatch.",
            )
        return existing_job

    now = datetime.now(timezone.utc)
    job = ProcessingJob(
        id=uuid.uuid4(),
        organization_id=organization_id,
        document_id=document_id,
        document_version_id=version_id,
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
    return job


def list_processing_jobs(
    db: Session,
    organization_id: uuid.UUID,
    status_filter: str | None = None,
    document_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
    current_user_id: uuid.UUID | None = None,
    can_manage: bool = False,
    can_upload: bool = False,
    can_retry_perm: bool = False,
) -> ProcessingJobListResponse:
    """List processing jobs scoped to an organization with queue metrics."""
    base_query = db.query(ProcessingJob).filter(ProcessingJob.organization_id == organization_id)

    # Calculate queue metrics in SQL over all organization jobs without materializing rows
    status_rows = db.execute(
        select(ProcessingJob.status, func.count(ProcessingJob.id))
        .where(ProcessingJob.organization_id == organization_id)
        .group_by(ProcessingJob.status)
    ).all()
    counts_by_status = {row[0]: int(row[1]) for row in status_rows}
    total = sum(counts_by_status.values())
    queued_count = (
        counts_by_status.get(ProcessingJobStatus.PENDING.value, 0)
        + counts_by_status.get(ProcessingJobStatus.RETRY.value, 0)
    )
    running_count = sum(
        counts_by_status.get(status_val, 0)
        for status_val in (
            ProcessingJobStatus.PROCESSING.value,
            ProcessingJobStatus.OCR.value,
            ProcessingJobStatus.CHUNKING.value,
            ProcessingJobStatus.EMBEDDING.value,
        )
    )
    completed_count = counts_by_status.get(ProcessingJobStatus.COMPLETED.value, 0)
    failed_count = counts_by_status.get(ProcessingJobStatus.FAILED.value, 0)

    query = base_query
    if status_filter:
        clean_status = status_filter.lower().strip()
        if clean_status == "running":
            query = query.filter(
                ProcessingJob.status.in_([
                    ProcessingJobStatus.PROCESSING.value,
                    ProcessingJobStatus.OCR.value,
                    ProcessingJobStatus.CHUNKING.value,
                    ProcessingJobStatus.EMBEDDING.value,
                ])
            )
        else:
            query = query.filter(ProcessingJob.status == clean_status)

    if document_id:
        query = query.filter(ProcessingJob.document_id == document_id)

    paginated_jobs = (
        query.order_by(desc(ProcessingJob.created_at))
        .offset(offset)
        .limit(limit)
        .all()
    )

    job_responses = [
        _to_job_response(
            j,
            current_user_id=current_user_id,
            can_manage=can_manage,
            can_upload=can_upload,
            can_retry_perm=can_retry_perm,
        )
        for j in paginated_jobs
    ]

    return ProcessingJobListResponse(
        jobs=job_responses,
        total=total,
        queued_count=queued_count,
        running_count=running_count,
        completed_count=completed_count,
        failed_count=failed_count,
        generated_at=datetime.now(timezone.utc),
    )


def get_processing_job_detail(
    db: Session,
    organization_id: uuid.UUID,
    job_id: uuid.UUID,
    current_user_id: uuid.UUID | None = None,
    can_manage: bool = False,
    can_upload: bool = False,
    can_retry_perm: bool = False,
) -> ProcessingJobDetailResponse:
    """Retrieve full processing job details with attempt history and permission context."""
    job = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.id == job_id, ProcessingJob.organization_id == organization_id)
        .first()
    )
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Processing job not found.",
        )

    base_response = _to_job_response(
        job,
        current_user_id=current_user_id,
        can_manage=can_manage,
        can_upload=can_upload,
        can_retry_perm=can_retry_perm,
    )

    uploader_name = None
    is_owner = False
    if job.document and current_user_id:
        is_owner = (job.document.created_by_user_id == current_user_id)
        if job.document.created_by:
            uploader_name = f"{job.document.created_by.first_name} {job.document.created_by.last_name or ''}".strip()

    can_execute = (job.status in (ProcessingJobStatus.PENDING.value, ProcessingJobStatus.RETRY.value)) and (
        can_manage or (can_upload and is_owner)
    )
    can_retry = (
        job.status == ProcessingJobStatus.FAILED.value
        and job.retry_count < 5
        and can_retry_perm
    )

    return ProcessingJobDetailResponse(
        id=base_response.id,
        organization_id=base_response.organization_id,
        document_id=base_response.document_id,
        document_name=base_response.document_name,
        file_type=base_response.file_type,
        version=base_response.version,
        version_id=base_response.version_id,
        collection_id=base_response.collection_id,
        collection_name=base_response.collection_name,
        status=base_response.status,
        current_stage=base_response.current_stage,
        active_stage=base_response.active_stage,
        stages=base_response.stages,
        retry_count=base_response.retry_count,
        error_code=job.error_code,
        error_message=base_response.error_message,
        attempt_history=list(job.attempt_history or []),
        uploader_name=uploader_name,
        is_owner=is_owner,
        can_execute=can_execute,
        can_retry=can_retry,
        started_at=base_response.started_at,
        completed_at=base_response.completed_at,
        created_at=base_response.created_at,
        updated_at=base_response.updated_at,
        generated_at=datetime.now(timezone.utc),
    )


def retry_processing_job(
    db: Session,
    organization_id: uuid.UUID,
    job_id: uuid.UUID,
    current_user_id: uuid.UUID,
    can_retry: bool = False,
) -> ProcessingJobResponse:
    """Safely retry a failed processing job, recording attempt history.

    Restricted strictly to operators holding explicit processing.retry permission.
    """
    job = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.id == job_id, ProcessingJob.organization_id == organization_id)
        .with_for_update()
        .first()
    )
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Processing job not found.",
        )

    # Permission check: dedicated processing.retry capability required explicitly
    if not can_retry:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to retry this processing job. Explicit processing.retry permission required.",
        )

    # Only failed jobs can be retried
    if job.status != ProcessingJobStatus.FAILED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot retry job in '{job.status}' state. Only failed jobs can be retried.",
        )

    # Bounded retries to prevent unbounded loops
    if job.retry_count >= 5:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Maximum retry limit reached (5 attempts). Manual intervention required.",
        )

    # Document version eligibility check
    ver = db.get(DocumentVersion, job.document_version_id)
    if not ver or ver.approval_status not in (ReviewStatus.APPROVED.value, ReviewStatus.PUBLISHED.value):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot retry processing for a document version that is not approved.",
        )

    now = datetime.now(timezone.utc)
    # Record previous attempt in audit history
    history_entry: dict[str, Any] = {
        "attempt": job.retry_count + 1,
        "failed_at": job.updated_at.isoformat() if job.updated_at else now.isoformat(),
        "stage": job.current_stage,
        "error_code": job.error_code,
        "error_message": job.error_message or "Unknown failure",
    }
    updated_history = list(job.attempt_history or [])
    updated_history.append(history_entry)

    # Transition job to retry/pending state
    job.attempt_history = updated_history
    job.retry_count += 1
    job.status = ProcessingJobStatus.PENDING.value
    job.current_stage = ProcessingStage.UPLOAD.value
    job.error_code = None
    job.error_message = None
    job.updated_at = now

    db.commit()
    db.refresh(job)

    # Dispatch retried job to background worker execution
    dispatch_processing_job(organization_id=organization_id, job_id=job.id)

    return _to_job_response(job, current_user_id=current_user_id, can_retry_perm=can_retry)


# ---------------------------------------------------------------------------
# Background Worker Dispatcher
# ---------------------------------------------------------------------------

_processing_executor = concurrent.futures.ThreadPoolExecutor(
    max_workers=4,
    thread_name_prefix="cc-proc-worker",
)
_active_futures: list[concurrent.futures.Future] = []


def create_worker_session() -> Session:
    """Create a database session for background worker execution, respecting test overrides if active."""
    from app.main import app
    from app.db.session import get_db, SessionLocal
    if get_db in app.dependency_overrides:
        gen = app.dependency_overrides[get_db]()
        return next(gen)
    return SessionLocal()


def _run_job_worker(organization_id: uuid.UUID, job_id: uuid.UUID) -> None:
    """Independent worker thread executing the multi-stage AI ingestion pipeline."""
    worker_db = create_worker_session()
    try:
        execute_processing_pipeline(
            db=worker_db,
            organization_id=organization_id,
            job_id=job_id,
        )
    except Exception as exc:
        logger.error("Background processing pipeline execution failed for job %s: %s", job_id, exc)
    finally:
        worker_db.close()


def dispatch_processing_job(organization_id: uuid.UUID, job_id: uuid.UUID) -> concurrent.futures.Future:
    """Dispatch an approved/retried document processing job to background worker execution.

    Must be called only after the transaction creating or updating the job has successfully committed.
    """
    future = _processing_executor.submit(_run_job_worker, organization_id, job_id)
    _active_futures.append(future)
    return future


def wait_for_all_processing_jobs(timeout: float = 15.0) -> None:
    """Wait for all pending background processing futures to complete (used in test suites)."""
    while _active_futures:
        fut = _active_futures.pop(0)
        try:
            fut.result(timeout=timeout)
        except Exception as exc:
            logger.debug("Background processing future completed with error: %s", exc)


# ---------------------------------------------------------------------------
# Module 11: Document Processing Engine Execution
# ---------------------------------------------------------------------------

def execute_processing_pipeline(
    db: Session,
    organization_id: uuid.UUID,
    job_id: uuid.UUID,
) -> ProcessingJob:
    """Execute the end-to-end extraction, normalization, and chunking pipeline for a processing job."""
    job = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.id == job_id, ProcessingJob.organization_id == organization_id)
        .with_for_update()
        .first()
    )
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Processing job not found.",
        )

    # Concurrency guard: reject duplicate execution if job is already in progress
    if job.status in (
        ProcessingJobStatus.PROCESSING.value,
        ProcessingJobStatus.OCR.value,
        ProcessingJobStatus.CHUNKING.value,
        ProcessingJobStatus.EMBEDDING.value,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Processing job is currently running.",
        )

    doc = job.document
    ver = job.version
    if not doc or not ver:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Associated document or version not found.",
        )

    # Verification: must be approved or published to enter processing
    if ver.approval_status not in (ReviewStatus.APPROVED.value, ReviewStatus.PUBLISHED.value):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot process document version with status '{ver.approval_status}'. Must be approved.",
        )

    start_time = datetime.now(timezone.utc)
    # 1. Transition to running extraction
    job.status = ProcessingJobStatus.PROCESSING.value
    job.current_stage = ProcessingStage.EXTRACT.value
    job.started_at = start_time
    job.updated_at = start_time
    job.error_code = None
    job.error_message = None
    db.commit()

    try:
        # Retrieve file content from storage abstraction
        storage = get_storage_backend()
        try:
            content = storage.retrieve(ver.file_location)
        except Exception as store_err:
            raise StorageError(f"Failed to retrieve file from storage: {store_err}") from store_err

        # Check if OCR status should be surfaced
        is_image = ver.file_type in ("png", "jpg", "jpeg", "image") or ver.mime_type.startswith("image/")
        if is_image:
            job.status = ProcessingJobStatus.OCR.value
            job.updated_at = datetime.now(timezone.utc)
            db.commit()

        # Extract content using specialized extractor
        extractor = ExtractorFactory.get_extractor(
            filename=ver.file_name,
            file_type=ver.file_type,
            mime_type=ver.mime_type,
        )
        extraction_result = extractor.extract(content, filename=ver.file_name)

        # 2. Transition to chunking stage
        job.status = ProcessingJobStatus.CHUNKING.value
        job.current_stage = ProcessingStage.CHUNK.value
        job.updated_at = datetime.now(timezone.utc)
        db.commit()

        # 3. Clean and chunk deterministically
        chunker = StructureAwareChunker()
        chunks_data = chunker.chunk(extraction_result)
        if not chunks_data:
            raise EmptyDocumentError(f"Document '{ver.file_name}' produced zero chunks after processing.")

        # 4. Atomic chunk persistence (wipe existing chunks for this version then bulk insert)
        db.execute(
            delete(DocumentChunk).where(DocumentChunk.document_version_id == ver.id)
        )

        metadata_snapshot = {
            "document_id": str(doc.id),
            "document_name": doc.name,
            "document_version_id": str(ver.id),
            "version_number": ver.version_number,
            "file_name": ver.file_name,
            "file_type": ver.file_type,
            "mime_type": ver.mime_type,
            "collection_id": str(doc.collection_id) if doc.collection_id else None,
            "created_at": ver.created_at.isoformat() if ver.created_at else start_time.isoformat(),
            "total_chunks": len(chunks_data),
            "extraction_metadata": extraction_result.metadata,
        }

        for chunk_item in chunks_data:
            chunk_orm = DocumentChunk(
                id=uuid.uuid4(),
                organization_id=organization_id,
                document_id=doc.id,
                document_version_id=ver.id,
                collection_id=doc.collection_id,
                chunk_index=chunk_item.chunk_index,
                content=chunk_item.content,
                char_count=chunk_item.char_count,
                token_count=chunk_item.token_count,
                provenance=chunk_item.provenance,
                metadata_snapshot=metadata_snapshot,
                checksum=chunk_item.checksum,
                created_at=datetime.now(timezone.utc),
            )
            db.add(chunk_orm)

        db.commit()

        # 5. Transition to embedding stage (Module 12: Embedding Layer)
        job.status = ProcessingJobStatus.EMBEDDING.value
        job.current_stage = ProcessingStage.EMBED.value
        job.updated_at = datetime.now(timezone.utc)
        db.commit()

        # Generate and persist dense semantic vectors for all chunks
        embedding_service = EmbeddingService()
        embedding_service.generate_chunk_embeddings(
            db=db,
            organization_id=organization_id,
            document_version_id=ver.id,
        )

        # 6. Transition to indexing stage (Module 13: Vector Store and Indexing)
        job.status = ProcessingJobStatus.PROCESSING.value
        job.current_stage = ProcessingStage.INDEX.value
        job.updated_at = datetime.now(timezone.utc)
        db.commit()

        vector_index_service = VectorIndexService()
        vector_index_service.index_version(
            db=db,
            organization_id=organization_id,
            document_version_id=ver.id,
        )

        # 7. Complete processing pipeline and mark knowledge ready
        completed_now = datetime.now(timezone.utc)
        job.status = ProcessingJobStatus.COMPLETED.value
        job.current_stage = ProcessingStage.READY.value
        job.completed_at = completed_now
        job.updated_at = completed_now
        job.error_code = None
        job.error_message = None

        # 8. Governance activation: promote active knowledge version only if document is published
        doc_locked = (
            db.query(Document)
            .filter(Document.id == doc.id, Document.organization_id == organization_id)
            .with_for_update()
            .first()
        )
        if doc_locked and doc_locked.approval_status == ReviewStatus.PUBLISHED.value and ver.approval_status in (
            ReviewStatus.APPROVED.value,
            ReviewStatus.PUBLISHED.value,
            ReviewStatus.INDEXED.value,
        ):
            doc_locked.active_knowledge_version_id = ver.id
            doc_locked.updated_at = completed_now

        db.commit()
        db.refresh(job)
        return job

    except Exception as exc:
        db.rollback()

        # Map error to structured classification
        error_code = "ERR_PROCESSING_FAILED"
        if isinstance(exc, UnsupportedFileTypeError):
            error_code = "ERR_UNSUPPORTED_FILE_TYPE"
        elif isinstance(exc, CorruptedFileError):
            error_code = "ERR_CORRUPTED_FILE"
        elif isinstance(exc, PasswordProtectedFileError):
            error_code = "ERR_PASSWORD_PROTECTED"
        elif isinstance(exc, EmptyDocumentError):
            error_code = "ERR_EMPTY_DOCUMENT"
        elif isinstance(exc, OcrUnavailableError):
            error_code = "ERR_OCR_UNAVAILABLE"
        elif isinstance(exc, OcrExecutionError):
            error_code = "ERR_OCR_EXECUTION_FAILED"
        elif isinstance(exc, StorageError):
            error_code = "ERR_STORAGE_READ_FAILED"
        elif isinstance(exc, EmbeddingError):
            error_code = "ERR_EMBEDDING_FAILED"
        elif isinstance(exc, VectorStoreError):
            error_code = "ERR_INDEXING_FAILED"

        sanitized_msg = _sanitize_error_message(str(exc), error_code)
        fail_now = datetime.now(timezone.utc)

        job = (
            db.query(ProcessingJob)
            .filter(ProcessingJob.id == job_id, ProcessingJob.organization_id == organization_id)
            .first()
        )
        if job:
            job.status = ProcessingJobStatus.FAILED.value
            job.error_code = error_code
            job.error_message = sanitized_msg
            job.updated_at = fail_now

            # Record attempt history
            history_entry = {
                "attempt": job.retry_count + 1,
                "failed_at": fail_now.isoformat(),
                "stage": job.current_stage,
                "error_code": error_code,
                "error_message": sanitized_msg,
            }
            updated_history = list(job.attempt_history or [])
            updated_history.append(history_entry)
            job.attempt_history = updated_history

            db.commit()
            db.refresh(job)
            logger.error(
                "Processing job %s failed at stage '%s' with code '%s': %s",
                job.id,
                job.current_stage,
                error_code,
                sanitized_msg,
            )
            return job
        raise exc


def list_version_chunks(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    version_id: uuid.UUID,
    current_user_id: uuid.UUID | None = None,
    can_view: bool = True,
    can_manage: bool = False,
    can_upload: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> DocumentChunkListResponse:
    """List all deterministic chunks generated for an approved document version."""
    doc = (
        db.query(Document)
        .filter(Document.id == document_id, Document.organization_id == organization_id)
        .first()
    )
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )

    # Authorization enforcement: restricted to operators with processing.view or processing.manage
    if not (can_view or can_manage):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to view chunks for this document.",
        )

    ver = (
        db.query(DocumentVersion)
        .filter(DocumentVersion.id == version_id, DocumentVersion.document_id == document_id)
        .first()
    )
    if not ver:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document version not found.",
        )

    total = (
        db.query(func.count(DocumentChunk.id))
        .filter(
            DocumentChunk.organization_id == organization_id,
            DocumentChunk.document_version_id == version_id,
        )
        .scalar()
        or 0
    )

    chunks = (
        db.query(DocumentChunk)
        .filter(
            DocumentChunk.organization_id == organization_id,
            DocumentChunk.document_version_id == version_id,
        )
        .order_by(DocumentChunk.chunk_index.asc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    chunk_responses = []
    for c in chunks:
        resp = DocumentChunkResponse.model_validate(c)
        # Protect internal raw text content from HTTP exfiltration
        resp.content = ""
        chunk_responses.append(resp)

    return DocumentChunkListResponse(
        chunks=chunk_responses,
        total=total,
        document_id=document_id,
        version_id=version_id,
        version_number=ver.version_number,
        generated_at=datetime.now(timezone.utc),
    )


def list_job_chunks(
    db: Session,
    organization_id: uuid.UUID,
    job_id: uuid.UUID,
    current_user_id: uuid.UUID | None = None,
    can_view: bool = True,
    can_manage: bool = False,
    can_upload: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> DocumentChunkListResponse:
    """List all chunks associated with a specific processing job."""
    job = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.id == job_id, ProcessingJob.organization_id == organization_id)
        .first()
    )
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Processing job not found.",
        )

    return list_version_chunks(
        db=db,
        organization_id=organization_id,
        document_id=job.document_id,
        version_id=job.document_version_id,
        current_user_id=current_user_id,
        can_view=can_view,
        can_manage=can_manage,
        can_upload=can_upload,
        limit=limit,
        offset=offset,
    )


def fail_job_for_test(
    db: Session,
    organization_id: uuid.UUID,
    job_id: uuid.UUID,
    error_message: str = "Processing stopped: Extraction service unavailable.",
    stage: str = ProcessingStage.EXTRACT.value,
) -> ProcessingJob:
    """Helper for testing failure and retry lifecycle transitions."""
    job = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.id == job_id, ProcessingJob.organization_id == organization_id)
        .with_for_update()
        .first()
    )
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Processing job not found.",
        )

    now = datetime.now(timezone.utc)
    job.status = ProcessingJobStatus.FAILED.value
    job.current_stage = stage
    job.error_code = "ERR_PROCESSING_FAILED"
    job.error_message = error_message
    job.updated_at = now
    db.commit()
    db.refresh(job)
    return job
