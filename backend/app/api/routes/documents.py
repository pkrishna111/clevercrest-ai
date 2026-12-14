"""Document endpoints for an organization (Module 7 - Document Core).

Authorization runs through `require_permission`:
- `documents.view` for listing, metadata retrieval, and protected content delivery.
- `documents.manage` for uploading, updating metadata, replacing content, archiving, and deletion.

Tenant boundary:
The organization is always derived from the authenticated membership context,
never trusted from client payloads. Cross-tenant access is rejected.
"""

from datetime import datetime
import json
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from app.api.dependencies import (
    check_user_permission,
    require_any_permission,
    require_permission,
)
from app.core.config import settings
from app.db.session import get_db
from app.models.organization_membership import OrganizationMembership
from app.schemas.document import (
    DocumentArchiveResponse,
    DocumentListResponse,
    DocumentMetadataUpdate,
    DocumentMutationResponse,
    DocumentResponse,
    DocumentVersionListResponse,
    DocumentVersionResponse,
)
from app.schemas.document_chunk import DocumentChunkListResponse
from app.services import collection_service, document_service, processing_service


router = APIRouter(
    prefix="/organizations",
    tags=["Documents"],
)


async def _read_file_content_safely(file: UploadFile) -> bytes:
    """Read uploaded file content in chunks up to max allowed file size to prevent memory exhaustion."""
    max_size = settings.max_upload_file_size_bytes
    chunks: list[bytes] = []
    total_bytes = 0
    chunk_size = 1024 * 1024  # 1MB chunks

    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        chunks.append(chunk)
        total_bytes += len(chunk)
        if total_bytes > max_size:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File exceeds maximum allowed size of {max_size // (1024 * 1024)}MB.",
            )

    return b"".join(chunks)


def _parse_tags(raw_tags: str | None) -> list[str]:
    """Parse tags provided as JSON string or comma-separated tokens."""
    if not raw_tags or not raw_tags.strip():
        return []
    clean = raw_tags.strip()
    if clean.startswith("[") and clean.endswith("]"):
        try:
            parsed = json.loads(clean)
            if isinstance(parsed, list):
                return [str(item).strip() for item in parsed if str(item).strip()]
        except json.JSONDecodeError:
            pass
    return [t.strip() for t in clean.split(",") if t.strip()]


