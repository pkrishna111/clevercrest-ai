"""Dashboard data aggregation service."""

from datetime import datetime, timezone
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.api.dependencies import get_membership_permission_names
from app.models.audit_log import AuditLog
from app.models.collection import Collection, CollectionStatus
from app.models.conversation import Conversation
from app.models.department import Department, DepartmentMembership, DepartmentStatus
from app.models.document import Document, DocumentStatus
from app.models.document_review import DocumentReview, ReviewStatus
from app.models.organization import Organization
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole
from app.models.processing_job import ProcessingJob, ProcessingJobStatus
from app.models.user import User, UserStatus
from app.schemas.dashboard import (
    DashboardActivityItem,
    DashboardMetric,
    DashboardMetricLink,
    DashboardOperationalItem,
    DashboardOverview,
)
from app.services import collection_service, members_service


def _count_visible_members(
    db: Session,
    organization_id: uuid.UUID,
    membership: OrganizationMembership,
    can_view_all: bool,
) -> int:
    """Count members visible to the caller without fetching full rows."""
    if can_view_all:
        return int(
            db.scalar(
                select(func.count(OrganizationMembership.id))
                .join(User, User.id == OrganizationMembership.user_id)
                .where(
                    OrganizationMembership.organization_id == organization_id,
                    OrganizationMembership.status == OrganizationMembershipStatus.ACTIVE,
                    User.status == UserStatus.ACTIVE,
                )
            )
            or 0
        )

    caller_dept_ids = list(
        db.scalars(
            select(DepartmentMembership.department_id)
            .join(Department, Department.id == DepartmentMembership.department_id)
            .where(
                DepartmentMembership.organization_membership_id == membership.id,
                Department.organization_id == organization_id,
                Department.status == DepartmentStatus.ACTIVE,
            )
        ).all()
    )

    leadership_cond = or_(
        OrganizationRole.name.in_(("owner", "admin")),
        OrganizationMembership.role.in_(
            (OrganizationMembershipRole.OWNER, OrganizationMembershipRole.ADMIN)
        ),
    )

    if caller_dept_ids:
        colleague_subq = (
            select(DepartmentMembership.organization_membership_id)
            .join(Department, Department.id == DepartmentMembership.department_id)
            .where(
                DepartmentMembership.department_id.in_(caller_dept_ids),
                Department.organization_id == organization_id,
                Department.status == DepartmentStatus.ACTIVE,
            )
        )
        visible_cond = or_(
            OrganizationMembership.id == membership.id,
            leadership_cond,
            OrganizationMembership.id.in_(colleague_subq),
        )
    else:
        visible_cond = or_(
            OrganizationMembership.id == membership.id,
            leadership_cond,
        )

    return int(
        db.scalar(
            select(func.count(OrganizationMembership.id))
            .join(User, User.id == OrganizationMembership.user_id)
            .join(
                OrganizationRole,
                OrganizationRole.id == OrganizationMembership.organization_role_id,
            )
            .where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.status == OrganizationMembershipStatus.ACTIVE,
                User.status == UserStatus.ACTIVE,
                visible_cond,
            )
        )
        or 0
    )


