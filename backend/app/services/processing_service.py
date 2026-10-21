"""Processing job service implementation for CleverCrest AI (Module 10).

Manages the lifecycle, queuing, metrics, stage progression, and retries of
document processing jobs. Enforces strict multi-tenant boundaries and
exact version integrity.
"""

from datetime import datetime, timezone
from typing import Any
import uuid

from fastapi import HTTPException, status
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.models.document import Document, DocumentVersion
from app.models.document_review import ReviewStatus
from app.models.processing_job import (
    ProcessingJob,
    ProcessingJobStatus,
    ProcessingStage,
)
from app.schemas.processing_job import (
    ProcessingJobDetailResponse,
    ProcessingJobListResponse,
    ProcessingJobResponse,
    ProcessingStageResponse,
)

STAGE_DEFINITIONS: tuple[tuple[str, str], ...] = (
    (ProcessingStage.UPLOAD.value, "Upload"),
    (ProcessingStage.EXTRACT.value, "Extract"),
    (ProcessingStage.CHUNK.value, "Chunk"),
    (ProcessingStage.EMBED.value, "Embed"),
    (ProcessingStage.INDEX.value, "Index"),
    (ProcessingStage.READY.value, "Knowledge Ready"),
)

STAGE_ORDER: list[str] = [stage_id for stage_id, _ in STAGE_DEFINITIONS]


def _build_stages(job_status: str, current_stage: str) -> list[ProcessingStageResponse]:
    """Calculate the presentation state for each of the six processing stages."""
    stages: list[ProcessingStageResponse] = []
    current_index = STAGE_ORDER.index(current_stage) if current_stage in STAGE_ORDER else 0

    for idx, (stage_id, label) in enumerate(STAGE_DEFINITIONS):
        if job_status == ProcessingJobStatus.COMPLETED.value:
            state = "completed"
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


def _to_job_response(job: ProcessingJob) -> ProcessingJobResponse:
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
) -> ProcessingJobListResponse:
    """List processing jobs scoped to an organization with queue metrics."""
    base_query = db.query(ProcessingJob).filter(ProcessingJob.organization_id == organization_id)

    # Calculate queue metrics over all organization jobs
    all_jobs = base_query.all()
    total = len(all_jobs)
    queued_count = sum(
        1 for j in all_jobs if j.status in (ProcessingJobStatus.PENDING.value, ProcessingJobStatus.RETRY.value)
    )
    running_count = sum(
        1
        for j in all_jobs
        if j.status in (
            ProcessingJobStatus.PROCESSING.value,
            ProcessingJobStatus.OCR.value,
            ProcessingJobStatus.CHUNKING.value,
            ProcessingJobStatus.EMBEDDING.value,
        )
    )
    completed_count = sum(
        1 for j in all_jobs if j.status == ProcessingJobStatus.COMPLETED.value
    )
    failed_count = sum(
        1 for j in all_jobs if j.status == ProcessingJobStatus.FAILED.value
    )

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

    job_responses = [_to_job_response(j) for j in paginated_jobs]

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

    base_response = _to_job_response(job)

    uploader_name = None
    is_owner = False
    if job.document and current_user_id:
        is_owner = (job.document.created_by_user_id == current_user_id)
        if job.document.created_by:
            uploader_name = f"{job.document.created_by.first_name} {job.document.created_by.last_name or ''}".strip()

    can_retry = (job.status == ProcessingJobStatus.FAILED.value) and (can_manage or (can_upload and is_owner))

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
    can_manage: bool = False,
    can_upload: bool = False,
) -> ProcessingJobResponse:
    """Safely retry a failed processing job, recording attempt history."""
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

    # Ownership and permission check
    is_owner = bool(job.document and job.document.created_by_user_id == current_user_id)
    if not can_manage:
        if not (can_upload and is_owner):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to retry this processing job. Only the document owner or an authorized document manager can retry jobs.",
            )

    # Only failed jobs can be retried
    if job.status != ProcessingJobStatus.FAILED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot retry job in '{job.status}' state. Only failed jobs can be retried.",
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
    return _to_job_response(job)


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
