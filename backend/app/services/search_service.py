"""Global management search service."""

import uuid

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from app.api.dependencies import check_user_permission
from app.models.collection import Collection, CollectionStatus
from app.models.document import Document, DocumentStatus
from app.models.organization_membership import OrganizationMembership
from app.models.organization_role import OrganizationRole
from app.models.user import User
from app.schemas.search import SearchResultItem
from app.services import collection_service


def search_organization(
    db: Session,
    *,
    organization_id: uuid.UUID,
    membership: OrganizationMembership,
    query: str,
    resource_type_filter: str | None = None,
    limit: int = 50,
) -> list[SearchResultItem]:
    """Search organizational entities respecting RBAC permissions and collection accessibility."""
    clean_query = query.strip()
    if not clean_query:
        return []

    term = f"%{clean_query}%"
    results: list[SearchResultItem] = []

    accessible_collection_ids = collection_service.get_accessible_collection_ids(
        db, membership
    )

    types_to_search = {"document", "collection", "user", "role"}
    if resource_type_filter and resource_type_filter in types_to_search:
        types_to_search = {resource_type_filter}

    # 1. Collections
    if "collection" in types_to_search and accessible_collection_ids:
        col_query = (
            select(Collection)
            .options(joinedload(Collection.department))
            .where(
                Collection.organization_id == organization_id,
                Collection.status == CollectionStatus.ACTIVE,
                Collection.id.in_(accessible_collection_ids),
                or_(
                    Collection.name.ilike(term),
                    Collection.description.ilike(term),
                ),
            )
            .limit(limit)
        )
        cols = db.scalars(col_query).all()
        for c in cols:
            dept_name = c.department.name if c.department else "Organization-wide"
            results.append(
                SearchResultItem(
                    id=str(c.id),
                    resource_type="collection",
                    name=c.name,
                    context=c.description or "Knowledge collection",
                    metadata=f"Department: {dept_name}",
                )
            )

    # 2. Documents
    if "document" in types_to_search and accessible_collection_ids:
        can_manage_docs = check_user_permission(db, membership, "documents.manage")
        doc_query = (
            select(Document)
            .options(joinedload(Document.collection))
            .where(
                Document.organization_id == organization_id,
                Document.status == DocumentStatus.ACTIVE,
                Document.collection_id.in_(accessible_collection_ids),
                or_(
                    Document.name.ilike(term),
                    Document.description.ilike(term),
                ),
            )
        )
        if not can_manage_docs:
            doc_query = doc_query.where(
                or_(
                    Document.approval_status == "published",
                    Document.published_version_id.isnot(None),
                    Document.active_knowledge_version_id.isnot(None),
                )
            )
        docs = db.scalars(doc_query.limit(limit)).all()
        for d in docs:
            c_name = d.collection.name if d.collection else "Unknown Shelf"
            v_num = f"v{d.current_version_number}" if d.current_version_number else "v1"
            results.append(
                SearchResultItem(
                    id=str(d.id),
                    resource_type="document",
                    name=d.name,
                    context=d.description or "Controlled document",
                    metadata=f"{c_name} • {v_num} • {d.approval_status}",
                )
            )

    # 3. Users / Members (requires members.view)
    if "user" in types_to_search and check_user_permission(db, membership, "members.view"):
        user_query = (
            select(User, OrganizationMembership)
            .join(
                OrganizationMembership,
                OrganizationMembership.user_id == User.id,
            )
            .where(
                OrganizationMembership.organization_id == organization_id,
                or_(
                    User.first_name.ilike(term),
                    User.last_name.ilike(term),
                    User.email.ilike(term),
                ),
            )
            .limit(limit)
        )
        user_rows = db.execute(user_query).all()
        for u, mem in user_rows:
            full_name = f"{u.first_name} {u.last_name or ''}".strip()
            results.append(
                SearchResultItem(
                    id=str(mem.id),
                    resource_type="user",
                    name=full_name,
                    context=u.email,
                    metadata=f"Status: {mem.status.value}",
                )
            )

    # 4. Roles (requires roles.view)
    if "role" in types_to_search and check_user_permission(db, membership, "roles.view"):
        role_query = (
            select(OrganizationRole)
            .where(
                OrganizationRole.organization_id == organization_id,
                or_(
                    OrganizationRole.name.ilike(term),
                    OrganizationRole.description.ilike(term),
                ),
            )
            .limit(limit)
        )
        roles = db.scalars(role_query).all()
        for r in roles:
            results.append(
                SearchResultItem(
                    id=str(r.id),
                    resource_type="role",
                    name=r.name,
                    context=r.description or ("System role" if r.is_system else "Custom role"),
                    metadata="System Role" if r.is_system else "Custom Role",
                )
            )

    return results[:limit]
