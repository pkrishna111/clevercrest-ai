"""API endpoints for Document Governance and Approval Workflow (Module 9).

Endpoints:
  GET  /organizations/{org_id}/approval-queue              - List documents awaiting review
  GET  /organizations/{org_id}/approval-queue/{doc_id}     - Retrieve review details & history
  POST /organizations/{org_id}/documents/{doc_id}/submit   - Submit a document version for review
  POST /organizations/{org_id}/approval-queue/{doc_id}/claim - Claim/start review
  POST /organizations/{org_id}/approval-queue/{doc_id}/decide - Decide review (approve, reject, request_revision)
  POST /organizations/{org_id}/documents/{doc_id}/resubmit - Resubmit after revision
  POST /organizations/{org_id}/documents/{doc_id}/publish  - Publish an approved version
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import (
    require_any_permission,
    require_permission,
)
from app.db.session import get_db
from app.models.organization_membership import OrganizationMembership
from app.models.permission import Permission
from app.models.role_permission import RolePermission
from app.schemas.approval import (
    ApprovalDetailResponse,
    ApprovalQueueListResponse,
    ResubmitReviewRequest,
    ReviewDecisionRequest,
    SubmitForReviewRequest,
)
from app.services import approval_service

router = APIRouter(tags=["approvals"])


def _check_has_permission(db: Session, role_id: UUID | None, permission_name: str) -> bool:
    if role_id is None:
        return False
    granted = db.scalar(
        select(RolePermission.role_id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            RolePermission.role_id == role_id,
            Permission.name == permission_name,
        )
        .limit(1)
    )
    return granted is not None


@router.get(
    "/organizations/{organization_id}/approval-queue",
    response_model=ApprovalQueueListResponse,
)
def list_approval_queue(
    organization_id: UUID,
    status_filter: str | None = Query(default=None, alias="status"),
    collection_id: UUID | None = Query(default=None),
    search: str | None = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
    current_membership: OrganizationMembership = Depends(
        require_any_permission("documents.review", "documents.approve", "documents.manage")
    ),
    db: Session = Depends(get_db),
) -> ApprovalQueueListResponse:
    """List documents in the organization's approval queue.
    
    Requires documents.review, documents.approve, or documents.manage permission.
    """
    return approval_service.get_approval_queue(
        db=db,
        organization_id=current_membership.organization_id,
        status_filter=status_filter,
        collection_id=collection_id,
        search=search,
        skip=skip,
        limit=limit,
    )


@router.get(
    "/organizations/{organization_id}/approval-queue/{document_id}",
    response_model=ApprovalDetailResponse,
)
def get_approval_review_detail(
    organization_id: UUID,
    document_id: UUID,
    version_id: UUID | None = Query(default=None),
    current_membership: OrganizationMembership = Depends(
        require_any_permission("documents.view", "documents.review", "documents.approve", "documents.manage")
    ),
    db: Session = Depends(get_db),
) -> ApprovalDetailResponse:
    """Retrieve review details and complete decision history for a document.
    
    Access policy:
    - Reviewers and managers (documents.review, documents.approve, documents.manage) can view review details.
    - Requesters (creators/submitters of this document) can view review details and their actionable feedback.
    - Unrelated members without review/management permissions are rejected with 403 Forbidden to protect review comment confidentiality.
    """
    can_review_or_manage = (
        _check_has_permission(db, current_membership.organization_role_id, "documents.review")
        or _check_has_permission(db, current_membership.organization_role_id, "documents.approve")
        or _check_has_permission(db, current_membership.organization_role_id, "documents.manage")
    )
    return approval_service.get_document_review_detail(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        version_id=version_id,
        current_user_id=current_membership.user_id,
        can_review_or_manage=can_review_or_manage,
    )


@router.post(
    "/organizations/{organization_id}/documents/{document_id}/submit",
    response_model=ApprovalDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def submit_document_for_review(
    organization_id: UUID,
    document_id: UUID,
    payload: SubmitForReviewRequest | None = None,
    current_membership: OrganizationMembership = Depends(
        require_any_permission("documents.manage", "documents.upload")
    ),
    db: Session = Depends(get_db),
) -> ApprovalDetailResponse:
    """Submit a document version for governance review.
    
    Requires documents.manage or documents.upload permission.
    """
    target_version_id = payload.version_id if payload else None
    comment = payload.comment if payload else None

    return approval_service.submit_document_for_review(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        user_id=current_membership.user_id,
        version_id=target_version_id,
        comment=comment,
    )


@router.post(
    "/organizations/{organization_id}/approval-queue/{document_id}/claim",
    response_model=ApprovalDetailResponse,
)
def claim_review(
    organization_id: UUID,
    document_id: UUID,
    version_id: UUID | None = Query(default=None),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.review")
    ),
    db: Session = Depends(get_db),
) -> ApprovalDetailResponse:
    """Claim a submitted document to place it under review.
    
    Requires documents.review permission.
    """
    return approval_service.claim_review(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        user_id=current_membership.user_id,
        version_id=version_id,
    )


@router.post(
    "/organizations/{organization_id}/approval-queue/{document_id}/decide",
    response_model=ApprovalDetailResponse,
)
def decide_review(
    organization_id: UUID,
    document_id: UUID,
    payload: ReviewDecisionRequest,
    version_id: UUID | None = Query(default=None),
    current_membership: OrganizationMembership = Depends(
        require_any_permission("documents.review", "documents.approve", "documents.reject", "documents.manage")
    ),
    db: Session = Depends(get_db),
) -> ApprovalDetailResponse:
    """Apply a governance decision ('approve', 'reject', 'request_revision', or 'claim').
    
    Enforces distinct permission checks:
      - 'approve' requires documents.approve or documents.manage
      - 'reject' requires documents.reject or documents.manage
      - 'request_revision' requires documents.review, documents.approve, documents.reject, or documents.manage
    """
    action = payload.action.lower().strip()
    role_id = current_membership.organization_role_id

    # Specific permission enforcement per action
    if action == "approve":
        can_approve = _check_has_permission(db, role_id, "documents.approve") or _check_has_permission(db, role_id, "documents.manage")
        if not can_approve:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to approve documents in this organization.",
            )
    elif action == "reject":
        can_reject = _check_has_permission(db, role_id, "documents.reject") or _check_has_permission(db, role_id, "documents.manage")
        if not can_reject:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to reject documents in this organization.",
            )
    elif action in ("request_revision", "claim"):
        can_review = (
            _check_has_permission(db, role_id, "documents.review")
            or _check_has_permission(db, role_id, "documents.approve")
            or _check_has_permission(db, role_id, "documents.reject")
            or _check_has_permission(db, role_id, "documents.manage")
        )
        if not can_review:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to review documents in this organization.",
            )

    return approval_service.decide_review(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        user_id=current_membership.user_id,
        action=action,
        comment=payload.comment,
        version_id=version_id,
    )


@router.post(
    "/organizations/{organization_id}/documents/{document_id}/resubmit",
    response_model=ApprovalDetailResponse,
)
def resubmit_review(
    organization_id: UUID,
    document_id: UUID,
    payload: ResubmitReviewRequest | None = None,
    version_id: UUID | None = Query(default=None),
    current_membership: OrganizationMembership = Depends(
        require_any_permission("documents.manage", "documents.upload")
    ),
    db: Session = Depends(get_db),
) -> ApprovalDetailResponse:
    """Resubmit a document version after addressing revision requests.
    
    Requires documents.manage or documents.upload permission.
    """
    comment = payload.comment if payload else None
    return approval_service.resubmit_review(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        user_id=current_membership.user_id,
        comment=comment,
        version_id=version_id,
    )


@router.post(
    "/organizations/{organization_id}/documents/{document_id}/publish",
    response_model=ApprovalDetailResponse,
)
def publish_document_version(
    organization_id: UUID,
    document_id: UUID,
    version_id: UUID | None = Query(default=None),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.manage")
    ),
    db: Session = Depends(get_db),
) -> ApprovalDetailResponse:
    """Publish an approved document version as official organizational knowledge.
    
    Requires documents.manage permission.
    """
    return approval_service.publish_document_version(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        user_id=current_membership.user_id,
        version_id=version_id,
    )
