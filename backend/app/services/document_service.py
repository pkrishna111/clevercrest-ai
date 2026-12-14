"""Document service layer for CleverCrest AI (Module 7 - Document Core).

Enforces:
- Organization tenant boundaries on every query.
- Strict file intake validation (size limit, empty check, extension allowlist, magic bytes check).
- Safe local storage abstraction with opaque storage keys.
- SHA-256 checksum calculation.
- Transactional consistency with compensation rollback and storage cleanup on failures.
- Version foundation: initial version on upload, new version on replacement, historical files preserved.
- Operational lifecycle: active vs archived.
"""

from datetime import datetime, timezone
import hashlib
import logging
from pathlib import Path
from typing import Sequence
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.core.storage import (
    StorageError,
    StorageNotFoundError,
    get_storage_backend,
)
from app.services.vector_store import VectorIndexService
from app.models.collection import Collection, CollectionStatus
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.schemas.document import (
    DocumentListResponse,
    DocumentMetadataUpdate,
    DocumentResponse,
    DocumentVersionListResponse,
    DocumentVersionResponse,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# File Validation & Classification Constants
# ---------------------------------------------------------------------------

ALLOWED_EXTENSIONS = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".pptx": "pptx",
    ".txt": "txt",
    ".xlsx": "spreadsheet",
    ".xls": "spreadsheet",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".webp": "image",
    ".gif": "image",
    ".svg": "image",
}

EXTENSION_MIME_MAP = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
}


def sanitize_filename(raw_filename: str | None) -> str:
    """Sanitize original filename to remove path traversal or unsafe characters."""
    if not raw_filename:
        return "unnamed_document"
    name = Path(raw_filename).name.strip()
    clean = "".join(c for c in name if c.isalnum() or c in " ._-").strip()
    return clean or "unnamed_document"


def validate_file(content: bytes, original_filename: str, declared_mime: str | None = None) -> tuple[str, str, str]:
    """Validate file content, size, extension, and magic bytes.
    
    Returns: (sanitized_filename, file_type, canonical_mime)
    Raises: HTTPException(400) on validation error.
    """
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File is empty. Uploaded file must contain at least 1 byte.",
        )

    max_size = settings.max_upload_file_size_bytes
    if len(content) > max_size:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File exceeds maximum allowed size of {max_size // (1024 * 1024)}MB.",
        )

    safe_name = sanitize_filename(original_filename)
    ext = Path(safe_name).suffix.lower()

    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS.keys()))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file extension '{ext}'. Allowed extensions: {allowed}",
        )

    file_type = ALLOWED_EXTENSIONS[ext]
    canonical_mime = EXTENSION_MIME_MAP.get(ext, declared_mime or "application/octet-stream")

    # Magic byte verification to prevent content-type spoofing
    if ext == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content does not match PDF format (invalid header).",
            )
    elif ext in {".docx", ".pptx", ".xlsx"}:
        if not content.startswith(b"PK\x03\x04"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File content does not match {ext.upper()} format (invalid ZIP archive header).",
            )
    elif ext == ".png":
        if not content.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content does not match PNG format (invalid header).",
            )
    elif ext in {".jpg", ".jpeg"}:
        if not content.startswith(b"\xff\xd8\xff"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content does not match JPEG format (invalid header).",
            )
    elif ext == ".gif":
        if not (content.startswith(b"GIF87a") or content.startswith(b"GIF89a")):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content does not match GIF format (invalid header).",
            )
    elif ext == ".webp":
        if not (content.startswith(b"RIFF") and len(content) >= 12 and content[8:12] == b"WEBP"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content does not match WEBP format (invalid header).",
            )

    return safe_name, file_type, canonical_mime


def compute_checksum(content: bytes) -> str:
    """Compute SHA-256 hex digest of file content."""
    return hashlib.sha256(content).hexdigest()


