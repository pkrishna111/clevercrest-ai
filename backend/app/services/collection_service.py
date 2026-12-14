"""Collection management service.

Organization-scoped business logic for Module 6 (Collections).
Route handlers are responsible for authentication, tenancy and permission
checks; this module assumes the caller has reached an authorized context and
enforces domain rules:

- Collection CRUD with organization-scoped uniqueness on name.
- Tenant isolation: Collections must belong to the caller's organization.
- Owner validation: The collection owner must have an active membership in the
  same organization.
- Department validation: Any associated department must belong to the same
  organization.
- Safe deletion and lifecycle management.
"""

import uuid
from typing import Sequence

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.department import Department
from app.models.organization import Organization
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipStatus,
)
from app.models.user import User


class CollectionError(Exception):
    """Base exception for collection management errors."""


class CollectionNotFoundError(CollectionError):
    """Raised when a collection is not found in the organization."""


class DuplicateCollectionShareError(CollectionError):
    """Raised when a collection is already shared with the specified department."""


class DuplicateCollectionNameError(CollectionError):
    """Raised when a collection name already exists in the organization."""


class InvalidOwnerError(CollectionError):
    """Raised when the specified owner is invalid or not an active member."""


class InvalidDepartmentError(CollectionError):
    """Raised when the specified department does not belong to the organization."""


class InvalidStatusError(CollectionError):
    """Raised when the status is not a recognized CollectionStatus value."""


class InvalidVisibilityError(CollectionError):
    """Raised when the visibility is not a recognized CollectionVisibility value."""


class CollectionNotEmptyError(CollectionError):
    """Raised when attempting to delete a collection that contains documents."""


def _require_organization(db: Session, organization_id: uuid.UUID) -> Organization:
    organization = db.get(Organization, organization_id)
    if organization is None:
        raise CollectionNotFoundError("Organization not found.")
    return organization


def _require_collection(
    db: Session,
    organization_id: uuid.UUID,
    collection_id: uuid.UUID,
) -> Collection:
    stmt = (
        select(Collection)
        .options(
            joinedload(Collection.owner),
            joinedload(Collection.department),
        )
        .where(
            Collection.id == collection_id,
            Collection.organization_id == organization_id,
        )
    )
    collection = db.scalar(stmt)
    if collection is None:
        raise CollectionNotFoundError("Collection not found in this organization.")
    return collection


def _validate_owner(
    db: Session,
    organization_id: uuid.UUID,
    owner_id: uuid.UUID,
) -> User:
    """Validate that the owner exists and has an active membership in the organization."""
    user = db.get(User, owner_id)
    if user is None:
        # Resilient lookup: check if owner_id was passed as an OrganizationMembership.id
        membership = db.get(OrganizationMembership, owner_id)
        if (
            membership is not None
            and membership.organization_id == organization_id
            and membership.status == OrganizationMembershipStatus.ACTIVE
        ):
            resolved_user = db.get(User, membership.user_id)
            if resolved_user is not None:
                return resolved_user
        raise InvalidOwnerError("Owner user not found.")

    stmt = select(OrganizationMembership).where(
        OrganizationMembership.user_id == owner_id,
        OrganizationMembership.organization_id == organization_id,
        OrganizationMembership.status == OrganizationMembershipStatus.ACTIVE,
    )
    membership = db.scalar(stmt)
    if membership is None:
        raise InvalidOwnerError("Owner must be an active member of this organization.")

    return user


def _validate_department(
    db: Session,
    organization_id: uuid.UUID,
    department_id: uuid.UUID,
) -> Department:
    """Validate that the department exists and belongs to the same organization."""
    department = db.scalar(
        select(Department).where(
            Department.id == department_id,
            Department.organization_id == organization_id,
        )
    )
    if department is None:
        raise InvalidDepartmentError("Department not found in this organization.")
    return department


