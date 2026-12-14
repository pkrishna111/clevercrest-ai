"""Document Governance and Approval Service for CleverCrest AI (Module 9).

Enforces:
- Organization tenancy and security boundaries on all operations.
- Version-specific review tracking (exact DocumentVersion instance).
- State transitions:
    Draft -> Submitted -> Under Review -> Approved / Rejected / Revision Requested -> Published -> Indexed
- Separation of duties: requesters cannot approve their own submissions.
- Mandatory comments on rejection and revision requests.
- Immutable event logging in document_review_events.
- Critical retrieval eligibility boundary (unapproved/rejected versions cannot be retrieved).
"""

from datetime import datetime, timezone
import logging
from typing import Sequence
import uuid

from fastapi import HTTPException, status
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.collection import Collection
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.document_review import (
    DocumentReview,
    DocumentReviewEvent,
    ReviewDecision,
    ReviewStatus,
)
from app.models.user import User
from app.schemas.approval import (
    ApprovalDetailResponse,
    ApprovalHistoryEventResponse,
    ApprovalQueueItemResponse,
    ApprovalQueueListResponse,
)

logger = logging.getLogger(__name__)

# Minimum comment length required for rejections and revision requests
MIN_DECISION_COMMENT_LENGTH = 5


# ---------------------------------------------------------------------------
# Retrieval Eligibility Helper
# ---------------------------------------------------------------------------

def is_version_eligible_for_retrieval(version: DocumentVersion, doc: Document | None = None) -> bool:
    """Check whether a specific document version is eligible for AI/RAG retrieval.
    
    Critical Rule:
    Unapproved, pending, under review, rejected, or revision-requested documents
    MUST NOT be eligible for knowledge retrieval.
    Only versions with status 'approved', 'published', or 'indexed' belonging to an
    active (non-archived) document are eligible.
    If the document tracks active_knowledge_version_id or published_version_id, only
    that pointer's matching version is eligible.
    """
    parent_doc = doc if doc is not None else getattr(version, "document", None)
    if parent_doc is not None:
        if getattr(parent_doc, "status", None) == DocumentStatus.ARCHIVED:
            return False

        doc_approval = getattr(parent_doc, "approval_status", None)
        published_ver_id = getattr(parent_doc, "published_version_id", None)
        active_ver_id = getattr(parent_doc, "active_knowledge_version_id", None)
        ver_id = getattr(version, "id", None)

        # A document in draft/review/rejected status without published knowledge is ineligible
        if doc_approval is not None and doc_approval in (
            ReviewStatus.DRAFT.value,
            ReviewStatus.SUBMITTED.value,
            ReviewStatus.UNDER_REVIEW.value,
            ReviewStatus.REJECTED.value,
            ReviewStatus.REVISION_REQUESTED.value,
        ):
            if published_ver_id is None and active_ver_id is None:
                return False

        if active_ver_id is not None and ver_id is not None:
            if active_ver_id != ver_id:
                return False
        elif published_ver_id is not None and ver_id is not None:
            if published_ver_id != ver_id:
                return False

    approved_statuses = {
        ReviewStatus.APPROVED.value,
        ReviewStatus.PUBLISHED.value,
        ReviewStatus.INDEXED.value,
    }
    return getattr(version, "approval_status", None) in approved_statuses


# ---------------------------------------------------------------------------
# Internal Mapping Helpers
# ---------------------------------------------------------------------------

def _to_history_event_response(event: DocumentReviewEvent) -> ApprovalHistoryEventResponse:
    actor_name = "System"
    if event.actor:
        actor_name = f"{event.actor.first_name} {event.actor.last_name or ''}".strip() or "User"

    action_display = event.action.replace("_", " ").capitalize()
    if event.action == "submitted":
        action_display = "Submitted for approval"
    elif event.action == "under_review":
        action_display = "Placed under review"
    elif event.action == "approved":
        action_display = "Approved"
    elif event.action == "rejected":
        action_display = "Rejected"
    elif event.action == "revision_requested":
        action_display = "Requested revisions"
    elif event.action == "resubmitted":
        action_display = "Resubmitted for approval"
    elif event.action == "published":
        action_display = "Published"

    return ApprovalHistoryEventResponse(
        id=event.id,
        action=action_display,
        actor_name=actor_name,
        occurred_at=event.created_at,
        comment=event.comment,
        from_status=event.from_status,
        to_status=event.to_status,
    )