@router.get(
    "/{organization_id}/documents",
    response_model=DocumentListResponse,
)
def list_documents(
    organization_id: UUID,
    collection_id: UUID | None = Query(None, description="Filter by collection ID"),
    status: str | None = Query(None, description="Filter by status (active or archived)"),
    search: str | None = Query(None, description="Filter by document name"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    active_collections_only: bool = Query(
        False,
        description="When true, exclude documents belonging to archived collections",
    ),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> DocumentListResponse:
    """List documents in the organization.
    
    Ordinary members see only published documents. Document managers see all.
    Requires documents.view permission.
    """
    can_manage = (
        check_user_permission(db, current_membership, "documents.manage")
        or check_user_permission(db, current_membership, "organization.manage")
    )
    only_published = not can_manage

    accessible_collection_ids = None
    if not can_manage:
        accessible_collection_ids = collection_service.get_accessible_collection_ids(
            db, current_membership
        )

    return document_service.list_documents(
        db=db,
        organization_id=current_membership.organization_id,
        collection_id=collection_id,
        status_filter=status,
        search=search,
        skip=skip,
        limit=limit,
        only_published=only_published,
        accessible_collection_ids=accessible_collection_ids,
        active_collections_only=active_collections_only,
    )


@router.get(
    "/{organization_id}/documents/submissions/mine",
    response_model=DocumentListResponse,
)
def list_my_submissions(
    organization_id: UUID,
    collection_id: UUID | None = Query(None, description="Filter by collection ID"),
    status: str | None = Query(None, description="Filter by status"),
    search: str | None = Query(None, description="Filter by document name"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    active_collections_only: bool = Query(
        False,
        description="When true, exclude documents belonging to archived collections",
    ),
    current_membership: OrganizationMembership = Depends(
        require_any_permission("documents.upload", "documents.manage", "documents.view")
    ),
    db: Session = Depends(get_db),
) -> DocumentListResponse:
    """List submissions created by the current user within this organization."""
    return document_service.list_documents(
        db=db,
        organization_id=current_membership.organization_id,
        collection_id=collection_id,
        status_filter=status,
        search=search,
        skip=skip,
        limit=limit,
        only_published=False,
        uploader_id=current_membership.user_id,
    )


@router.post(
    "/{organization_id}/documents",
    response_model=DocumentMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    organization_id: UUID,
    file: UploadFile = File(..., description="The document file to upload"),
    collection_id: UUID = Form(..., description="Target collection ID"),
    name: str | None = Form(None, description="Optional custom display name"),
    description: str | None = Form(None, description="Optional document description"),
    tags: str | None = Form(None, description="Tags as JSON array or comma-separated string"),
    language: str = Form("en", description="Document language code"),
    expiry: datetime | None = Form(None, description="Optional expiry timestamp"),
    current_membership: OrganizationMembership = Depends(
        require_any_permission("documents.upload", "documents.manage")
    ),
    db: Session = Depends(get_db),
) -> DocumentMutationResponse:
    """Upload a new document with an initial version.
    
    Requires documents.upload or documents.manage permission.
    """
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must have a filename.",
        )

    content = await _read_file_content_safely(file)
    parsed_tags = _parse_tags(tags)

    doc_response = document_service.create_document(
        db=db,
        organization_id=current_membership.organization_id,
        user_id=current_membership.user_id,
        file_content=content,
        original_filename=file.filename,
        declared_mime=file.content_type,
        collection_id=collection_id,
        name=name,
        description=description,
        tags=parsed_tags,
        language=language,
        expiry=expiry,
    )

    return DocumentMutationResponse(
        message="Document uploaded successfully.",
        document=doc_response,
    )


@router.get(
    "/{organization_id}/documents/{document_id}",
    response_model=DocumentResponse,
)
def get_document(
    organization_id: UUID,
    document_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> DocumentResponse:
    """Retrieve document metadata.
    
    Requires documents.view permission. Non-published documents are only visible
    to the uploader, reviewers, or document managers.
    """
    doc = document_service.get_document(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
    )
    can_manage = (
        check_user_permission(db, current_membership, "documents.manage")
        or check_user_permission(db, current_membership, "organization.manage")
    )
    can_review = (
        check_user_permission(db, current_membership, "documents.review")
        or check_user_permission(db, current_membership, "documents.approve")
    )
    is_owner = (
        doc.created_by_user_id == current_membership.user_id
        and check_user_permission(db, current_membership, "documents.upload")
    )
    has_privileged_access = can_manage or can_review or is_owner

    if not can_manage and not is_owner:
        if not collection_service.is_collection_accessible(db, current_membership, doc.collection_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to the collection containing this document.",
            )

    return document_service._to_document_response(doc, for_privileged=has_privileged_access)


@router.patch(
    "/{organization_id}/documents/{document_id}",
    response_model=DocumentMutationResponse,
)
def update_document(
    organization_id: UUID,
    document_id: UUID,
    payload: DocumentMetadataUpdate,
    current_membership: OrganizationMembership = Depends(
        require_any_permission("documents.manage", "documents.upload")
    ),
    db: Session = Depends(get_db),
) -> DocumentMutationResponse:
    """Update editable metadata of an active document.
    
    Authorized document managers (documents.manage) can update any document in their organization.
    Document owners (creators) with documents.upload can update their own documents.
    """
    doc = document_service.get_document(db, current_membership.organization_id, document_id)
    if doc.approval_status in ("submitted", "under_review"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot update metadata while document is in an active review cycle (status: {doc.approval_status}). Wait for review completion or reject/withdraw first.",
        )
    can_manage = check_user_permission(db, current_membership, "documents.manage")
    if not can_manage:
        if doc.created_by_user_id != current_membership.user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to edit this document. Only the document owner or an authorized document manager can update metadata.",
            )

    doc_response = document_service.update_document_metadata(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        update_data=payload,
        current_user_id=current_membership.user_id,
    )
    return DocumentMutationResponse(
        message="Document updated successfully.",
        document=doc_response,
    )


@router.post(
    "/{organization_id}/documents/{document_id}/replace",
    response_model=DocumentMutationResponse,
)
async def replace_document(
    organization_id: UUID,
    document_id: UUID,
    file: UploadFile = File(..., description="The replacement file"),
    current_membership: OrganizationMembership = Depends(
        require_any_permission("documents.upload", "documents.manage")
    ),
    db: Session = Depends(get_db),
) -> DocumentMutationResponse:
    """Replace content of an active document, creating a new version.
    
    Authorized document managers (documents.manage) can replace any document in their organization.
    Document owners (creators) with documents.upload can replace their own documents.
    """
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Replacement file must have a filename.",
        )

    doc = document_service.get_document(db, current_membership.organization_id, document_id)
    if doc.approval_status in ("submitted", "under_review"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot update metadata while document is in an active review cycle (status: {doc.approval_status}). Wait for review completion or reject/withdraw first.",
        )
    can_manage = check_user_permission(db, current_membership, "documents.manage")
    if not can_manage:
        if doc.created_by_user_id != current_membership.user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to replace this document. Only the document owner or an authorized document manager can replace content.",
            )

    content = await _read_file_content_safely(file)
    doc_response = document_service.replace_document_content(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        user_id=current_membership.user_id,
        file_content=content,
        original_filename=file.filename,
        declared_mime=file.content_type,
    )

    return DocumentMutationResponse(
        message="Document content replaced successfully.",
        document=doc_response,
    )