def get_dashboard_overview(
    db: Session,
    *,
    organization_id: uuid.UUID,
    membership: OrganizationMembership,
) -> DashboardOverview:
    """Aggregate permission-scoped database metrics and activity for the dashboard."""
    now_iso = datetime.now(timezone.utc).isoformat()

    org = db.get(Organization, organization_id)
    user = db.get(User, membership.user_id)
    greeting_name = user.first_name if user else "Member"
    organization_name = org.name if org else "Organization"

    # Effective permissions (resolved once with system-role fallback parity)
    effective_permissions = get_membership_permission_names(db, membership)
    can_view_members = "members.view" in effective_permissions
    can_view_collections = "collections.view" in effective_permissions
    can_manage_collections = (
        "collections.manage" in effective_permissions
        or "organization.manage" in effective_permissions
    )
    can_view_documents = "documents.view" in effective_permissions
    can_manage_documents = (
        "documents.manage" in effective_permissions
        or "organization.manage" in effective_permissions
    )
    can_review_documents = bool(
        {"documents.review", "documents.approve", "documents.manage"} & effective_permissions
    )
    can_view_processing = bool(
        {"processing.view", "processing.manage"} & effective_permissions
    )
    can_view_audit_logs = "audit_logs.view" in effective_permissions

    # 1. Permission- and Scope-Restricted Counts
    metrics: list[DashboardMetric] = []
    accessible_collection_ids: set[uuid.UUID] | None = None

    def _get_accessible_collections() -> set[uuid.UUID]:
        nonlocal accessible_collection_ids
        if accessible_collection_ids is None:
            accessible_collection_ids = collection_service.get_accessible_collection_ids(
                db, membership
            )
        return accessible_collection_ids

    if can_view_members:
        can_view_all_members = members_service.is_organization_admin_or_owner(
            db, organization_id, membership
        )
        members_count = _count_visible_members(
            db, organization_id, membership, can_view_all_members
        )
        metrics.append(
            DashboardMetric(
                id="members",
                eyebrow="Organization",
                cardIndex="01",
                label="Members" if can_view_all_members else "Visible colleagues",
                value=members_count,
                summary=(
                    "Active members with access to organizational knowledge."
                    if can_view_all_members
                    else "Department colleagues and leadership visible to you."
                ),
                link=DashboardMetricLink(
                    label="Manage members" if can_view_all_members else "View directory",
                    routePath="/app/members",
                ),
            )
        )

    if can_view_collections:
        if can_manage_collections:
            collections_count = int(
                db.scalar(
                    select(func.count())
                    .select_from(Collection)
                    .where(
                        Collection.organization_id == organization_id,
                        Collection.status == CollectionStatus.ACTIVE,
                    )
                )
                or 0
            )
        else:
            collections_count = len(_get_accessible_collections())

        metrics.append(
            DashboardMetric(
                id="collections",
                eyebrow="Knowledge",
                cardIndex="02",
                label="Collections" if can_manage_collections else "Accessible collections",
                value=collections_count,
                summary=(
                    "Knowledge shelves organizing approved documents."
                    if can_manage_collections
                    else "Knowledge shelves accessible to you."
                ),
                link=DashboardMetricLink(
                    label="Browse collections",
                    routePath="/app/collections",
                ),
            )
        )

    if can_view_documents:
        if can_manage_documents:
            documents_count = int(
                db.scalar(
                    select(func.count())
                    .select_from(Document)
                    .join(Collection, Collection.id == Document.collection_id)
                    .where(
                        Document.organization_id == organization_id,
                        Document.status == DocumentStatus.ACTIVE,
                        Collection.organization_id == organization_id,
                        Collection.status == CollectionStatus.ACTIVE,
                    )
                )
                or 0
            )
        else:
            scoped_collection_ids = _get_accessible_collections()
            if not scoped_collection_ids:
                documents_count = 0
            else:
                documents_count = int(
                    db.scalar(
                        select(func.count())
                        .select_from(Document)
                        .where(
                            Document.organization_id == organization_id,
                            Document.status == DocumentStatus.ACTIVE,
                            Document.collection_id.in_(scoped_collection_ids),
                            or_(
                                Document.approval_status == "published",
                                Document.published_version_id.isnot(None),
                                Document.active_knowledge_version_id.isnot(None),
                            ),
                        )
                    )
                    or 0
                )

        metrics.append(
            DashboardMetric(
                id="documents",
                eyebrow="Knowledge",
                cardIndex="03",
                label="Documents" if can_manage_documents else "Accessible documents",
                value=documents_count,
                summary=(
                    "Controlled knowledge assets with version and approval history."
                    if can_manage_documents
                    else "Published documents available in your accessible collections."
                ),
                link=DashboardMetricLink(
                    label="View documents",
                    routePath="/app/documents",
                ),
            )
        )

    if can_review_documents:
        pending_approvals_count = int(
            db.scalar(
                select(func.count())
                .select_from(DocumentReview)
                .join(Document, DocumentReview.document_id == Document.id)
                .where(
                    DocumentReview.organization_id == organization_id,
                    Document.status != DocumentStatus.ARCHIVED,
                    DocumentReview.status.in_(
                        [ReviewStatus.SUBMITTED, ReviewStatus.UNDER_REVIEW]
                    ),
                )
            )
            or 0
        )
        metrics.append(
            DashboardMetric(
                id="pending_approvals",
                eyebrow="Operations",
                cardIndex="04",
                label="Pending approvals",
                value=pending_approvals_count,
                summary="Documents awaiting review before becoming knowledge.",
                link=DashboardMetricLink(
                    label="Open approval queue",
                    routePath="/app/approval-queue",
                ),
            )
        )

    if can_view_processing:
        processing_jobs_count = int(
            db.scalar(
                select(func.count())
                .select_from(ProcessingJob)
                .where(
                    ProcessingJob.organization_id == organization_id,
                    ProcessingJob.status.in_(
                        [
                            ProcessingJobStatus.PENDING.value,
                            ProcessingJobStatus.PROCESSING.value,
                            ProcessingJobStatus.OCR.value,
                            ProcessingJobStatus.CHUNKING.value,
                            ProcessingJobStatus.EMBEDDING.value,
                            ProcessingJobStatus.RETRY.value,
                        ]
                    ),
                )
            )
            or 0
        )
        metrics.append(
            DashboardMetric(
                id="processing_jobs",
                eyebrow="Operations",
                cardIndex="05",
                label="Processing jobs",
                value=processing_jobs_count,
                summary="Active ingestion, extraction, chunking, and indexing runs.",
                link=DashboardMetricLink(
                    label="Inspect jobs",
                    routePath="/app/processing-jobs",
                ),
            )
        )

    if can_view_documents:
        # AI conversations are strictly private to their owner across all roles.
        conversations_count = int(
            db.scalar(
                select(func.count())
                .select_from(Conversation)
                .where(
                    Conversation.organization_id == organization_id,
                    Conversation.user_id == membership.user_id,
                )
            )
            or 0
        )
        metrics.append(
            DashboardMetric(
                id="ai_conversations",
                eyebrow="Intelligence",
                cardIndex="06",
                label="My AI conversations",
                value=conversations_count,
                summary="Your private questions asked against approved knowledge.",
                link=DashboardMetricLink(
                    label="Ask CleverCrest",
                    routePath="/app/ai-assistant",
                ),
            )
        )

    # 2. Recent Activity from Audit Logs (requires audit_logs.view)
    recent_activity: list[DashboardActivityItem] = []
    if can_view_audit_logs:
        audit_rows = list(
            db.scalars(
                select(AuditLog)
                .where(AuditLog.organization_id == organization_id)
                .order_by(AuditLog.created_at.desc())
                .limit(10)
            ).all()
        )
        for log in audit_rows:
            act_status = (
                "approved"
                if "approved" in log.action
                else ("rejected" if "rejected" in log.action else None)
            )
            created_iso = (
                log.created_at.isoformat() if getattr(log, "created_at", None) else now_iso
            )
            recent_activity.append(
                DashboardActivityItem(
                    id=str(log.id),
                    timestamp=created_iso,
                    actorName=log.actor_name,
                    action=log.action,
                    targetLabel=log.details or log.resource_type,
                    status=act_status,
                    route=None,
                )
            )

    # 3. Pending Approvals (requires documents.review, documents.approve, or documents.manage)
    pending_items: list[DashboardOperationalItem] = []
    if can_review_documents:
        pending_reviews = list(
            db.scalars(
                select(DocumentReview)
                .options(joinedload(DocumentReview.document))
                .join(Document, DocumentReview.document_id == Document.id)
                .where(
                    DocumentReview.organization_id == organization_id,
                    Document.status != DocumentStatus.ARCHIVED,
                    DocumentReview.status.in_(
                        [ReviewStatus.SUBMITTED, ReviewStatus.UNDER_REVIEW]
                    ),
                )
                .order_by(DocumentReview.submitted_at.desc(), DocumentReview.created_at.desc())
                .limit(5)
            ).all()
        )
        for r in pending_reviews:
            doc_name = r.document.name if r.document else "Document"
            created_time = getattr(r, "created_at", None)
            meta_str = (
                f"Submitted {created_time.strftime('%Y-%m-%d')}"
                if created_time
                else "Pending review"
            )
            pending_items.append(
                DashboardOperationalItem(
                    id=str(r.id),
                    kind="approval",
                    title=doc_name,
                    metadata=meta_str,
                    status="pending",
                )
            )

    # 4. Processing Jobs Summary (requires processing.view or processing.manage)
    job_items: list[DashboardOperationalItem] = []
    if can_view_processing:
        recent_jobs = list(
            db.scalars(
                select(ProcessingJob)
                .where(ProcessingJob.organization_id == organization_id)
                .order_by(ProcessingJob.created_at.desc())
                .limit(5)
            ).all()
        )
        for j in recent_jobs:
            raw_status = str(getattr(j, "status", "") or "").lower()
            if raw_status in (
                ProcessingJobStatus.PENDING.value,
                ProcessingJobStatus.PROCESSING.value,
                ProcessingJobStatus.OCR.value,
                ProcessingJobStatus.CHUNKING.value,
                ProcessingJobStatus.EMBEDDING.value,
                ProcessingJobStatus.RETRY.value,
            ):
                job_status = "processing"
            elif raw_status == ProcessingJobStatus.COMPLETED.value:
                job_status = "approved"
            elif raw_status == ProcessingJobStatus.FAILED.value:
                job_status = "failed"
            else:
                job_status = "processing"

            raw_stage = getattr(j, "current_stage", None)
            if raw_stage:
                stage_str = str(raw_stage).replace("_", " ").strip().capitalize()
                stage_title = f"{stage_str} Job"
            else:
                stage_title = "Processing Job"

            timestamp = getattr(j, "updated_at", None) or getattr(j, "created_at", None)
            if timestamp:
                meta_str = f"Updated {timestamp.strftime('%Y-%m-%d %H:%M')}"
            else:
                meta_str = "Processing"

            job_items.append(
                DashboardOperationalItem(
                    id=str(j.id),
                    kind="job",
                    title=stage_title,
                    metadata=meta_str,
                    status=job_status,
                )
            )

    return DashboardOverview(
        greetingName=greeting_name,
        organizationName=organization_name,
        metrics=metrics,
        recentActivity=recent_activity,
        pendingApprovals=pending_items,
        processingSummary=job_items,
        generatedAt=now_iso,
    )