def _to_queue_item_response(
    review: DocumentReview,
    doc: Document,
    ver: DocumentVersion,
    col: Collection | None,
    requester: User | None,
    reviewer: User | None,
    events: Sequence[DocumentReviewEvent],
) -> ApprovalQueueItemResponse:
    uploader_name = "Unknown"
    if ver.uploader:
        uploader_name = f"{ver.uploader.first_name} {ver.uploader.last_name or ''}".strip() or "User"
    elif requester:
        uploader_name = f"{requester.first_name} {requester.last_name or ''}".strip() or "User"

    reviewer_name = None
    if reviewer:
        reviewer_name = f"{reviewer.first_name} {reviewer.last_name or ''}".strip() or None

    history_responses = [_to_history_event_response(e) for e in events]

    return ApprovalQueueItemResponse(
        document_id=doc.id,
        document_name=doc.name,
        file_type=ver.file_type.upper(),
        version=f"v{ver.version_number}",
        version_id=ver.id,
        uploader_name=uploader_name,
        collection_id=doc.collection_id,
        collection_name=col.name if col else "Default Shelf",
        updated_at=doc.updated_at,
        submitted_at=review.submitted_at,
        uploaded_at=ver.created_at,
        status=review.status,
        reviewer_name=reviewer_name,
        requester_id=review.requester_id,
        approval_history=history_responses,
    )


def _to_approval_detail_response(
    review: DocumentReview,
    events: Sequence[DocumentReviewEvent],
) -> ApprovalDetailResponse:
    doc = review.document
    ver = review.version
    col = doc.collection if doc else None
    requester = review.requester
    reviewer = review.reviewer

    item = _to_queue_item_response(
        review=review,
        doc=doc,
        ver=ver,
        col=col,
        requester=requester,
        reviewer=reviewer,
        events=events,
    )

    current_review = {
        "id": str(review.id),
        "documentId": str(doc.id) if doc else None,
        "versionId": str(ver.id) if ver else None,
        "status": review.status,
        "decision": review.decision,
        "reviewerId": str(review.reviewer_id) if review.reviewer_id else None,
        "reviewerName": f"{reviewer.first_name} {reviewer.last_name or ''}".strip() if reviewer else None,
        "requesterId": str(review.requester_id) if review.requester_id else None,
        "requesterName": f"{requester.first_name} {requester.last_name or ''}".strip() if requester else None,
        "submissionComment": review.comment if review.status == ReviewStatus.SUBMITTED.value else None,
        "decisionComment": review.comment if review.status in (ReviewStatus.APPROVED.value, ReviewStatus.REJECTED.value, ReviewStatus.REVISION_REQUESTED.value) else None,
        "submittedAt": review.submitted_at.isoformat() if review.submitted_at else None,
        "decidedAt": review.decided_at.isoformat() if review.decided_at else None,
    }

    version_details = None
    if ver:
        version_details = {
            "id": str(ver.id),
            "versionNumber": ver.version_number,
            "fileName": ver.file_name,
            "fileSizeBytes": ver.file_size_bytes,
            "checksum": ver.checksum,
            "createdAt": ver.created_at.isoformat() if ver.created_at else None,
        }

    return ApprovalDetailResponse(
        item=item,
        review_id=review.id,
        requester_id=review.requester_id,
        reviewer_id=review.reviewer_id,
        status=review.status,
        decision=review.decision,
        comment=review.comment,
        current_review=current_review,
        version_details=version_details,
        generated_at=datetime.now(timezone.utc),
    )