def _to_version_response(v: DocumentVersion, is_current: bool = False) -> DocumentVersionResponse:
    """Transform DocumentVersion ORM object into DocumentVersionResponse schema."""
    uploader_name: str | None = None
    if v.uploader:
        uploader_name = f"{v.uploader.first_name} {v.uploader.last_name or ''}".strip() or None

    return DocumentVersionResponse(
        id=v.id,
        document_id=v.document_id,
        version_number=v.version_number,
        file_name=v.file_name,
        file_size_bytes=v.file_size_bytes,
        file_type=v.file_type,
        mime_type=v.mime_type,
        checksum=v.checksum,
        uploaded_by=v.uploaded_by,
        uploader_name=uploader_name,
        is_current=is_current,
        approval_status=getattr(v, "approval_status", "draft") or "draft",
        metadata_snapshot=v.metadata_snapshot,
        created_at=v.created_at,
    )


def _to_document_response(doc: Document, for_privileged: bool = True) -> DocumentResponse:
    """Transform Document ORM object into DocumentResponse schema.
    
    If for_privileged is False, publication boundaries are enforced:
    draft/unapproved versions are masked, and the active published version
    is returned as current.
    """
    published_ver = getattr(doc, "published_version", None) or getattr(doc, "active_knowledge_version", None)

    if not for_privileged and published_ver is not None:
        active_ver = published_ver
        version_resp = _to_version_response(active_ver, is_current=True)
        pub_version_resp = version_resp
        act_version_resp = version_resp
        current_version_id = active_ver.id
        current_version_number = active_ver.version_number
        approval_status = "published"
    else:
        version_resp = None
        if doc.current_version is not None:
            version_resp = _to_version_response(doc.current_version, is_current=True)

        pub_version_resp = None
        if getattr(doc, "published_version", None) is not None:
            pub_version_resp = _to_version_response(doc.published_version, is_current=False)

        act_version_resp = None
        if getattr(doc, "active_knowledge_version", None) is not None:
            act_version_resp = _to_version_response(doc.active_knowledge_version, is_current=False)

        current_version_id = doc.current_version_id
        current_version_number = doc.current_version_number
        approval_status = getattr(doc, "approval_status", "draft") or "draft"

    return DocumentResponse(
        id=doc.id,
        organization_id=doc.organization_id,
        collection_id=doc.collection_id,
        collection_name=doc.collection.name if doc.collection else None,
        created_by_user_id=doc.created_by_user_id,
        created_by_name=(
            f"{doc.created_by.first_name} {doc.created_by.last_name or ''}".strip()
            if doc.created_by
            else None
        ),
        name=doc.name,
        file_type=doc.file_type,
        description=doc.description,
        tags=doc.tags or [],
        language=doc.language or "en",
        status=doc.status.value if hasattr(doc.status, "value") else str(doc.status),
        approval_status=approval_status,
        current_version_id=current_version_id,
        current_version_number=current_version_number,
        published_version_id=getattr(doc, "published_version_id", None),
        active_knowledge_version_id=getattr(doc, "active_knowledge_version_id", None),
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        expiry=doc.expiry,
        current_version=version_resp,
        published_version=pub_version_resp,
        active_knowledge_version=act_version_resp,
    )


# ---------------------------------------------------------------------------
# Document Service Operations
# ---------------------------------------------------------------------------

