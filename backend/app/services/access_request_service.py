"""Access request domain service for collection-level user access."""

from datetime import datetime, timezone
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models.access_request import AccessRequest, AccessRequestStatus
from app.models.collection import Collection, CollectionStatus
from app.models.department import Department, DepartmentMembership, DepartmentStatus
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services import collection_service
from app.services.audit_service import record_audit_event, resolve_actor
from app.services.notification_service import create_notification


class AccessRequestError(Exception):
    """Base exception for access request errors."""


class AccessRequestNotFoundError(AccessRequestError):
    """Raised when an access request is not found."""


class AccessRequestConflictError(AccessRequestError):
    """Raised when an access request conflict occurs."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def create_access_request(
    db: Session,
    *,
    organization_id: uuid.UUID,
    membership: OrganizationMembership,
    collection_id: uuid.UUID,
    department_id: uuid.UUID | None = None,
    reason: str,
) -> AccessRequest:
    """Submit a new collection access request for an individual user."""
    collection = db.scalar(
        select(Collection)
        .options(joinedload(Collection.department))
        .where(
            Collection.id == collection_id,
            Collection.organization_id == organization_id,
            Collection.status == CollectionStatus.ACTIVE,
        )
    )
    if collection is None:
        raise AccessRequestNotFoundError("Collection not found or inactive.")

    # Check if the member already has access to this collection
    if collection_service.is_collection_accessible(db, membership, collection.id):
        raise AccessRequestConflictError(
            "You already have access to this collection."
        )

    # Determine department context and validate if specified
    target_dept_id = department_id
    if target_dept_id is not None:
        target_dept = db.scalar(
            select(Department).where(
                Department.id == target_dept_id,
                Department.organization_id == organization_id,
            )
        )
        if target_dept is None:
            raise AccessRequestNotFoundError("Selected department not found.")
        if target_dept.status != DepartmentStatus.ACTIVE:
            raise AccessRequestConflictError("Selected department is inactive.")
        if collection.department_id is not None and collection.department_id != target_dept_id:
            raise AccessRequestConflictError("Collection does not belong to the selected department.")
        if collection.department_id is None:
            raise AccessRequestConflictError("Selected collection is organization-wide, not department-specific.")
    else:
        primary_dept = db.scalar(
            select(Department)
            .join(
                DepartmentMembership,
                DepartmentMembership.department_id == Department.id,
            )
            .where(
                DepartmentMembership.organization_membership_id == membership.id,
                Department.organization_id == organization_id,
            )
            .order_by(
                DepartmentMembership.is_primary.desc(),
                DepartmentMembership.created_at.asc(),
            )
        )
        if primary_dept is not None:
            target_dept_id = primary_dept.id
        elif collection.department_id is not None:
            target_dept_id = collection.department_id

    # Check if there is already a pending request from this user
    pending = db.scalar(
        select(AccessRequest).where(
            AccessRequest.collection_id == collection.id,
            AccessRequest.organization_id == organization_id,
            AccessRequest.requester_user_id == membership.user_id,
            AccessRequest.status == AccessRequestStatus.PENDING.value,
        )
    )
    if pending is not None:
        raise AccessRequestConflictError(
            "You already have a pending access request for this collection."
        )

    req = AccessRequest(
        organization_id=organization_id,
        collection_id=collection.id,
        department_id=target_dept_id,
        requester_user_id=membership.user_id,
        reason=reason.strip(),
        status=AccessRequestStatus.PENDING.value,
    )
    db.add(req)
    db.flush()

    actor_id, actor_name = resolve_actor(db, membership.user_id, fallback_name="Member")

    record_audit_event(
        db=db,
        organization_id=organization_id,
        actor_user_id=actor_id,
        actor_name=actor_name,
        action="access_request.created",
        resource_type="access_request",
        resource_id=str(req.id),
        resource_name=collection.name,
        details=f"User '{actor_name}' submitted access request for collection '{collection.name}'.",
        outcome="submitted",
    )

    create_notification(
        db=db,
        organization_id=organization_id,
        user_id=membership.user_id,
        type="access",
        tone="neutral",
        title="Access Request Submitted",
        message=f"Your request to access collection '{collection.name}' has been submitted.",
    )

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(req)
    return req


def _apply_access_request_filters(
    query,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID | None = None,
    status_filter: str | None = None,
    department_id: uuid.UUID | None = None,
    search: str | None = None,
):
    query = query.where(AccessRequest.organization_id == organization_id)

    if user_id is not None:
        query = query.where(AccessRequest.requester_user_id == user_id)

    if department_id is not None:
        query = query.where(
            (AccessRequest.department_id == department_id)
            | (
                AccessRequest.collection_id.in_(
                    select(Collection.id).where(Collection.department_id == department_id)
                )
            )
        )

    if status_filter:
        query = query.where(AccessRequest.status == status_filter)

    if search and search.strip():
        search_pattern = f"%{search.strip()}%"
        query = query.outerjoin(Collection, AccessRequest.collection_id == Collection.id).where(
            (Collection.name.ilike(search_pattern))
            | (AccessRequest.reason.ilike(search_pattern))
        )

    return query


def list_access_requests(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID | None = None,
    status_filter: str | None = None,
    department_id: uuid.UUID | None = None,
    search: str | None = None,
    skip: int = 0,
    limit: int | None = None,
) -> list[AccessRequest]:
    """List access requests in the organization."""
    query = select(AccessRequest).options(
        joinedload(AccessRequest.collection).joinedload(Collection.department),
        joinedload(AccessRequest.department),
        joinedload(AccessRequest.requester),
        joinedload(AccessRequest.reviewer),
    )
    query = _apply_access_request_filters(
        query,
        organization_id=organization_id,
        user_id=user_id,
        status_filter=status_filter,
        department_id=department_id,
        search=search,
    )

    query = query.order_by(AccessRequest.created_at.desc())
    if skip > 0:
        query = query.offset(skip)
    if limit is not None and limit > 0:
        query = query.limit(limit)

    return list(db.scalars(query).all())


def count_access_requests(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID | None = None,
    status_filter: str | None = None,
    department_id: uuid.UUID | None = None,
    search: str | None = None,
) -> int:
    """Count matching access requests in the organization without pagination."""
    query = _apply_access_request_filters(
        select(func.count(AccessRequest.id)),
        organization_id=organization_id,
        user_id=user_id,
        status_filter=status_filter,
        department_id=department_id,
        search=search,
    )
    return int(db.scalar(query) or 0)


def review_access_request(
    db: Session,
    *,
    organization_id: uuid.UUID,
    request_id: uuid.UUID,
    reviewer_membership: OrganizationMembership,
    decision: str,
    review_comment: str | None = None,
) -> AccessRequest:
    """Review (approve, reject, or revoke) an access request.
    
    Approval grants access strictly to the individual requester user without
    leaking department-wide access. Revocation immediately removes access.
    Self-approval is forbidden.
    """
    req = db.scalar(
        select(AccessRequest)
        .options(
            joinedload(AccessRequest.collection).joinedload(Collection.department),
            joinedload(AccessRequest.department),
            joinedload(AccessRequest.requester),
        )
        .where(
            AccessRequest.id == request_id,
            AccessRequest.organization_id == organization_id,
        )
    )
    if req is None:
        raise AccessRequestNotFoundError("Access request not found.")

    # Prevent self-approval / self-review
    if reviewer_membership.user_id == req.requester_user_id:
        raise AccessRequestConflictError(
            "You cannot review your own access request."
        )

    actor_id, reviewer_name = resolve_actor(db, reviewer_membership.user_id, fallback_name="Manager")

    collection_name = req.collection.name if req.collection else "Collection"
    requester_name = (
        f"{req.requester.first_name} {req.requester.last_name or ''}".strip()
        if req.requester
        else "Member"
    )

    if decision == "approved":
        if req.status != AccessRequestStatus.PENDING.value:
            raise AccessRequestConflictError("Only pending access requests can be approved.")

        req.status = AccessRequestStatus.APPROVED.value
        req.reviewed_by_user_id = reviewer_membership.user_id
        req.review_comment = review_comment
        req.reviewed_at = _utc_now()

        create_notification(
            db=db,
            organization_id=organization_id,
            user_id=req.requester_user_id,
            type="access",
            tone="positive",
            title="Access Request Approved",
            message=f"Your access request for collection '{collection_name}' has been approved."
            + (f" Note: {review_comment}" if review_comment else ""),
        )

        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=reviewer_name,
            action="access_request.approved",
            resource_type="access_request",
            resource_id=str(req.id),
            resource_name=collection_name,
            details=f"Approved access to collection '{collection_name}' for user '{requester_name}'.",
            outcome="approved",
        )
    elif decision == "rejected":
        if req.status != AccessRequestStatus.PENDING.value:
            raise AccessRequestConflictError("Only pending access requests can be rejected.")

        req.status = AccessRequestStatus.REJECTED.value
        req.reviewed_by_user_id = reviewer_membership.user_id
        req.review_comment = review_comment
        req.reviewed_at = _utc_now()

        create_notification(
            db=db,
            organization_id=organization_id,
            user_id=req.requester_user_id,
            type="access",
            tone="negative",
            title="Access Request Rejected",
            message=f"Your access request for collection '{collection_name}' was rejected."
            + (f" Reason: {review_comment}" if review_comment else ""),
        )

        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=reviewer_name,
            action="access_request.rejected",
            resource_type="access_request",
            resource_id=str(req.id),
            resource_name=collection_name,
            details=f"Rejected access request for collection '{collection_name}' for user '{requester_name}'."
            + (f" Reason: {review_comment}" if review_comment else ""),
            outcome="rejected",
        )
    elif decision == "revoked":
        if req.status != AccessRequestStatus.APPROVED.value:
            raise AccessRequestConflictError("Only approved access requests can be revoked.")

        req.status = AccessRequestStatus.REVOKED.value
        req.reviewed_by_user_id = reviewer_membership.user_id
        req.review_comment = review_comment
        req.reviewed_at = _utc_now()

        create_notification(
            db=db,
            organization_id=organization_id,
            user_id=req.requester_user_id,
            type="access",
            tone="negative",
            title="Access Grant Revoked",
            message=f"Your access grant for collection '{collection_name}' has been revoked."
            + (f" Reason: {review_comment}" if review_comment else ""),
        )

        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=reviewer_name,
            action="access_request.revoked",
            resource_type="access_request",
            resource_id=str(req.id),
            resource_name=collection_name,
            details=f"Revoked access to collection '{collection_name}' for user '{requester_name}'."
            + (f" Reason: {review_comment}" if review_comment else ""),
            outcome="revoked",
        )
    else:
        raise AccessRequestError(f"Invalid review decision: {decision}")

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(req)
    return req


def revoke_access_request(
    db: Session,
    *,
    organization_id: uuid.UUID,
    request_id: uuid.UUID,
    reviewer_membership: OrganizationMembership,
    review_comment: str | None = None,
) -> AccessRequest:
    """Revoke an approved collection access request."""
    return review_access_request(
        db=db,
        organization_id=organization_id,
        request_id=request_id,
        reviewer_membership=reviewer_membership,
        decision="revoked",
        review_comment=review_comment,
    )


def get_requestable_departments(
    db: Session,
    *,
    organization_id: uuid.UUID,
    membership: OrganizationMembership,
) -> list[dict]:
    """Return all departments in the organization with count of requestable collections, plus organization-wide."""
    accessible_ids = collection_service.get_accessible_collection_ids(db, membership)

    pending_col_ids = set(
        db.scalars(
            select(AccessRequest.collection_id).where(
                AccessRequest.organization_id == organization_id,
                AccessRequest.requester_user_id == membership.user_id,
                AccessRequest.status == AccessRequestStatus.PENDING.value,
            )
        ).all()
    )

    all_active_collections = list(
        db.scalars(
            select(Collection).where(
                Collection.organization_id == organization_id,
                Collection.status == CollectionStatus.ACTIVE,
            )
        ).all()
    )

    eligible_collections = [
        c for c in all_active_collections
        if c.id not in accessible_ids and c.id not in pending_col_ids
    ]

    active_departments = list(
        db.scalars(
            select(Department)
            .where(
                Department.organization_id == organization_id,
                Department.status == DepartmentStatus.ACTIVE,
            )
            .order_by(Department.name.asc())
        ).all()
    )

    dept_counts: dict[uuid.UUID | None, int] = {}
    for c in eligible_collections:
        dept_counts[c.department_id] = dept_counts.get(c.department_id, 0) + 1

    result = []
    for d in active_departments:
        result.append({
            "id": d.id,
            "name": d.name,
            "is_org_wide": False,
            "collection_count": dept_counts.get(d.id, 0),
        })

    # Include Organization-wide option
    org_wide_count = dept_counts.get(None, 0)
    result.append({
        "id": None,
        "name": "Organization-wide",
        "is_org_wide": True,
        "collection_count": org_wide_count,
    })

    return result


def get_requestable_collections(
    db: Session,
    *,
    organization_id: uuid.UUID,
    membership: OrganizationMembership,
    department_id: uuid.UUID | None = None,
    is_org_wide: bool = False,
) -> list[Collection]:
    """Return active collections in the organization that this member can request access for.
    
    Excludes collections the user already has access to and collections with pending requests.
    Optionally filters by department_id or is_org_wide.
    """
    accessible_ids = collection_service.get_accessible_collection_ids(db, membership)

    pending_col_ids = set(
        db.scalars(
            select(AccessRequest.collection_id).where(
                AccessRequest.organization_id == organization_id,
                AccessRequest.requester_user_id == membership.user_id,
                AccessRequest.status == AccessRequestStatus.PENDING.value,
            )
        ).all()
    )

    query = (
        select(Collection)
        .options(joinedload(Collection.department))
        .where(
            Collection.organization_id == organization_id,
            Collection.status == CollectionStatus.ACTIVE,
        )
    )

    if is_org_wide:
        query = query.where(Collection.department_id.is_(None))
    elif department_id is not None:
        query = query.where(Collection.department_id == department_id)

    query = query.order_by(Collection.name.asc())
    all_active = list(db.scalars(query).all())

    return [
        c
        for c in all_active
        if c.id not in accessible_ids and c.id not in pending_col_ids
    ]