# ---------------------------------------------------------------------------
# Public Approval Service Operations
# ---------------------------------------------------------------------------

def submit_document_for_review(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    user_id: uuid.UUID,
    version_id: uuid.UUID | None = None,
    comment: str | None = None,
) -> ApprovalDetailResponse:
    """Submit a document version for governance review.
    
    Locks the document row to prevent concurrent submission races.
    Validates version tenancy and transitions approval_status to 'submitted'.
    """
    doc = (
        db.query(Document)
        .filter(
            Document.id == document_id,
            Document.organization_id == organization_id,
        )
        .with_for_update()
        .first()
    )
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )

    if doc.status == DocumentStatus.ARCHIVED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot submit an archived document for review.",
        )

    # Resolve target version
    target_version_id = version_id or doc.current_version_id
    if not target_version_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Document has no versions to submit.",
        )

    version = (
        db.query(DocumentVersion)
        .filter(
            DocumentVersion.id == target_version_id,
            DocumentVersion.document_id == document_id,
        )
        .with_for_update()
        .first()
    )
    if not version:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Specified version does not belong to this document.",
        )

    if version.approval_status in (ReviewStatus.SUBMITTED.value, ReviewStatus.UNDER_REVIEW.value):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Version v{version.version_number} is already pending review ({version.approval_status}).",
        )

    if version.approval_status in (ReviewStatus.APPROVED.value, ReviewStatus.PUBLISHED.value):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Version v{version.version_number} is already approved.",
        )

    prev_status = version.approval_status

    # Check for existing review record for this version
    existing_review = (
        db.query(DocumentReview)
        .filter(
            DocumentReview.document_id == document_id,
            DocumentReview.version_id == version.id,
            DocumentReview.organization_id == organization_id,
        )
        .first()
    )

    now = datetime.now(timezone.utc)
    if existing_review:
        review = existing_review
        review.status = ReviewStatus.SUBMITTED.value
        review.requester_id = user_id
        review.reviewer_id = None
        review.decision = None
        review.comment = comment.strip() if comment else None
        review.submitted_at = now
        review.reviewed_at = None
        review.decided_at = None
        review.updated_at = now
    else:
        review = DocumentReview(
            id=uuid.uuid4(),
            organization_id=organization_id,
            document_id=doc.id,
            version_id=version.id,
            requester_id=user_id,
            reviewer_id=None,
            status=ReviewStatus.SUBMITTED.value,
            decision=None,
            comment=comment.strip() if comment else None,
            submitted_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(review)
        db.flush()

    # Update version and document approval_status
    version.approval_status = ReviewStatus.SUBMITTED.value
    if version.id == doc.current_version_id:
        doc.approval_status = ReviewStatus.SUBMITTED.value
        doc.updated_at = now

    # Record review audit event
    event = DocumentReviewEvent(
        id=uuid.uuid4(),
        review_id=review.id,
        organization_id=organization_id,
        document_id=doc.id,
        version_id=version.id,
        actor_id=user_id,
        action="submitted",
        from_status=prev_status,
        to_status=ReviewStatus.SUBMITTED.value,
        comment=comment.strip() if comment else "Document submitted for governance review",
        created_at=now,
    )
    db.add(event)

    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, user_id, fallback_name="User")
        sub_action = "document.review_resubmitted" if existing_review else "document.review_submitted"
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action=sub_action,
            resource_type="document",
            resource_id=str(doc.id),
            resource_name=doc.name,
            details=f"Submitted document '{doc.name}' (v{version.version_number}) for review.",
            outcome="submitted",
        )
    except Exception:
        pass

    db.commit()

    # Re-query with eager relationships
    refreshed_review = (
        db.query(DocumentReview)
        .options(
            joinedload(DocumentReview.document).joinedload(Document.collection),
            joinedload(DocumentReview.version).joinedload(DocumentVersion.uploader),
            joinedload(DocumentReview.requester),
            joinedload(DocumentReview.reviewer),
            joinedload(DocumentReview.events).joinedload(DocumentReviewEvent.actor),
        )
        .filter(DocumentReview.id == review.id)
        .one()
    )

    return _to_approval_detail_response(refreshed_review, refreshed_review.events)