def list_documents(
    db: Session,
    organization_id: uuid.UUID,
    collection_id: uuid.UUID | None = None,
    status_filter: str | None = None,
    search: str | None = None,
    skip: int = 0,
    limit: int = 100,
    only_published: bool = True,
    uploader_id: uuid.UUID | None = None,
    accessible_collection_ids: set[uuid.UUID] | None = None,
    active_collections_only: bool = False,
) -> DocumentListResponse:
    """List documents belonging to the specified organization."""
    if accessible_collection_ids is not None and len(accessible_collection_ids) == 0:
        return DocumentListResponse(documents=[], total=0)

    query = (
        select(Document)
        .where(Document.organization_id == organization_id)
        .options(
            joinedload(Document.current_version).joinedload(DocumentVersion.uploader),
            joinedload(Document.published_version).joinedload(DocumentVersion.uploader),
            joinedload(Document.active_knowledge_version).joinedload(DocumentVersion.uploader),
            joinedload(Document.collection),
            joinedload(Document.created_by),
        )
    )

    active_collection_subq = None
    if active_collections_only:
        active_collection_subq = select(Collection.id).where(
            Collection.organization_id == organization_id,
            Collection.status == CollectionStatus.ACTIVE,
        )

    if accessible_collection_ids is not None:
        query = query.where(Document.collection_id.in_(accessible_collection_ids))
    if active_collection_subq is not None:
        query = query.where(Document.collection_id.in_(active_collection_subq))

    if only_published:
        query = query.where(
            or_(
                Document.approval_status == "published",
                Document.published_version_id.isnot(None),
                Document.active_knowledge_version_id.isnot(None),
            )
        )

    if uploader_id is not None:
        query = query.where(Document.created_by_user_id == uploader_id)

    if collection_id is not None:
        query = query.where(Document.collection_id == collection_id)

    if status_filter:
        clean_status = status_filter.lower().strip()
        try:
            enum_status = DocumentStatus(clean_status)
            query = query.where(Document.status == enum_status)
        except ValueError:
            # Return empty if unknown status requested
            return DocumentListResponse(documents=[], total=0)

    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.where(Document.name.ilike(term))

    count_query = select(func.count(Document.id)).where(Document.organization_id == organization_id)
    if accessible_collection_ids is not None:
        count_query = count_query.where(Document.collection_id.in_(accessible_collection_ids))
    if active_collection_subq is not None:
        count_query = count_query.where(Document.collection_id.in_(active_collection_subq))
    if only_published:
        count_query = count_query.where(
            or_(
                Document.approval_status == "published",
                Document.published_version_id.isnot(None),
                Document.active_knowledge_version_id.isnot(None),
            )
        )
    if uploader_id is not None:
        count_query = count_query.where(Document.created_by_user_id == uploader_id)
    if collection_id is not None:
        count_query = count_query.where(Document.collection_id == collection_id)
    if status_filter:
        try:
            count_query = count_query.where(Document.status == DocumentStatus(status_filter.lower().strip()))
        except ValueError:
            return DocumentListResponse(documents=[], total=0)
    if search and search.strip():
        count_query = count_query.where(Document.name.ilike(f"%{search.strip()}%"))

    total = db.scalar(count_query) or 0

    query = query.order_by(Document.updated_at.desc()).offset(skip).limit(limit)
    documents = db.scalars(query).all()

    return DocumentListResponse(
        documents=[_to_document_response(doc, for_privileged=not only_published) for doc in documents],
        total=total,
    )