def _ensure_collection_name_available(
    db: Session,
    organization_id: uuid.UUID,
    name: str,
    *,
    exclude_collection_id: uuid.UUID | None = None,
) -> None:
    """Ensure the collection name is unique within the organization."""
    existing_id = db.scalar(
        select(Collection.id).where(
            Collection.organization_id == organization_id,
            Collection.name == name.strip(),
        )
    )

    if existing_id is None:
        return

    if exclude_collection_id is not None and existing_id == exclude_collection_id:
        return

    raise DuplicateCollectionNameError(
        f"A collection named '{name.strip()}' already exists in this organization."
    )


def list_collections(
    db: Session,
    organization_id: uuid.UUID,
) -> Sequence[Collection]:
    """List every collection in this organization, ordered by name."""
    _require_organization(db, organization_id)
    stmt = (
        select(Collection)
        .options(
            joinedload(Collection.owner),
            joinedload(Collection.department),
        )
        .where(Collection.organization_id == organization_id)
        .order_by(Collection.name.asc())
    )
    return db.scalars(stmt).unique().all()


def get_collection(
    db: Session,
    organization_id: uuid.UUID,
    collection_id: uuid.UUID,
) -> Collection:
    """Retrieve one collection in this organization."""
    return _require_collection(db, organization_id, collection_id)


def create_collection(
    db: Session,
    *,
    organization_id: uuid.UUID,
    name: str,
    description: str | None = None,
    owner_id: uuid.UUID | None = None,
    department_id: uuid.UUID | None = None,
    tags: list[str] | None = None,
    status: str | None = None,
    visibility: str | None = None,
    current_user_id: uuid.UUID | None = None,
) -> Collection:
    """Create a new collection in the organization."""
    _require_organization(db, organization_id)

    cleaned_name = name.strip()
    _ensure_collection_name_available(db, organization_id, cleaned_name)

    # Determine owner
    resolved_owner_id = owner_id or current_user_id
    if resolved_owner_id is None:
        raise InvalidOwnerError("Collection owner is required.")
    owner_user = _validate_owner(db, organization_id, resolved_owner_id)
    resolved_owner_id = owner_user.id

    # Determine department
    if department_id is not None:
        _validate_department(db, organization_id, department_id)

    # Resolve status
    if status is not None:
        try:
            status_enum = CollectionStatus(status)
        except ValueError as exc:
            raise InvalidStatusError(f"Invalid collection status: {status}") from exc
    else:
        status_enum = CollectionStatus.ACTIVE

    # Resolve visibility
    if visibility is not None:
        try:
            visibility_enum = CollectionVisibility(visibility)
        except ValueError as exc:
            raise InvalidVisibilityError(
                f"Invalid collection visibility: {visibility}"
            ) from exc
    else:
        visibility_enum = CollectionVisibility.INTERNAL

    collection = Collection(
        organization_id=organization_id,
        name=cleaned_name,
        description=description,
        owner_id=resolved_owner_id,
        department_id=department_id,
        tags=tags or [],
        status=status_enum,
        visibility=visibility_enum,
    )

    db.add(collection)
    db.flush()
    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="collection.created",
            resource_type="collection",
            resource_id=str(collection.id),
            resource_name=collection.name,
            details=f"Created collection '{collection.name}'.",
            outcome="success",
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DuplicateCollectionNameError(
            f"A collection named '{cleaned_name}' already exists in this organization."
        ) from exc

    db.refresh(collection)
    # Ensure relationships are loaded
    return _require_collection(db, organization_id, collection.id)