def get_approval_queue(
    db: Session,
    organization_id: uuid.UUID,
    status_filter: str | None = None,
    collection_id: uuid.UUID | None = None,
    search: str | None = None,
    skip: int = 0,
    limit: int = 100,
) -> ApprovalQueueListResponse:
    """Retrieve documents in the organization's approval queue.
    
    By default, returns items awaiting review ('submitted', 'under_review').
    """
    query = (
        db.query(DocumentReview)
        .options(
            joinedload(DocumentReview.document).joinedload(Document.collection),
            joinedload(DocumentReview.version).joinedload(DocumentVersion.uploader),
            joinedload(DocumentReview.requester),
            joinedload(DocumentReview.reviewer),
            selectinload(DocumentReview.events).joinedload(DocumentReviewEvent.actor),
        )
        .filter(DocumentReview.organization_id == organization_id)
    )

    # Join Document once for filtering (archived exclusion, collection, and search)
    query = query.join(Document, DocumentReview.document_id == Document.id).filter(
        Document.status != DocumentStatus.ARCHIVED
    )

    if collection_id:
        query = query.filter(Document.collection_id == collection_id)

    if search:
        search_pattern = f"%{search.strip()}%"
        query = query.filter(Document.name.ilike(search_pattern))

    if status_filter:
        clean_filter = status_filter.lower().strip()
        if clean_filter == "all":
            pass  # Include all review records
        elif clean_filter in ("completed", "decided"):
            query = query.filter(
                DocumentReview.status.in_([
                    ReviewStatus.APPROVED.value,
                    ReviewStatus.REJECTED.value,
                    ReviewStatus.REVISION_REQUESTED.value,
                    ReviewStatus.PUBLISHED.value,
                ])
            )
        elif clean_filter in ("pending", "active"):
            query = query.filter(
                DocumentReview.status.in_([
                    ReviewStatus.SUBMITTED.value,
                    ReviewStatus.UNDER_REVIEW.value,
                ])
            )
        else:
            query = query.filter(DocumentReview.status == clean_filter)
    else:
        # Default queue view: items requiring action
        query = query.filter(
            DocumentReview.status.in_([
                ReviewStatus.SUBMITTED.value,
                ReviewStatus.UNDER_REVIEW.value,
            ])
        )

    total = query.count()
    reviews = query.order_by(desc(DocumentReview.submitted_at)).offset(skip).limit(limit).all()

    items = []
    for r in reviews:
        if r.document and r.version:
            items.append(
                _to_queue_item_response(
                    review=r,
                    doc=r.document,
                    ver=r.version,
                    col=r.document.collection if r.document else None,
                    requester=r.requester,
                    reviewer=r.reviewer,
                    events=r.events,
                )
            )

    return ApprovalQueueListResponse(
        items=items,
        total=total,
        generated_at=datetime.now(timezone.utc),
    )