def get_document(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
) -> Document:
    """Fetch a single document strictly bounded by organization_id."""
    doc = (
        db.query(Document)
        .options(
            joinedload(Document.current_version).joinedload(DocumentVersion.uploader),
            joinedload(Document.published_version).joinedload(DocumentVersion.uploader),
            joinedload(Document.active_knowledge_version).joinedload(DocumentVersion.uploader),
            joinedload(Document.collection),
            joinedload(Document.created_by),
        )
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
    return doc


def create_document(
    db: Session,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    file_content: bytes,
    original_filename: str,
    declared_mime: str | None,
    collection_id: uuid.UUID,
    name: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    language: str = "en",
    expiry: datetime | None = None,
) -> DocumentResponse:
    """Upload and persist a new document and its initial version."""
    # 1. Validate collection belongs to the same organization
    collection = (
        db.query(Collection)
        .filter(
            Collection.id == collection_id,
            Collection.organization_id == organization_id,
        )
        .first()
    )
    if not collection:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target collection does not exist within this organization.",
        )

    # 2. Validate file
    safe_name, file_type, mime_type = validate_file(
        content=file_content,
        original_filename=original_filename,
        declared_mime=declared_mime,
    )
    checksum = compute_checksum(file_content)

    display_name = name.strip() if name and name.strip() else safe_name

    # 3. Store file binary using StorageBackend
    storage = get_storage_backend()
    prefix = f"org_{organization_id}"
    try:
        storage_key = storage.store(
            content=file_content,
            original_filename=safe_name,
            prefix=prefix,
        )
    except StorageError as e:
        logger.exception("Failed to store document file: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to store document file.",
        ) from e

    # 4. Insert into database with compensation on failure
    try:
        doc_id = uuid.uuid4()
        version_id = uuid.uuid4()

        document = Document(
            id=doc_id,
            organization_id=organization_id,
            collection_id=collection_id,
            created_by_user_id=user_id,
            name=display_name,
            file_type=file_type,
            description=description.strip() if description else None,
            tags=tags or [],
            language=language or "en",
            status=DocumentStatus.ACTIVE,
            approval_status="draft",
            current_version_id=None,  # Set after creating version
            current_version_number=1,
            expiry=expiry,
        )
        db.add(document)
        db.flush()

        version = DocumentVersion(
            id=version_id,
            document_id=doc_id,
            version_number=1,
            file_location=storage_key,
            file_name=safe_name,
            file_size_bytes=len(file_content),
            file_type=file_type,
            mime_type=mime_type,
            checksum=checksum,
            uploaded_by=user_id,
            approval_status="draft",
            metadata_snapshot={
                "name": display_name,
                "description": description,
                "tags": tags or [],
            },
        )
        db.add(version)
        db.flush()

        # Link document to current version
        document.current_version_id = version_id
        db.commit()
    except Exception as e:
        db.rollback()
        # Compensation: delete stored file to prevent orphaned storage objects
        try:
            storage.delete(storage_key)
        except Exception as storage_err:
            logger.error("Failed to clean up stored file %s after DB error: %s", storage_key, storage_err)
        logger.exception("Failed to create document in database: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to save document. File storage was compensated.",
        ) from e

    from app.services.audit_service import record_audit_event, resolve_actor
    actor_id, actor_name = resolve_actor(db, user_id, fallback_name="User")
    record_audit_event(
        db=db,
        organization_id=organization_id,
        actor_user_id=actor_id,
        actor_name=actor_name,
        action="document.uploaded",
        resource_type="document",
        resource_id=str(doc_id),
        resource_name=display_name,
        details=f"Uploaded document '{display_name}'.",
        outcome="success",
    )
    db.commit()

    # Refresh document with eager loads
    refreshed = get_document(db, organization_id, doc_id)
    return _to_document_response(refreshed)


def update_document_metadata(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    update_data: DocumentMetadataUpdate,
    current_user_id: uuid.UUID | None = None,
) -> DocumentResponse:
    """Update editable metadata of an active document."""
    doc = get_document(db, organization_id, document_id)

    if doc.status == DocumentStatus.ARCHIVED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot update metadata of an archived document.",
        )

    if doc.approval_status in ("submitted", "under_review"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot update metadata while document is in an active review cycle (status: {doc.approval_status}). Wait for review completion or reject/withdraw first.",
        )

    if update_data.collection_id is not None:
        target_col = (
            db.query(Collection)
            .filter(
                Collection.id == update_data.collection_id,
                Collection.organization_id == organization_id,
            )
            .first()
        )
        if not target_col:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Target collection does not exist within this organization.",
            )
        doc.collection_id = update_data.collection_id

    if update_data.name is not None:
        doc.name = update_data.name
    if update_data.description is not None:
        doc.description = update_data.description
    if update_data.tags is not None:
        doc.tags = update_data.tags
    if update_data.language is not None:
        doc.language = update_data.language
    if update_data.expiry is not None:
        doc.expiry = update_data.expiry

    doc.updated_at = func.now()
    from app.services.audit_service import record_audit_event, resolve_actor
    actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
    record_audit_event(
        db=db,
        organization_id=organization_id,
        actor_user_id=actor_id,
        actor_name=actor_name,
        action="document.metadata_updated",
        resource_type="document",
        resource_id=str(doc.id),
        resource_name=doc.name,
        details=f"Updated metadata for document '{doc.name}'.",
        outcome="success",
    )
    db.commit()

    refreshed = get_document(db, organization_id, document_id)
    return _to_document_response(refreshed)