def update_collection(
    db: Session,
    *,
    collection: Collection,
    fields_set: set[str],
    current_user_id: uuid.UUID | None = None,
    name: str | None = None,
    description: str | None = None,
    owner_id: uuid.UUID | None = None,
    department_id: uuid.UUID | None = None,
    tags: list[str] | None = None,
    status: str | None = None,
    visibility: str | None = None,
) -> Collection:
    """Update fields of an existing collection."""
    if "name" in fields_set:
        if not name or not name.strip():
            raise CollectionError("Collection name cannot be empty.")
        cleaned_name = name.strip()
        _ensure_collection_name_available(
            db,
            collection.organization_id,
            cleaned_name,
            exclude_collection_id=collection.id,
        )
        collection.name = cleaned_name

    if "description" in fields_set:
        collection.description = description

    if "owner_id" in fields_set:
        if owner_id is None:
            raise InvalidOwnerError("Collection owner cannot be null.")
        owner_user = _validate_owner(db, collection.organization_id, owner_id)
        collection.owner_id = owner_user.id

    if "department_id" in fields_set:
        if department_id is not None:
            _validate_department(db, collection.organization_id, department_id)
        collection.department_id = department_id

    if "tags" in fields_set:
        collection.tags = tags if tags is not None else []

    if "status" in fields_set:
        if status is None:
            raise InvalidStatusError("Collection status cannot be null.")
        try:
            collection.status = CollectionStatus(status)
        except ValueError as exc:
            raise InvalidStatusError(f"Invalid collection status: {status}") from exc

    if "visibility" in fields_set:
        if visibility is None:
            raise InvalidVisibilityError("Collection visibility cannot be null.")
        try:
            collection.visibility = CollectionVisibility(visibility)
        except ValueError as exc:
            raise InvalidVisibilityError(
                f"Invalid collection visibility: {visibility}"
            ) from exc

    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=collection.organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="collection.updated",
            resource_type="collection",
            resource_id=str(collection.id),
            resource_name=collection.name,
            details=f"Updated collection '{collection.name}' fields: {', '.join(sorted(fields_set))}.",
            outcome="success",
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DuplicateCollectionNameError(
            f"A collection named '{collection.name}' already exists in this organization."
        ) from exc

    db.refresh(collection)
    return _require_collection(db, collection.organization_id, collection.id)


def delete_collection(
    db: Session,
    *,
    organization_id: uuid.UUID,
    collection_id: uuid.UUID,
    cascade: bool = False,
    current_user_id: uuid.UUID | None = None,
) -> bool:
    """Delete a collection from the organization.

    If `cascade` is False (default) and the collection contains documents,
    raises `CollectionNotEmptyError` (409 Conflict) to prevent accidental
    destruction of documents and avoid orphaning binary files.

    If `cascade` is True, performs a carefully ordered, transactional deletion
    workflow:
    1. Collects all physical storage keys for all versions of all documents
       in this collection.
    2. Deletes documents and versions in the database.
    3. Deletes the collection in the database.
    4. Commits the database transaction.
    5. Cleans up all collected storage files from disk after commit.
    """
    collection = _require_collection(db, organization_id, collection_id)

    from app.models.document import Document, DocumentVersion
    from app.core.storage import get_storage_backend

    documents = db.scalars(
        select(Document).where(
            Document.organization_id == organization_id,
            Document.collection_id == collection_id,
        )
    ).all()

    if documents:
        if not cascade:
            raise CollectionNotEmptyError(
                f"Cannot delete collection '{collection.name}' because it contains {len(documents)} document(s). "
                "Please delete all documents before deleting this collection, or specify cascade deletion."
            )

        # Collect storage keys across all versions of these documents
        doc_ids = [doc.id for doc in documents]
        versions = db.scalars(
            select(DocumentVersion).where(DocumentVersion.document_id.in_(doc_ids))
        ).all()
        storage_keys = [v.file_location for v in versions if v.file_location]

        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="collection.deleted",
            resource_type="collection",
            resource_id=str(collection_id),
            resource_name=collection.name,
            details=f"Deleted collection '{collection.name}'.",
            outcome="success",
        )

        # Delete documents (this satisfies the ON DELETE RESTRICT constraint)
        for doc in documents:
            db.delete(doc)

        db.delete(collection)
        db.commit()

        # Clean up physical files from storage after DB commit
        storage = get_storage_backend()
        for key in storage_keys:
            try:
                storage.delete(key)
            except Exception:
                pass
        return True

    from app.services.audit_service import record_audit_event, resolve_actor
    actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
    record_audit_event(
        db=db,
        organization_id=organization_id,
        actor_user_id=actor_id,
        actor_name=actor_name,
        action="collection.deleted",
        resource_type="collection",
        resource_id=str(collection_id),
        resource_name=collection.name,
        details=f"Deleted collection '{collection.name}'.",
        outcome="success",
    )
    db.delete(collection)
    db.commit()
    return True