def get_document_review_detail(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    version_id: uuid.UUID | None = None,
    current_user_id: uuid.UUID | None = None,
    can_review_or_manage: bool = True,
) -> ApprovalDetailResponse:
    """Retrieve the review record and full history for a document or specific version.
    
    Protects review comment confidentiality:
    - Reviewers and managers with can_review_or_manage can inspect review details.
    - Requesters (creators/submitters) can inspect review details and their feedback.
    - Unrelated members are denied access (403 Forbidden).
    """
    doc = (
        db.query(Document)
        .options(joinedload(Document.collection))
        .filter(
            Document.id == document_id,
            Document.organization_id == organization_id,
        )
        .first()
    )
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )

    query = (
        db.query(DocumentReview)
        .options(
            joinedload(DocumentReview.document).joinedload(Document.collection),
            joinedload(DocumentReview.version).joinedload(DocumentVersion.uploader),
            joinedload(DocumentReview.requester),
            joinedload(DocumentReview.reviewer),
            joinedload(DocumentReview.events).joinedload(DocumentReviewEvent.actor),
        )
        .filter(
            DocumentReview.organization_id == organization_id,
            DocumentReview.document_id == document_id,
        )
    )

    if version_id:
        query = query.filter(DocumentReview.version_id == version_id)
    else:
        # Latest review on document
        query = query.order_by(desc(DocumentReview.submitted_at))

    review = query.first()
    if not review:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No review record found for this document.",
        )

    # Confidentiality check: requester or authorized reviewer/manager only
    is_requester = (
        current_user_id is not None
        and (
            review.requester_id == current_user_id
            or (review.document and review.document.created_by_user_id == current_user_id)
            or (review.version and review.version.uploaded_by == current_user_id)
        )
    )

    if not can_review_or_manage and not is_requester:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to inspect review records for this document. Only the document requester or an authorized reviewer may access review details.",
        )

    return _to_approval_detail_response(review, review.events)


def claim_review(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    user_id: uuid.UUID,
    version_id: uuid.UUID | None = None,
) -> ApprovalDetailResponse:
    """Claim a submitted document to place it under review."""
    query = (
        db.query(DocumentReview)
        .filter(
            DocumentReview.organization_id == organization_id,
            DocumentReview.document_id == document_id,
        )
        .with_for_update()
    )
    if version_id:
        query = query.filter(DocumentReview.version_id == version_id)
    else:
        query = query.order_by(desc(DocumentReview.submitted_at))

    review = query.first()
    if not review:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Review record not found.",
        )

    if review.status not in (ReviewStatus.SUBMITTED.value, ReviewStatus.UNDER_REVIEW.value):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot claim review in '{review.status}' state.",
        )

    # Separation of duties: Requester cannot claim their own submission
    if review.requester_id == user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Separation of duties enforced: requesters cannot claim or review their own submissions. Another authorized reviewer must review.",
        )

    now = datetime.now(timezone.utc)
    prev_status = review.status
    review.status = ReviewStatus.UNDER_REVIEW.value
    review.reviewer_id = user_id
    review.reviewed_at = now
    review.updated_at = now

    # Update version and document
    version = db.get(DocumentVersion, review.version_id)
    if version:
        version.approval_status = ReviewStatus.UNDER_REVIEW.value
    doc = db.get(Document, review.document_id)
    if doc and doc.current_version_id == review.version_id:
        doc.approval_status = ReviewStatus.UNDER_REVIEW.value
        doc.updated_at = now

    event = DocumentReviewEvent(
        id=uuid.uuid4(),
        review_id=review.id,
        organization_id=organization_id,
        document_id=review.document_id,
        version_id=review.version_id,
        actor_id=user_id,
        action="under_review",
        from_status=prev_status,
        to_status=ReviewStatus.UNDER_REVIEW.value,
        comment="Review started by reviewer",
        created_at=now,
    )
    db.add(event)
    db.commit()

    return get_document_review_detail(db, organization_id, document_id, version_id=review.version_id)