def replace_document_content(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    user_id: uuid.UUID,
    file_content: bytes,
    original_filename: str,
    declared_mime: str | None,
) -> DocumentResponse:
    """Replace content of a document by creating a new version.
    
    The previous version record and file remain intact.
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
            detail="Cannot replace content of an archived document.",
        )

    if doc.approval_status in ("submitted", "under_review"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot replace content while document is in an active review cycle (status: {doc.approval_status}). Wait for review completion or reject/withdraw first.",
        )

    safe_name, file_type, mime_type = validate_file(
        content=file_content,
        original_filename=original_filename,
        declared_mime=declared_mime,
    )
    checksum = compute_checksum(file_content)

    storage = get_storage_backend()
    prefix = f"org_{organization_id}"
    try:
        new_storage_key = storage.store(
            content=file_content,
            original_filename=safe_name,
            prefix=prefix,
        )
    except StorageError as e:
        logger.exception("Failed to store document replacement file: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to store replacement file. Previous version preserved.",
        ) from e

    try:
        max_ver = db.scalar(
            select(func.max(DocumentVersion.version_number)).where(
                DocumentVersion.document_id == doc.id
            )
        ) or doc.current_version_number
        new_version_num = max(max_ver, doc.current_version_number) + 1
        new_version_id = uuid.uuid4()

        new_version = DocumentVersion(
            id=new_version_id,
            document_id=doc.id,
            version_number=new_version_num,
            file_location=new_storage_key,
            file_name=safe_name,
            file_size_bytes=len(file_content),
            file_type=file_type,
            mime_type=mime_type,
            checksum=checksum,
            uploaded_by=user_id,
            approval_status="draft",
            metadata_snapshot={
                "name": doc.name,
                "description": doc.description,
                "tags": doc.tags or [],
            },
        )
        db.add(new_version)
        db.flush()

        old_current_version_id = doc.current_version_id
        old_approval_status = doc.approval_status

        doc.current_version_id = new_version_id
        doc.current_version_number = new_version_num

        # Version safety:
        # If the document was published, preserve published_version_id and active_knowledge_version_id
        # so active knowledge stays online!
        if old_approval_status == "published":
            if getattr(doc, "published_version_id", None) is None:
                doc.published_version_id = old_current_version_id
            if getattr(doc, "active_knowledge_version_id", None) is None:
                doc.active_knowledge_version_id = old_current_version_id
        # The new current version is a draft replacement awaiting review and approval
        doc.approval_status = "draft"

        doc.file_type = file_type
        doc.updated_at = func.now()

        db.commit()
    except Exception as e:
        db.rollback()
        # Compensation: clean up the newly stored file only. Old version is safe!
        try:
            storage.delete(new_storage_key)
        except Exception as storage_err:
            logger.error("Failed to clean up stored file %s after replace DB error: %s", new_storage_key, storage_err)
        logger.exception("Failed to replace document content in database: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to replace document content. Previous version preserved.",
        ) from e

    from app.services.audit_service import record_audit_event, resolve_actor
    actor_id, actor_name = resolve_actor(db, user_id, fallback_name="User")
    record_audit_event(
        db=db,
        organization_id=organization_id,
        actor_user_id=actor_id,
        actor_name=actor_name,
        action="document.content_replaced",
        resource_type="document",
        resource_id=str(document_id),
        resource_name=doc.name,
        details=f"Replaced content of document '{doc.name}' (v{new_version_num}).",
        outcome="success",
    )
    db.commit()

    refreshed = get_document(db, organization_id, document_id)
    return _to_document_response(refreshed)


def archive_document(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    current_user_id: uuid.UUID | None = None,
) -> DocumentResponse:
    """Archive a document."""
    doc = get_document(db, organization_id, document_id)

    if doc.status != DocumentStatus.ARCHIVED:
        doc.status = DocumentStatus.ARCHIVED
        doc.updated_at = func.now()
        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="document.archived",
            resource_type="document",
            resource_id=str(doc.id),
            resource_name=doc.name,
            details=f"Archived document '{doc.name}'.",
            outcome="archived",
        )
        db.commit()

    refreshed = get_document(db, organization_id, document_id)
    return _to_document_response(refreshed)


def restore_document(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    current_user_id: uuid.UUID | None = None,
) -> DocumentResponse:
    """Restore an archived document back to active status.
    
    Idempotent: if already active, returns the document without error.
    Preserves document identity and version history.
    """
    doc = get_document(db, organization_id, document_id)

    if doc.status != DocumentStatus.ACTIVE:
        doc.status = DocumentStatus.ACTIVE
        doc.updated_at = func.now()
        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="document.restored",
            resource_type="document",
            resource_id=str(doc.id),
            resource_name=doc.name,
            details=f"Restored document '{doc.name}'.",
            outcome="active",
        )
        db.commit()

    refreshed = get_document(db, organization_id, document_id)
    return _to_document_response(refreshed)


def delete_document(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    current_user_id: uuid.UUID | None = None,
) -> bool:
    """Delete a document and clean up its associated version files from storage and vector index.
    
    Failure-safe deletion order:
    1. Purge vector index first. If vector deletion fails, abort without deleting
       the database record so that deletion can be retried and no orphaned searchable
       vectors remain.
    2. Delete database rows within transaction.
    3. Clean up physical storage files afterwards.
    """
    doc = get_document(db, organization_id, document_id)

    # Collect storage keys for all versions before deleting DB rows
    storage_keys: list[str] = [
        v.file_location for v in doc.versions if v.file_location
    ]

    # 1. Clean up vector index FIRST (Module 13: Vector Store)
    try:
        VectorIndexService().delete_document_index(
            organization_id=organization_id,
            document_id=document_id,
        )
    except Exception as vec_err:
        logger.error("Failed to delete vector index for document %s: %s", document_id, vec_err)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete document vector index. Deletion aborted to prevent orphaned searchable vectors.",
        ) from vec_err

    # 2. Delete database records
    try:
        from app.services.audit_service import record_audit_event, resolve_actor
        actor_id, actor_name = resolve_actor(db, current_user_id, fallback_name="Manager")
        record_audit_event(
            db=db,
            organization_id=organization_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            action="document.deleted",
            resource_type="document",
            resource_id=str(document_id),
            resource_name=doc.name,
            details=f"Deleted document '{doc.name}'.",
            outcome="success",
        )
        db.delete(doc)
        db.commit()
    except Exception as e:
        db.rollback()
        logger.exception("Failed to delete document %s from database: %s", document_id, e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete document from database.",
        ) from e

    # 3. Clean up physical storage files
    storage = get_storage_backend()
    for key in storage_keys:
        try:
            storage.delete(key)
        except Exception as err:
            logger.warning("Could not delete storage file %s for deleted document %s: %s", key, document_id, err)

    return True


def get_document_content(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    allow_draft_fallback: bool = False,
) -> tuple[bytes, str, str]:
    """Retrieve document content bytes, MIME type, and original filename.

    If allow_draft_fallback is False (default for ordinary users), strictly serves
    the active knowledge version or published version.
    Draft, submitted, rejected, and revision-requested content is never returned.

    If allow_draft_fallback is True (for authorized uploaders, reviewers, or managers),
    falls back to current_version when no published version exists.
    """
    doc = get_document(db, organization_id, document_id)

    if allow_draft_fallback:
        target_version = (
            getattr(doc, "active_knowledge_version", None)
            or doc.published_version
            or doc.current_version
        )
    else:
        target_version = (
            getattr(doc, "active_knowledge_version", None)
            or doc.published_version
        )

    if not target_version:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document content version not found or not published.",
        )

    storage = get_storage_backend()
    try:
        content = storage.retrieve(target_version.file_location)
    except StorageNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document file content not found in storage.",
        )
    except StorageError as e:
        logger.error("Failed to retrieve file from storage: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve document file from storage.",
        ) from e

    return content, target_version.mime_type, target_version.file_name


def activate_document_knowledge_version(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    version_id: uuid.UUID,
) -> DocumentResponse:
    """Activate a specific approved/published document version as the active knowledge version.

    This establishes the strict boundary where future indexing/embedding success
    promotes a published version into active organizational knowledge retrieval,
    without premature activation during governance approval or intermediate chunking.

    Enforces strict multi-tenancy and status validation:
    - Target version must strictly belong to the specified document in the specified organization.
    - Document must be active and in published governance status (approval_status == 'published').
    - Target version must be in an approved governance state ('approved', 'published', or 'indexed').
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

    ver = (
        db.query(DocumentVersion)
        .join(Document, DocumentVersion.document_id == Document.id)
        .filter(
            DocumentVersion.id == version_id,
            DocumentVersion.document_id == document_id,
            Document.organization_id == organization_id,
        )
        .first()
    )
    if not ver:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Target document version not found for this document.",
        )

    if doc.approval_status != "published" or doc.status == DocumentStatus.ARCHIVED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot activate knowledge version: document must be active and in published governance status.",
        )

    if ver.approval_status not in ("approved", "published", "indexed"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot activate knowledge version: target version must be in approved or published status.",
        )

    doc.active_knowledge_version_id = version_id
    doc.updated_at = func.now()
    db.commit()

    refreshed = get_document(db, organization_id, document_id)
    return _to_document_response(refreshed)