def get_accessible_collection_ids(
    db: Session,
    membership: OrganizationMembership,
) -> set[uuid.UUID]:
    """Calculate the set of active collection IDs accessible to this member in their organization."""
    from app.models.permission import Permission
    from app.models.role_permission import RolePermission

    permissions = set(
        db.scalars(
            select(Permission.name)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(RolePermission.role_id == membership.organization_role_id)
        ).all()
    )

    if "collections.manage" in permissions or "organization.manage" in permissions:
        # Full administrative access to all active collections
        return set(
            db.scalars(
                select(Collection.id).where(
                    Collection.organization_id == membership.organization_id,
                    Collection.status == CollectionStatus.ACTIVE,
                )
            ).all()
        )

    # Resolve all assigned department IDs for this member in this organization (primary and secondary)
    from app.models.department import Department, DepartmentMembership
    assigned_dept_ids = list(
        db.scalars(
            select(DepartmentMembership.department_id)
            .join(Department, Department.id == DepartmentMembership.department_id)
            .where(
                DepartmentMembership.organization_membership_id == membership.id,
                Department.organization_id == membership.organization_id,
            )
        ).all()
    )

    # 1. Organization-wide collections: department_id IS NULL
    conditions = [
        (Collection.organization_id == membership.organization_id)
        & (Collection.status == CollectionStatus.ACTIVE)
        & (Collection.department_id.is_(None))
    ]

    if assigned_dept_ids:
        # 2. Collections owned by any of member's assigned departments
        # 3. Collections explicitly shared with any of member's assigned departments
        from app.models.collection_share import CollectionDepartmentShare
        shared_collection_ids = (
            select(CollectionDepartmentShare.collection_id)
            .where(CollectionDepartmentShare.department_id.in_(assigned_dept_ids))
            .scalar_subquery()
        )
        conditions.append(
            (Collection.organization_id == membership.organization_id)
            & (Collection.status == CollectionStatus.ACTIVE)
            & (
                (Collection.department_id.in_(assigned_dept_ids))
                | (Collection.id.in_(shared_collection_ids))
            )
        )

    # 4. User-specific collection grants: collections approved specifically for this user
    from app.models.access_request import AccessRequest, AccessRequestStatus
    user_granted_collection_ids = (
        select(AccessRequest.collection_id)
        .where(
            AccessRequest.organization_id == membership.organization_id,
            AccessRequest.requester_user_id == membership.user_id,
            AccessRequest.status == AccessRequestStatus.APPROVED.value,
        )
        .scalar_subquery()
    )
    conditions.append(
        (Collection.organization_id == membership.organization_id)
        & (Collection.status == CollectionStatus.ACTIVE)
        & (Collection.id.in_(user_granted_collection_ids))
    )

    stmt = select(Collection.id).where(or_(*conditions))
    return set(db.scalars(stmt).all())


def is_collection_accessible(
    db: Session,
    membership: OrganizationMembership,
    collection_id: uuid.UUID,
) -> bool:
    """Return whether the specified collection is accessible to the member."""
    accessible_ids = get_accessible_collection_ids(db, membership)
    return collection_id in accessible_ids