def decide_review(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    user_id: uuid.UUID,
    action: str,
    comment: str | None = None,
    version_id: uuid.UUID | None = None,
) -> ApprovalDetailResponse:
    """Apply a governance decision ('approve', 'reject', 'request_revision', or 'claim').
    
    Enforces separation of duties: requesters cannot approve their own submissions.
    Enforces required comments on rejections and revision requests.
    """
    clean_action = action.lower().strip()
    if clean_action == "claim":
        return claim_review(db, organization_id, document_id, user_id, version_id)

    if clean_action not in ("approve", "reject", "request_revision"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid review decision action '{action}'. Allowed: approve, reject, request_revision, claim.",
        )

    query = (
        db.query(DocumentReview)
        .filter(
            DocumentReview.organization_id == organization_id,
            DocumentReview.document_id == document_id,
        )
        .with_for_update()
    )
    if version_id:
        query = query.filter(DocumentReview.version_id == version_id)
    else:
        query = query.order_by(desc(DocumentReview.submitted_at))

    review = query.first()
    if not review:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Review record not found.",
        )

    if review.status not in (ReviewStatus.SUBMITTED.value, ReviewStatus.UNDER_REVIEW.value):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot decide review in '{review.status}' state. Must be 'submitted' or 'under_review'.",
        )

    # 1. Separation of duties enforcement: Requester CANNOT review, approve, reject, or request revisions on their own submission
    if review.requester_id == user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Separation of duties enforced: requesters cannot review, approve, reject, or request revisions on their own submissions. Another authorized reviewer must decide.",
        )

    # 2. Mandatory comment enforcement for reject and request_revision
    trimmed_comment = comment.strip() if comment else ""
    if clean_action in ("reject", "request_revision"):
        if not trimmed_comment or len(trimmed_comment) < MIN_DECISION_COMMENT_LENGTH:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"A comment with at least {MIN_DECISION_COMMENT_LENGTH} characters explaining the rationale is required.",
            )

    now = datetime.now(timezone.utc)
    prev_status = review.status

    if clean_action == "approve":
        to_status = ReviewStatus.PUBLISHED.value
        decision_val = ReviewDecision.APPROVE.value
    elif clean_action == "reject":
        to_status = ReviewStatus.REJECTED.value
        decision_val = ReviewDecision.REJECT.value
    else:
        to_status = ReviewStatus.REVISION_REQUESTED.value
        decision_val = ReviewDecision.REQUEST_REVISION.value

    review.status = to_status
    review.decision = decision_val
    review.comment = trimmed_comment or None
    review.reviewer_id = user_id
    review.decided_at = now
    review.updated_at = now

    # Update version and document
    version = db.get(DocumentVersion, review.version_id)
    if version:
        version.approval_status = to_status

    doc = db.get(Document, review.document_id)
    if doc:
        if clean_action == "approve":
            doc.published_version_id = review.version_id
            doc.approval_status = ReviewStatus.PUBLISHED.value
            # If no active knowledge version was set yet (initial publication), set it;
            # if an active version already exists (e.g. v1), preserve it so it remains
            # the active knowledge version until future indexing activation promotes v2!
            if getattr(doc, "active_knowledge_version_id", None) is None:
                doc.active_knowledge_version_id = review.version_id
        elif doc.current_version_id == review.version_id:
            doc.approval_status = to_status
        doc.updated_at = now

    # Record event
    event = DocumentReviewEvent(
        id=uuid.uuid4(),
        review_id=review.id,
        organization_id=organization_id,
        document_id=review.document_id,
        version_id=review.version_id,
        actor_id=user_id,
        action="approve_and_publish" if clean_action == "approve" else clean_action,
        from_status=prev_status,
        to_status=to_status,
        comment=trimmed_comment or f"Decision: {clean_action}",
        created_at=now,
    )
    db.add(event)

    # Initialize persistent processing job upon approval
    proc_job = None
    if clean_action == "approve":
        from app.models.processing_job import ProcessingJob, ProcessingJobStatus, ProcessingStage
        existing_job = (
            db.query(ProcessingJob)
            .filter(ProcessingJob.document_version_id == review.version_id)
            .first()
        )
        if not existing_job:
            proc_job = ProcessingJob(
                id=uuid.uuid4(),
                organization_id=organization_id,
                document_id=review.document_id,
                document_version_id=review.version_id,
                status=ProcessingJobStatus.PENDING.value,
                current_stage=ProcessingStage.UPLOAD.value,
                retry_count=0,
                attempt_history=[],
                created_at=now,
                updated_at=now,
            )
            db.add(proc_job)
        else:
            proc_job = existing_job

    # Audit log and persistent notification
    try:
        from app.services.audit_service import record_audit_event
        from app.services.notification_service import create_notification
        reviewer = db.get(User, user_id)
        actor_name = f"{reviewer.first_name} {reviewer.last_name or ''}".strip() if reviewer else "Reviewer"
        doc_name = doc.name if doc else "Document"

        if clean_action == "approve":
            from app.services.audit_service import resolve_actor
            actor_id, resolved_actor_name = resolve_actor(db, user_id, fallback_name="Reviewer")
            record_audit_event(
                db=db,
                organization_id=organization_id,
                actor_user_id=actor_id,
                actor_name=resolved_actor_name,
                action="document.approved",
                resource_type="document",
                resource_id=str(doc.id) if doc else None,
                resource_name=doc_name,
                details=f"Approved and published document '{doc_name}'.",
                outcome="approved",
            )
            create_notification(
                db=db,
                organization_id=organization_id,
                user_id=review.requester_id,
                type="approval",
                tone="positive",
                title="Document Approved",
                message=f"Document '{doc_name}' was approved and published as organizational knowledge.",
            )
        elif clean_action == "reject":
            from app.services.audit_service import resolve_actor
            actor_id, resolved_actor_name = resolve_actor(db, user_id, fallback_name="Reviewer")
            record_audit_event(
                db=db,
                organization_id=organization_id,
                actor_user_id=actor_id,
                actor_name=resolved_actor_name,
                action="document.rejected",
                resource_type="document",
                resource_id=str(doc.id) if doc else None,
                resource_name=doc_name,
                details=f"Rejected document '{doc_name}'." + (f" Reason: {trimmed_comment}" if trimmed_comment else ""),
                outcome="rejected",
            )
            create_notification(
                db=db,
                organization_id=organization_id,
                user_id=review.requester_id,
                type="approval",
                tone="negative",
                title="Document Rejected",
                message=f"Document '{doc_name}' was rejected." + (f" Reason: {trimmed_comment}" if trimmed_comment else ""),
            )
    except Exception as notif_err:
        logger.error("Failed to emit audit/notification on decision: %s", notif_err)

    db.commit()

    # Dispatch processing pipeline to background worker after approval transaction commits
    if clean_action == "approve" and proc_job is not None:
        try:
            from app.services import processing_service
            processing_service.dispatch_processing_job(
                organization_id=organization_id,
                job_id=proc_job.id,
            )
        except Exception as proc_err:
            logger.error("Automatic post-publication processing dispatch failed: %s", proc_err)

    return get_document_review_detail(db, organization_id, document_id, version_id=review.version_id)


