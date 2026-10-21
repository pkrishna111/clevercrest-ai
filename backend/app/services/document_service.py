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
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.core.storage import (
    StorageError,
    StorageNotFoundError,
    get_storage_backend,
)
from app.models.collection import Collection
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


def _to_document_response(doc: Document) -> DocumentResponse:
    """Transform Document ORM object into DocumentResponse schema."""
    version_resp: DocumentVersionResponse | None = None
    if doc.current_version is not None:
        version_resp = _to_version_response(doc.current_version, is_current=True)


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
        approval_status=getattr(doc, "approval_status", "draft") or "draft",
        current_version_id=doc.current_version_id,
        current_version_number=doc.current_version_number,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        expiry=doc.expiry,
        current_version=version_resp,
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
) -> DocumentListResponse:
    """List documents belonging to the specified organization."""
    query = (
        select(Document)
        .where(Document.organization_id == organization_id)
        .options(
            joinedload(Document.current_version).joinedload(DocumentVersion.uploader),
            joinedload(Document.collection),
            joinedload(Document.created_by),
        )
    )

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
        documents=[_to_document_response(doc) for doc in documents],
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

    # Refresh document with eager loads
    refreshed = get_document(db, organization_id, doc_id)
    return _to_document_response(refreshed)


def update_document_metadata(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    update_data: DocumentMetadataUpdate,
) -> DocumentResponse:
    """Update editable metadata of an active document."""
    doc = get_document(db, organization_id, document_id)

    if doc.status == DocumentStatus.ARCHIVED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot update metadata of an archived document.",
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

        doc.current_version_id = new_version_id
        doc.current_version_number = new_version_num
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

    refreshed = get_document(db, organization_id, document_id)
    return _to_document_response(refreshed)


def archive_document(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
) -> DocumentResponse:
    """Archive a document."""
    doc = get_document(db, organization_id, document_id)

    if doc.status != DocumentStatus.ARCHIVED:
        doc.status = DocumentStatus.ARCHIVED
        doc.updated_at = func.now()
        db.commit()

    refreshed = get_document(db, organization_id, document_id)
    return _to_document_response(refreshed)


def restore_document(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
) -> DocumentResponse:
    """Restore an archived document back to active status.
    
    Idempotent: if already active, returns the document without error.
    Preserves document identity and version history.
    """
    doc = get_document(db, organization_id, document_id)

    if doc.status != DocumentStatus.ACTIVE:
        doc.status = DocumentStatus.ACTIVE
        doc.updated_at = func.now()
        db.commit()

    refreshed = get_document(db, organization_id, document_id)
    return _to_document_response(refreshed)


def delete_document(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
) -> bool:
    """Delete a document and clean up its associated version files from storage.
    
    Database deletion happens first. Storage files are deleted afterwards.
    """
    doc = get_document(db, organization_id, document_id)

    # Collect storage keys for all versions before deleting DB rows
    storage_keys: list[str] = [
        v.file_location for v in doc.versions if v.file_location
    ]

    try:
        db.delete(doc)
        db.commit()
    except Exception as e:
        db.rollback()
        logger.exception("Failed to delete document %s from database: %s", document_id, e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete document from database.",
        ) from e

    # Clean up physical storage files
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
) -> tuple[bytes, str, str]:
    """Retrieve document content bytes, MIME type, and original filename."""
    doc = get_document(db, organization_id, document_id)

    if not doc.current_version:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document content version not found.",
        )

    storage = get_storage_backend()
    try:
        content = storage.retrieve(doc.current_version.file_location)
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

    return content, doc.current_version.mime_type, doc.current_version.file_name


def list_document_versions(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    skip: int = 0,
    limit: int = 100,
) -> DocumentVersionListResponse:
    """List all versions of a document, ordered descending by version_number.
    
    Verifies organization tenancy and marks the current version.
    """
    doc = get_document(db, organization_id, document_id)

    count_query = select(func.count(DocumentVersion.id)).where(
        DocumentVersion.document_id == document_id
    )
    total = db.scalar(count_query) or 0

    query = (
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document_id)
        .options(joinedload(DocumentVersion.uploader))
        .order_by(DocumentVersion.version_number.desc())
        .offset(skip)
        .limit(limit)
    )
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
) -> DocumentVersionResponse:
    """Retrieve metadata for a specific document version.
    
    Validates that the document belongs to the organization and that the version
    belongs strictly to the specified document.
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

    return _to_version_response(version, is_current=(version.id == doc.current_version_id))


def get_document_version_content(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    version_id: uuid.UUID,
) -> tuple[bytes, str, str]:
    """Retrieve file content bytes, MIME type, and original file name for a specific version.
    
    Guarantees that the historical binary content is returned without mutating or
    substituting the current version.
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