def share_collection_with_department(
    db: Session,
    *,
    organization_id: uuid.UUID,
    collection_id: uuid.UUID,
    department_id: uuid.UUID,
    created_by_user_id: uuid.UUID | None = None,
) -> "CollectionDepartmentShare":
    """Explicitly share a department collection with another department."""
    collection = _require_collection(db, organization_id, collection_id)
    department = _validate_department(db, organization_id, department_id)

    if collection.department_id is None:
        raise CollectionError("Cannot share an organization-wide collection; it is already accessible to all departments.")

    if collection.department_id == department.id:
        raise CollectionError("Cannot share a collection with its owning department.")

    from app.models.collection_share import CollectionDepartmentShare
    existing = db.scalar(
        select(CollectionDepartmentShare).where(
            CollectionDepartmentShare.collection_id == collection.id,
            CollectionDepartmentShare.department_id == department.id,
        )
    )
    if existing is not None:
        raise DuplicateCollectionShareError(
            f"Collection '{collection.name}' is already shared with department '{department.name}'."
        )

    share = CollectionDepartmentShare(
        organization_id=organization_id,
        collection_id=collection.id,
        department_id=department.id,
        created_by_user_id=created_by_user_id,
    )
    db.add(share)
    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, created_by_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="collection.shared",
            resource_type="collection",
            resource_id=str(collection.id),
            resource_name=collection.name,
            details=f"Shared collection '{collection.name}' with department '{department.name}'.",
            outcome="success",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(share)
    return share


def revoke_collection_share(
    db: Session,
    *,
    organization_id: uuid.UUID,
    collection_id: uuid.UUID,
    department_id: uuid.UUID,
    current_user_id: uuid.UUID | None = None,
) -> bool:
    """Revoke cross-department sharing of a collection."""
    collection = _require_collection(db, organization_id, collection_id)
    from app.models.collection_share import CollectionDepartmentShare
    share = db.scalar(
        select(CollectionDepartmentShare).where(
            CollectionDepartmentShare.collection_id == collection.id,
            CollectionDepartmentShare.department_id == department_id,
        )
    )
    if share is None:
        return False

    from app.models.department import Department
    dept = db.get(Department, department_id)
    dept_label = dept.name if dept else str(department_id)
    db.delete(share)
    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="collection.unshared",
            resource_type="collection",
            resource_id=str(collection.id),
            resource_name=collection.name,
            details=f"Revoked sharing of collection '{collection.name}' with department '{dept_label}'.",
            outcome="success",
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return True


def list_collection_shares(
    db: Session,
    *,
    organization_id: uuid.UUID,
    collection_id: uuid.UUID,
) -> list["CollectionDepartmentShare"]:
    """List all department shares for a collection."""
    collection = _require_collection(db, organization_id, collection_id)
    from app.models.collection_share import CollectionDepartmentShare
    return list(
        db.scalars(
            select(CollectionDepartmentShare)
            .options(joinedload(CollectionDepartmentShare.department))
            .where(
                CollectionDepartmentShare.collection_id == collection.id,
                CollectionDepartmentShare.organization_id == organization_id,
            )
            .order_by(CollectionDepartmentShare.created_at.asc())
        ).all()
    )


def get_collection_document_counts(
    db: Session,
    organization_id: uuid.UUID,
    collection_ids: Sequence[uuid.UUID] | None = None,
    only_published: bool = False,
) -> dict[uuid.UUID, dict[str, int]]:
    """Return aggregated document metrics (total, approved, pending) per collection.

    Respects organization tenancy and document lifecycle status.
    """
    from sqlalchemy import case, func
    from app.models.document import Document, DocumentStatus

    approved_cond = or_(
        Document.published_version_id.isnot(None),
        Document.active_knowledge_version_id.isnot(None),
        Document.approval_status == "published",
    )

    stmt = select(
        Document.collection_id,
        func.count(Document.id).label("total"),
        func.count(case((approved_cond, 1))).label("approved"),
        func.count(case((~approved_cond, 1))).label("pending"),
    ).where(
        Document.organization_id == organization_id,
        Document.status == DocumentStatus.ACTIVE,
    )

    if collection_ids:
        stmt = stmt.where(Document.collection_id.in_(collection_ids))
    if only_published:
        stmt = stmt.where(approved_cond)

    stmt = stmt.group_by(Document.collection_id)
    rows = db.execute(stmt).all()

    counts: dict[uuid.UUID, dict[str, int]] = {}
    for row in rows:
        counts[row.collection_id] = {
            "total": int(row.total or 0),
            "approved": int(row.approved or 0),
            "pending": int(row.pending or 0),
        }
    return counts