def resubmit_review(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    user_id: uuid.UUID,
    comment: str | None = None,
    version_id: uuid.UUID | None = None,
) -> ApprovalDetailResponse:
    """Resubmit a version that received a revision request."""
    query = (
        db.query(DocumentReview)
        .filter(
            DocumentReview.organization_id == organization_id,
            DocumentReview.document_id == document_id,
        )
        .with_for_update()
    )
    if version_id:
        query = query.filter(DocumentReview.version_id == version_id)
    else:
        query = query.order_by(desc(DocumentReview.submitted_at))

    review = query.first()
    if not review:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Review record not found.",
        )

    # Ownership check: Only original submission requester may resubmit revisions.
    # Organization administrators do not bypass this ownership rule.
    if review.requester_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Separation of ownership enforced: only the original submission requester may resubmit revisions for this document.",
        )

    if review.status != ReviewStatus.REVISION_REQUESTED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot resubmit review in '{review.status}' state. Only 'revision_requested' can be resubmitted.",
        )

    now = datetime.now(timezone.utc)
    prev_status = review.status

    review.status = ReviewStatus.SUBMITTED.value
    review.decision = None
    review.comment = comment.strip() if comment else "Resubmitted with revisions"
    review.requester_id = user_id
    review.reviewer_id = None
    review.reviewed_at = None
    review.decided_at = None
    review.submitted_at = now
    review.updated_at = now

    version = db.get(DocumentVersion, review.version_id)
    if version:
        version.approval_status = ReviewStatus.SUBMITTED.value

    doc = db.get(Document, review.document_id)
    if doc and doc.current_version_id == review.version_id:
        doc.approval_status = ReviewStatus.SUBMITTED.value
        doc.updated_at = now

    event = DocumentReviewEvent(
        id=uuid.uuid4(),
        review_id=review.id,
        organization_id=organization_id,
        document_id=review.document_id,
        version_id=review.version_id,
        actor_id=user_id,
        action="resubmitted",
        from_status=prev_status,
        to_status=ReviewStatus.SUBMITTED.value,
        comment=comment.strip() if comment else "Resubmitted after addressing revision requests",
        created_at=now,
    )
    db.add(event)
    db.commit()

    return get_document_review_detail(db, organization_id, document_id, version_id=review.version_id)


