"""Processing jobs API routes for CleverCrest AI (Module 10).

Exposes organization-scoped endpoints for listing processing jobs, inspecting job details,
and retrying failed jobs with strict RBAC authorization and tenant isolation.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import check_user_permission, require_any_permission
from app.db.session import get_db
from app.models.organization_membership import OrganizationMembership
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
        require_any_permission("documents.view", "documents.manage", "documents.upload")
    ),
    db: Session = Depends(get_db),
) -> ProcessingJobListResponse:
    """List processing jobs for the active organization with operational queue metrics.
    
    Requires documents.view, documents.manage, or documents.upload permission.
    """
    return processing_service.list_processing_jobs(
        db=db,
        organization_id=current_membership.organization_id,
        status_filter=status,
        document_id=document_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/organizations/{organization_id}/processing-jobs/{job_id}",
    response_model=ProcessingJobDetailResponse,
)
def get_processing_job_detail(
    organization_id: UUID,
    job_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_any_permission("documents.view", "documents.manage", "documents.upload")
    ),
    db: Session = Depends(get_db),
) -> ProcessingJobDetailResponse:
    """Retrieve full details of a specific processing job, including execution stages and attempt history.
    
    Requires documents.view, documents.manage, or documents.upload permission.
    """
    can_manage = check_user_permission(db, current_membership, "documents.manage")
    can_upload = check_user_permission(db, current_membership, "documents.upload")

    return processing_service.get_processing_job_detail(
        db=db,
        organization_id=current_membership.organization_id,
        job_id=job_id,
        current_user_id=current_membership.user_id,
        can_manage=can_manage,
        can_upload=can_upload,
    )


@router.post(
    "/organizations/{organization_id}/processing-jobs/{job_id}/retry",
    response_model=ProcessingJobRetryResponse,
)
def retry_processing_job(
    organization_id: UUID,
    job_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_any_permission("documents.manage", "documents.upload")
    ),
    db: Session = Depends(get_db),
) -> ProcessingJobRetryResponse:
    """Retry a failed processing job.
    
    Only failed jobs for approved document versions can be retried.
    Document managers can retry any job in the organization.
    Document owners (uploaders) can retry their own failed jobs.
    """
    can_manage = check_user_permission(db, current_membership, "documents.manage")
    can_upload = check_user_permission(db, current_membership, "documents.upload")

    retried_job = processing_service.retry_processing_job(
        db=db,
        organization_id=current_membership.organization_id,
        job_id=job_id,
        current_user_id=current_membership.user_id,
        can_manage=can_manage,
        can_upload=can_upload,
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
        require_any_permission("documents.manage")
    ),
    db: Session = Depends(get_db),
) -> ProcessingJobResponse:
    """Transition a job to failed state for testing and verification of retry workflows.
    
    Requires documents.manage permission.
    """
    failed_job = processing_service.fail_job_for_test(
        db=db,
        organization_id=current_membership.organization_id,
        job_id=job_id,
        error_message="Simulated worker failure: extraction service timed out.",
    )
    return processing_service._to_job_response(failed_job)