@router.post(
    "/{organization_id}/documents/{document_id}/archive",
    response_model=DocumentArchiveResponse,
)
def archive_document(
    organization_id: UUID,
    document_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.manage")
    ),
    db: Session = Depends(get_db),
) -> DocumentArchiveResponse:
    """Archive a document.
    
    Requires documents.manage permission.
    """
    doc_response = document_service.archive_document(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        current_user_id=current_membership.user_id,
    )
    return DocumentArchiveResponse(
        message="Document archived successfully.",
        id=doc_response.id,
        status=doc_response.status,
    )


@router.post(
    "/{organization_id}/documents/{document_id}/restore",
    response_model=DocumentArchiveResponse,
)
def restore_document(
    organization_id: UUID,
    document_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.manage")
    ),
    db: Session = Depends(get_db),
) -> DocumentArchiveResponse:
    """Restore an archived document to active status.
    
    Requires documents.manage permission.
    """
    doc_response = document_service.restore_document(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        current_user_id=current_membership.user_id,
    )
    return DocumentArchiveResponse(
        message="Document restored successfully.",
        id=doc_response.id,
        status=doc_response.status,
    )


@router.delete(
    "/{organization_id}/documents/{document_id}",
    status_code=status.HTTP_200_OK,
)
def delete_document(
    organization_id: UUID,
    document_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_any_permission("documents.delete", "documents.manage")
    ),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Delete a document and clean up its stored files.
    
    Lifecycle & Ownership rules:
    - Documents in an active review cycle (submitted / under_review) cannot be deleted (returns 409 Conflict).
    - Authorized managers with documents.manage can delete documents in allowed lifecycles.
    - Document owners (creators) with documents.upload or documents.delete can delete their own documents.
    - Approved or published organizational assets require documents.manage to delete permanently.
    - Other users without documents.manage cannot delete another user's document.
    """
    doc = document_service.get_document(db, current_membership.organization_id, document_id)

    # 1. Check lifecycle conflict: cannot delete during active review
    if doc.approval_status in ("submitted", "under_review"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete document while it is in an active review cycle (status: {doc.approval_status}). Please wait for review completion or withdraw the request.",
        )

    can_manage = check_user_permission(db, current_membership, "documents.manage")

    # 2. Check ownership if caller does not have documents.manage
    if not can_manage:
        if doc.created_by_user_id != current_membership.user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to delete this document. Only the document owner or an authorized document manager can delete documents.",
            )
        # 3. Approved or published assets require management permission to permanently remove
        if doc.approval_status in ("approved", "published"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only authorized document managers can delete approved or published organizational knowledge assets. You may archive the document instead.",
            )

    document_service.delete_document(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        current_user_id=current_membership.user_id,
    )
    return {
        "message": "Document deleted successfully.",
        "id": str(document_id),
    }


@router.get(
    "/{organization_id}/documents/{document_id}/content",
)
def get_document_content(
    organization_id: UUID,
    document_id: UUID,
    download: bool = Query(False, description="Whether to trigger download disposition"),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> Response:
    """Retrieve protected document file content.
    
    Requires documents.view permission and organization scope validation.
    Downloading document binaries additionally requires documents.download permission.
    Non-published documents are only accessible to the original uploader, authorized reviewers, or document managers.
    """
    doc = document_service.get_document(db, current_membership.organization_id, document_id)

    can_manage = check_user_permission(db, current_membership, "documents.manage")
    can_review = (
        check_user_permission(db, current_membership, "documents.review")
        or check_user_permission(db, current_membership, "documents.approve")
    )
    is_owner = (
        doc.created_by_user_id == current_membership.user_id
        and check_user_permission(db, current_membership, "documents.upload")
    )
    has_privileged_access = can_manage or can_review or is_owner

    # If document has never been published, ordinary users cannot retrieve content
    is_published = (
        doc.approval_status == "published"
        or doc.published_version_id is not None
        or doc.active_knowledge_version_id is not None
    )
    if not has_privileged_access and not is_published:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found or content not published.",
        )

    if not has_privileged_access:
        if not collection_service.is_collection_accessible(db, current_membership, doc.collection_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to the collection containing this document.",
            )

    if download:
        if not check_user_permission(db, current_membership, "documents.download"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to download document files.",
            )

    content, mime_type, filename = document_service.get_document_content(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        allow_draft_fallback=has_privileged_access,
    )

    disposition_type = "attachment" if download else "inline"
    headers = {
        "Content-Disposition": f'{disposition_type}; filename="{filename}"',
        "Content-Type": mime_type,
    }
    return Response(
        content=content,
        media_type=mime_type,
        headers=headers,
    )


@router.get(
    "/{organization_id}/documents/{document_id}/versions",
    response_model=DocumentVersionListResponse,
)
def list_document_versions(
    organization_id: UUID,
    document_id: UUID,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    active_collections_only: bool = Query(
        False,
        description="When true, exclude documents belonging to archived collections",
    ),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> DocumentVersionListResponse:
    """List historical versions of a document.
    
    Requires documents.view permission. Non-published documents and draft versions
    are restricted to authorized uploaders, reviewers, or managers.
    """
    doc = document_service.get_document(db, current_membership.organization_id, document_id)
    can_manage = check_user_permission(db, current_membership, "documents.manage")
    can_review = (
        check_user_permission(db, current_membership, "documents.review")
        or check_user_permission(db, current_membership, "documents.approve")
    )
    is_owner = (
        doc.created_by_user_id == current_membership.user_id
        and check_user_permission(db, current_membership, "documents.upload")
    )
    has_privileged_access = can_manage or can_review or is_owner

    is_published = (
        doc.approval_status == "published"
        or doc.published_version_id is not None
        or doc.active_knowledge_version_id is not None
    )
    if not has_privileged_access and not is_published:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )

    return document_service.list_document_versions(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        skip=skip,
        limit=limit,
        only_published=not has_privileged_access,
    )


@router.get(
    "/{organization_id}/documents/{document_id}/versions/{version_id}",
    response_model=DocumentVersionResponse,
)
def get_document_version(
    organization_id: UUID,
    document_id: UUID,
    version_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> DocumentVersionResponse:
    """Retrieve metadata of a specific document version.
    
    Requires documents.view permission.
    """
    doc = document_service.get_document(db, current_membership.organization_id, document_id)
    can_manage = check_user_permission(db, current_membership, "documents.manage")
    can_review = (
        check_user_permission(db, current_membership, "documents.review")
        or check_user_permission(db, current_membership, "documents.approve")
    )
    is_owner = (
        doc.created_by_user_id == current_membership.user_id
        and check_user_permission(db, current_membership, "documents.upload")
    )
    has_privileged_access = can_manage or can_review or is_owner

    is_published = (
        doc.approval_status == "published"
        or doc.published_version_id is not None
        or doc.active_knowledge_version_id is not None
    )
    if not has_privileged_access and not is_published:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )

    return document_service.get_document_version(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        version_id=version_id,
        only_published=not has_privileged_access,
    )


@router.get(
    "/{organization_id}/documents/{document_id}/versions/{version_id}/content",
)
def get_document_version_content(
    organization_id: UUID,
    document_id: UUID,
    version_id: UUID,
    download: bool = Query(False, description="Whether to trigger download disposition"),
    current_membership: OrganizationMembership = Depends(
        require_permission("documents.view")
    ),
    db: Session = Depends(get_db),
) -> Response:
    """Retrieve protected historical document version file content.
    
    Requires documents.view permission and organization scope validation.
    Downloading document binaries additionally requires documents.download permission.
    Unapproved versions are accessible only to the uploader, reviewers, or managers.
    """
    doc = document_service.get_document(db, current_membership.organization_id, document_id)

    can_manage = check_user_permission(db, current_membership, "documents.manage")
    can_review = (
        check_user_permission(db, current_membership, "documents.review")
        or check_user_permission(db, current_membership, "documents.approve")
    )
    is_owner = (
        doc.created_by_user_id == current_membership.user_id
        and check_user_permission(db, current_membership, "documents.upload")
    )
    has_privileged_access = can_manage or can_review or is_owner

    if download:
        if not check_user_permission(db, current_membership, "documents.download"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to download document files.",
            )

    content, mime_type, filename = document_service.get_document_version_content(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        version_id=version_id,
        allow_unapproved=has_privileged_access,
    )

    disposition_type = "attachment" if download else "inline"
    headers = {
        "Content-Disposition": f'{disposition_type}; filename="{filename}"',
        "Content-Type": mime_type,
    }
    return Response(
        content=content,
        media_type=mime_type,
        headers=headers,
    )


@router.post(
    "/{organization_id}/documents/{document_id}/versions/{version_id}/restore",
    response_model=DocumentMutationResponse,
)
def restore_document_version(
    organization_id: UUID,
    document_id: UUID,
    version_id: UUID,
    current_membership: OrganizationMembership = Depends(
        require_any_permission("documents.manage", "documents.upload")
    ),
    db: Session = Depends(get_db),
) -> DocumentMutationResponse:
    """Restore a historical version to become the new current version.
    
    Creates a new version record copying the historical binary, ensuring full
    auditability without destroying or mutating previous versions.
    Authorized document managers (documents.manage) can restore versions for any document.
    Document owners (creators) with documents.upload can restore versions for their own documents.
    """
    doc = document_service.get_document(db, current_membership.organization_id, document_id)
    if doc.approval_status in ("submitted", "under_review"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot restore version while document is in an active review cycle (status: {doc.approval_status}). Wait for review completion or reject/withdraw first.",
        )

    can_manage = check_user_permission(db, current_membership, "documents.manage")
    if not can_manage:
        if doc.created_by_user_id != current_membership.user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to restore versions for this document. Only the document owner or an authorized document manager can restore versions.",
            )

    doc_response = document_service.restore_document_version_as_current(
        db=db,
        organization_id=current_membership.organization_id,
        document_id=document_id,
        version_id=version_id,
        user_id=current_membership.user_id,
    )
    return DocumentMutationResponse(
        message=f"Document successfully restored to selected version (now Version {doc_response.current_version_number}).",
        document=doc_response,
    )