def publish_document_version(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    user_id: uuid.UUID,
    version_id: uuid.UUID | None = None,
) -> ApprovalDetailResponse:
    """Publish an approved document version as official organizational knowledge."""
    query = (
        db.query(DocumentReview)
        .filter(
            DocumentReview.organization_id == organization_id,
            DocumentReview.document_id == document_id,
        )
        .with_for_update()
    )
    if version_id:
        query = query.filter(DocumentReview.version_id == version_id)
    else:
        query = query.order_by(desc(DocumentReview.submitted_at))

    review = query.first()
    if not review:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Review record not found.",
        )

    if review.status == ReviewStatus.PUBLISHED.value:
        return get_document_review_detail(
            db=db,
            organization_id=organization_id,
            document_id=document_id,
            version_id=version_id,
            current_user_id=user_id,
            can_review_or_manage=True,
        )

    if review.status != ReviewStatus.APPROVED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot publish document version in '{review.status}' state. Must be 'approved'.",
        )

    now = datetime.now(timezone.utc)
    prev_status = review.status

    review.status = ReviewStatus.PUBLISHED.value
    review.updated_at = now

    version = db.get(DocumentVersion, review.version_id)
    if version:
        version.approval_status = ReviewStatus.PUBLISHED.value

    doc = db.get(Document, review.document_id)
    if doc:
        doc.published_version_id = review.version_id
        doc.approval_status = ReviewStatus.PUBLISHED.value
        if getattr(doc, "active_knowledge_version_id", None) is None:
            doc.active_knowledge_version_id = review.version_id
        doc.updated_at = now

    event = DocumentReviewEvent(
        id=uuid.uuid4(),
        review_id=review.id,
        organization_id=organization_id,
        document_id=review.document_id,
        version_id=review.version_id,
        actor_id=user_id,
        action="published",
        from_status=prev_status,
        to_status=ReviewStatus.PUBLISHED.value,
        comment="Published as official organizational knowledge",
        created_at=now,
    )
    db.add(event)

    from app.models.processing_job import ProcessingJob, ProcessingJobStatus, ProcessingStage
    proc_job = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.document_version_id == review.version_id)
        .first()
    )
    if not proc_job:
        proc_job = ProcessingJob(
            id=uuid.uuid4(),
            organization_id=organization_id,
            document_id=review.document_id,
            document_version_id=review.version_id,
            status=ProcessingJobStatus.PENDING.value,
            current_stage=ProcessingStage.UPLOAD.value,
            retry_count=0,
            attempt_history=[],
            created_at=now,
            updated_at=now,
        )
        db.add(proc_job)

    db.commit()

    if proc_job is not None:
        try:
            from app.services import processing_service
            processing_service.dispatch_processing_job(
                organization_id=organization_id,
                job_id=proc_job.id,
            )
        except Exception as proc_err:
            logger.error("Post-publish processing dispatch failed: %s", proc_err)

    return get_document_review_detail(db, organization_id, document_id, version_id=review.version_id)