def list_document_versions(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    skip: int = 0,
    limit: int = 100,
    only_published: bool = False,
) -> DocumentVersionListResponse:
    """List versions of a document, ordered descending by version_number.

    Verifies organization tenancy and marks the current version.
    If only_published is True, filters to approved/published/indexed versions.
    """
    doc = get_document(db, organization_id, document_id)

    count_query = select(func.count(DocumentVersion.id)).where(
        DocumentVersion.document_id == document_id
    )
    if only_published:
        count_query = count_query.where(DocumentVersion.approval_status.in_(["approved", "published", "indexed"]))
    total = db.scalar(count_query) or 0

    query = (
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document_id)
        .options(joinedload(DocumentVersion.uploader))
    )
    if only_published:
        query = query.where(DocumentVersion.approval_status.in_(["approved", "published", "indexed"]))

    query = query.order_by(DocumentVersion.version_number.desc()).offset(skip).limit(limit)
    versions = db.scalars(query).all()

    return DocumentVersionListResponse(
        versions=[
            _to_version_response(v, is_current=(v.id == doc.current_version_id))
            for v in versions
        ],
        total=total,
        current_version_id=doc.current_version_id,
    )


def get_document_version(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    version_id: uuid.UUID,
    only_published: bool = False,
) -> DocumentVersionResponse:
    """Retrieve metadata for a specific document version.

    Validates that the document belongs to the organization and that the version
    belongs strictly to the specified document.
    If only_published is True, rejects unapproved versions with 404 Not Found.
    """
    doc = get_document(db, organization_id, document_id)

    version = (
        db.query(DocumentVersion)
        .options(joinedload(DocumentVersion.uploader))
        .filter(
            DocumentVersion.id == version_id,
            DocumentVersion.document_id == document_id,
        )
        .first()
    )
    if not version:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document version not found.",
        )

    if only_published and version.approval_status not in ("approved", "published", "indexed"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document version not found.",
        )

    return _to_version_response(version, is_current=(version.id == doc.current_version_id))


