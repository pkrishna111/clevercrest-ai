"""Processing jobs API routes for CleverCrest AI (Module 10).

Exposes organization-scoped endpoints for listing processing jobs, inspecting job details,
and retrying failed jobs with strict RBAC authorization and tenant isolation.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import check_user_permission, require_any_permission, require_permission
from app.db.session import get_db
from app.models.organization_membership import OrganizationMembership
from app.models.processing_job import ProcessingJob
from app.schemas.document_chunk import DocumentChunkListResponse
from app.schemas.processing_job import (
    ProcessingJobDetailResponse,
    ProcessingJobListResponse,
    ProcessingJobResponse,
    ProcessingJobRetryResponse,
)
from app.services import processing_service

router = APIRouter(tags=["Processing Jobs"])


@router.get(
    "/organizations/{organization_id}/processing-jobs",
    response_model=ProcessingJobListResponse,
)
def list_processing_jobs(
    organization_id: UUID,
    status: str | None = Query(default=None, description="Filter by status (pending, processing, completed, failed, etc.)"),
    document_id: UUID | None = Query(default=None, description="Filter jobs by specific document ID"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_membership: OrganizationMembership = Depends(
        require_any_permission("processing.view", "processing.manage")
    ),
    db: Session = Depends(get_db),
) -> ProcessingJobListResponse:
    """List processing jobs for the active organization with operational queue metrics.
    
    Requires processing.view or processing.manage permission.
    """
    can_manage = check_user_permission(db, current_membership, "processing.manage")
    can_retry = check_user_permission(db, current_membership, "processing.retry")
    return processing_service.list_processing_jobs(
        db=db,
        organization_id=current_membership.organization_id,
        status_filter=status,
        document_id=document_id,
        limit=limit,
        offset=offset,
        current_user_id=current_membership.user_id,
        can_manage=can_manage,
        can_upload=False,
        can_retry_perm=can_retry,
    )


@router.get(
    "/organizations/{organization_id}/processing-jobs/{job_id}",
    response_model=ProcessingJobDetailResponse,
)
def get_processing_job_detail(
    organization_id: UUID,
    job_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_any_permission("processing.view", "processing.manage")
    ),
    db: Session = Depends(get_db),
) -> ProcessingJobDetailResponse:
    """Retrieve full details of a specific processing job, including execution stages and attempt history.
    
    Requires processing.view or processing.manage permission.
    """
    can_manage = check_user_permission(db, current_membership, "processing.manage")
    can_retry = check_user_permission(db, current_membership, "processing.retry")

    return processing_service.get_processing_job_detail(
        db=db,
        organization_id=current_membership.organization_id,
        job_id=job_id,
        current_user_id=current_membership.user_id,
        can_manage=can_manage,
        can_upload=False,
        can_retry_perm=can_retry,
    )


@router.post(
    "/organizations/{organization_id}/processing-jobs/{job_id}/retry",
    response_model=ProcessingJobRetryResponse,
)
def retry_processing_job(
    organization_id: UUID,
    job_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("processing.retry")
    ),
    db: Session = Depends(get_db),
) -> ProcessingJobRetryResponse:
    """Retry a failed processing job.
    
    Restricted strictly to operators holding processing.retry.
    """
    can_retry = check_user_permission(db, current_membership, "processing.retry")

    retried_job = processing_service.retry_processing_job(
        db=db,
        organization_id=current_membership.organization_id,
        job_id=job_id,
        current_user_id=current_membership.user_id,
        can_retry=can_retry,
    )
    return ProcessingJobRetryResponse(
        message="Processing job retry scheduled successfully.",
        job=retried_job,
    )


@router.post(
    "/organizations/{organization_id}/processing-jobs/{job_id}/fail-for-test",
    response_model=ProcessingJobResponse,
    status_code=status.HTTP_200_OK,
)
def fail_processing_job_for_test(
    organization_id: UUID,
    job_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("processing.manage")
    ),
    db: Session = Depends(get_db),
) -> ProcessingJobResponse:
    """Transition a job to failed state for testing and verification of retry workflows.
    
    Requires processing.manage permission.
    """
    failed_job = processing_service.fail_job_for_test(
        db=db,
        organization_id=current_membership.organization_id,
        job_id=job_id,
        error_message="Simulated worker failure: extraction service timed out.",
    )
    can_manage = check_user_permission(db, current_membership, "processing.manage")
    can_retry = check_user_permission(db, current_membership, "processing.retry")
    return processing_service._to_job_response(
        failed_job,
        current_user_id=current_membership.user_id,
        can_manage=can_manage,
        can_upload=False,
        can_retry_perm=can_retry,
    )


@router.get(
    "/organizations/{organization_id}/processing-jobs/{job_id}/chunks",
    response_model=DocumentChunkListResponse,
)
def list_processing_job_chunks(
    organization_id: UUID,
    job_id: UUID,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_membership: OrganizationMembership = Depends(
        require_any_permission("processing.view", "processing.manage")
    ),
    db: Session = Depends(get_db),
) -> DocumentChunkListResponse:
    """List deterministic extracted chunks for a processing job.

    Restricted to authorized operators. Raw chunk text is sanitized to protect against exfiltration.
    """
    can_manage = check_user_permission(db, current_membership, "processing.manage")

    return processing_service.list_job_chunks(
        db=db,
        organization_id=current_membership.organization_id,
        job_id=job_id,
        current_user_id=current_membership.user_id,
        can_view=True,
        can_manage=can_manage,
        can_upload=False,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/organizations/{organization_id}/processing-jobs/{job_id}/execute",
    response_model=ProcessingJobResponse,
)
def execute_processing_job(
    organization_id: UUID,
    job_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("processing.manage")
    ),
    db: Session = Depends(get_db),
) -> ProcessingJobResponse:
    """Execute the processing pipeline for an authorized operational action."""
    job = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.id == job_id, ProcessingJob.organization_id == current_membership.organization_id)
        .first()
    )
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Processing job not found.",
        )

    executed_job = processing_service.execute_processing_pipeline(
        db=db,
        organization_id=current_membership.organization_id,
        job_id=job_id,
    )
    can_retry = check_user_permission(db, current_membership, "processing.retry")
    return processing_service._to_job_response(
        executed_job,
        current_user_id=current_membership.user_id,
        can_manage=True,
        can_upload=False,
        can_retry_perm=can_retry,
    )