def get_document_version_content(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    version_id: uuid.UUID,
    allow_unapproved: bool = False,
) -> tuple[bytes, str, str]:
    """Retrieve file content bytes, MIME type, and original file name for a specific version.

    Guarantees that the historical binary content is returned without mutating or
    substituting the current version.
    If allow_unapproved is False, strictly rejects unapproved versions with 404 Not Found.
    """
    # Verify document belongs to tenant
    get_document(db, organization_id, document_id)

    version = (
        db.query(DocumentVersion)
        .filter(
            DocumentVersion.id == version_id,
            DocumentVersion.document_id == document_id,
        )
        .first()
    )
    if not version:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document version not found.",
        )

    if not allow_unapproved and version.approval_status not in ("approved", "published", "indexed"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Version file content not found or not published.",
        )

    storage = get_storage_backend()
    try:
        content = storage.retrieve(version.file_location)
    except StorageNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Version file content not found in storage.",
        )
    except StorageError as e:
        logger.error("Failed to retrieve version file %s from storage: %s", version.file_location, e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve version file from storage.",
        ) from e

    return content, version.mime_type, version.file_name


def restore_document_version_as_current(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    version_id: uuid.UUID,
    user_id: uuid.UUID,
) -> DocumentResponse:
    """Restore a historical version as current by creating a new version.
    
    Maintains auditability: never mutates historical records. Creates a new version (N+1)
    with the historical version's binary content, preserving complete version history.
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
            detail="Cannot restore versions of an archived document.",
        )

    target_version = (
        db.query(DocumentVersion)
        .filter(
            DocumentVersion.id == version_id,
            DocumentVersion.document_id == document_id,
        )
        .first()
    )
    if not target_version:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document version not found.",
        )

    if doc.current_version_id == target_version.id:
        # Already current version, idempotent return
        return _to_document_response(doc)

    # Retrieve content of historical version from storage
    storage = get_storage_backend()
    try:
        content = storage.retrieve(target_version.file_location)
    except StorageNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Historical version file not found in storage.",
        )

    # Store new file for new version (independent storage copy to maintain strict immutability)
    prefix = f"org_{organization_id}"
    try:
        new_storage_key = storage.store(
            content=content,
            original_filename=target_version.file_name,
            prefix=prefix,
        )
    except StorageError as e:
        logger.exception("Failed to store restored version file: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to store restored version file. Historical versions preserved.",
        ) from e

    try:
        max_ver = db.scalar(
            select(func.max(DocumentVersion.version_number)).where(
                DocumentVersion.document_id == doc.id
            )
        ) or doc.current_version_number
        new_version_num = max(max_ver, doc.current_version_number) + 1
        new_version_id = uuid.uuid4()

        new_version = DocumentVersion(
            id=new_version_id,
            document_id=doc.id,
            version_number=new_version_num,
            file_location=new_storage_key,
            file_name=target_version.file_name,
            file_size_bytes=target_version.file_size_bytes,
            file_type=target_version.file_type,
            mime_type=target_version.mime_type,
            checksum=target_version.checksum,
            uploaded_by=user_id,
            approval_status="draft",
            metadata_snapshot={
                "restored_from_version": target_version.version_number,
                "restored_from_version_id": str(target_version.id),
                "name": doc.name,
                "description": doc.description,
                "tags": doc.tags or [],
            },
        )
        db.add(new_version)
        db.flush()

        doc.current_version_id = new_version_id
        doc.current_version_number = new_version_num
        doc.approval_status = "draft"
        doc.file_type = target_version.file_type
        doc.updated_at = func.now()

        db.commit()
    except Exception as e:
        db.rollback()
        try:
            storage.delete(new_storage_key)
        except Exception as storage_err:
            logger.error("Failed to clean up stored file %s after restore version error: %s", new_storage_key, storage_err)
        logger.exception("Failed to restore version as current: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to restore version. Historical versions preserved.",
        ) from e

    refreshed = get_document(db, organization_id, document_id)
    return _to_document_response(refreshed)

