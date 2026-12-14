"""Comprehensive API tests for Document Core (Module 7).

Verifies:
- Core persistence and CRUD (PDF & multiple file types, checksum, initial version, current version pointer)
- File intake & validation (extension allowlist, magic bytes spoofing check, empty file, size limit, filename sanitization)
- Storage abstraction, opaque keys, and compensation rollback on failure
- Content replacement (increments version, preserves historical version file)
- Operational lifecycle (active, archived, update/replace restrictions on archived)
- Deletion policy (database cascade followed by storage cleanup)
- Protected content delivery (documents.view required, inline vs attachment disposition)
- RBAC permission enforcement (documents.view, documents.manage, system & custom roles, 401/403)
- Multi-tenancy isolation across organizations (list, get, patch, replace, archive, delete, content retrieval)
- Cross-tenant collection assignment rejection
"""

from datetime import datetime, timezone
import io
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
import uuid

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.storage import get_storage_backend, reset_storage_backend
from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.department import Department, DepartmentStatus
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.organization import Organization, OrganizationStatus
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole
from app.models.user import User, UserStatus
from tests.members_test_support import (
    OrganizationApiTestCase,
    TestSessionLocal,
)


# Minimal valid file contents for tests
VALID_PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
VALID_PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"
VALID_DOCX_BYTES = b"PK\x03\x04\x14\x00\x00\x00\x08\x00test docx content"
VALID_TXT_BYTES = b"Simple plain text file for testing."


class DocumentsApiTests(OrganizationApiTestCase):
    """Document endpoints test suite exercising HTTP API, storage, and database."""

    def _clear_test_data(self) -> None:
        """Wipe documents, versions, collections, and departments before memberships."""
        db = TestSessionLocal()
        try:
            db.execute(text("DELETE FROM document_review_events"))
            db.execute(text("DELETE FROM document_reviews"))
            db.execute(text("DELETE FROM document_versions"))
            db.execute(text("DELETE FROM documents"))
            db.execute(text("DELETE FROM collections"))
            db.execute(text("DELETE FROM department_memberships"))
            db.execute(text("DELETE FROM departments"))
            db.commit()
        finally:
            db.close()
        super()._clear_test_data()

    def setUp(self) -> None:
        super().setUp()

        # Isolate storage in a dedicated test directory
        self.test_storage_dir = Path("storage_data/test_documents").resolve()
        self.test_storage_dir.mkdir(parents=True, exist_ok=True)
        self._orig_storage_root = settings.storage_local_root
        settings.storage_local_root = str(self.test_storage_dir)
        reset_storage_backend()

        # Create primary organization and system roles
        self.organization = self._create_organization("Alpha Corp")
        self._create_all_system_roles(self.organization)

        # Seed default test actors
        self.owner_user, self.owner_membership = self._create_owner(
            self.organization, email="doc_owner@example.com"
        )
        self.admin_user = self._create_user("doc_admin@example.com")
        self.admin_membership = self._create_membership(
            self.admin_user, self.organization, role_name="admin"
        )
        self.member_user = self._create_user("doc_member@example.com")
        self.member_membership = self._create_membership(
            self.member_user, self.organization, role_name="member"
        )
        self.viewer_user = self._create_user("doc_viewer@example.com")
        self.viewer_membership = self._create_membership(
            self.viewer_user, self.organization, role_name="viewer"
        )

        # Create primary collection in organization
        self.collection = self._create_collection(
            organization=self.organization,
            owner=self.owner_user,
            name="Primary Knowledge Shelf",
        )

        # Other organization and actor for tenant isolation tests
        self.other_organization = self._create_organization("Beta Tenant")
        self._create_all_system_roles(self.other_organization)
        self.other_owner_user, self.other_owner_membership = self._create_owner(
            self.other_organization, email="other_owner@example.com"
        )
        self.other_collection = self._create_collection(
            organization=self.other_organization,
            owner=self.other_owner_user,
            name="Beta Knowledge Shelf",
        )

        self.db.commit()

    def tearDown(self) -> None:
        settings.storage_local_root = self._orig_storage_root
        reset_storage_backend()
        if self.test_storage_dir.exists():
            shutil.rmtree(self.test_storage_dir, ignore_errors=True)
        super().tearDown()

    def _create_collection(
        self,
        organization: Organization,
        owner: User,
        name: str = "Test Collection",
    ) -> Collection:
        col = Collection(
            organization_id=organization.id,
            owner_id=owner.id,
            name=name,
            description="Test collection description",
            tags=["test"],
            status=CollectionStatus.ACTIVE,
            visibility=CollectionVisibility.INTERNAL,
        )
        self.db.add(col)
        self.db.commit()
        self.db.refresh(col)
        return col

    def _upload_test_document(
        self,
        filename: str = "report.pdf",
        content: bytes = VALID_PDF_BYTES,
        collection_id: uuid.UUID | None = None,
        organization: Organization | None = None,
        name: str | None = "Quarterly Report",
        description: str | None = "Q3 financial summary",
        tags: str | None = "finance, quarterly",
        language: str = "en",
        user: User | None = None,
    ):
        """Helper to upload a document via API."""
        acting_user = user or self.owner_user
        self._authenticate(acting_user)

        target_org = organization or self.organization
        target_col_id = collection_id or self.collection.id
        files = {"file": (filename, io.BytesIO(content), "application/pdf")}
        data = {
            "collection_id": str(target_col_id),
            "name": name or "",
            "description": description or "",
            "tags": tags or "",
            "language": language,
        }

        return self.client.post(
            f"/organizations/{target_org.id}/documents",
            files=files,
            data=data,
        )

    def _set_current_user(self, user: User) -> None:
        self._authenticate(user)

    def _upload_document(
        self,
        content: bytes = VALID_PDF_BYTES,
        filename: str = "report.pdf",
        collection_id: uuid.UUID | None = None,
        organization: Organization | None = None,
        name: str | None = "Quarterly Report",
    ):
        return self._upload_test_document(
            filename=filename,
            content=content,
            collection_id=collection_id,
            organization=organization,
            name=name,
        )

    def _replace_document(self, doc_id: str | uuid.UUID, content: bytes, filename: str):
        mime = "application/pdf" if filename.endswith(".pdf") else "image/png"
        files = {"file": (filename, io.BytesIO(content), mime)}
        return self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files=files,
        )

    def _get_version_file_location(self, version_id: uuid.UUID) -> str:
        db = TestSessionLocal()
        try:
            ver = db.get(DocumentVersion, version_id)
            if not ver:
                raise ValueError(f"DocumentVersion {version_id} not found")
            return ver.file_location
        finally:
            db.close()

    def _add_membership(
        self,
        user: User,
        organization: Organization,
        role_id: uuid.UUID | None = None,
    ) -> OrganizationMembership:
        mem = OrganizationMembership(
            user_id=user.id,
            organization_id=organization.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=role_id,
        )
        self.db.add(mem)
        self.db.commit()
        return mem

    def _publish_doc_for_test(self, doc_id: str | uuid.UUID) -> None:
        db = TestSessionLocal()
        try:
            doc = db.get(Document, uuid.UUID(str(doc_id)))
            if doc:
                doc.approval_status = "published"
                doc.published_version_id = doc.current_version_id
                doc.active_knowledge_version_id = doc.current_version_id
                for v in doc.versions:
                    v.approval_status = "published"
                db.commit()
        finally:
            db.close()


    # =========================================================================
    # A. Core Persistence, CRUD, and Storage Verification
    # =========================================================================

    def test_upload_valid_pdf_persists_document_and_initial_version(self) -> None:
        response = self._upload_test_document(
            filename="financial_summary.pdf",
            content=VALID_PDF_BYTES,
            name="Financial Summary 2026",
            description="Detailed financial report",
            tags="finance, 2026",
        )
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["message"], "Document uploaded successfully.")

        doc_data = body["document"]
        doc_id = doc_data["id"]
        self.assertEqual(doc_data["name"], "Financial Summary 2026")
        self.assertEqual(doc_data["file_type"], "pdf")
        self.assertEqual(doc_data["status"], "active")
        self.assertEqual(doc_data["current_version_number"], 1)
        self.assertIsNotNone(doc_data["current_version_id"])
        self.assertEqual(doc_data["tags"], ["finance", "2026"])

        # Check version payload
        version_data = doc_data["current_version"]
        self.assertIsNotNone(version_data)
        self.assertEqual(version_data["version_number"], 1)
        self.assertEqual(version_data["file_name"], "financial_summary.pdf")
        self.assertEqual(version_data["file_size_bytes"], len(VALID_PDF_BYTES))
        self.assertEqual(version_data["file_type"], "pdf")
        self.assertEqual(version_data["mime_type"], "application/pdf")
        self.assertTrue(len(version_data["checksum"]) == 64)

        # Verify DB persistence directly
        db = TestSessionLocal()
        try:
            persisted = db.get(Document, uuid.UUID(doc_id))
            self.assertIsNotNone(persisted)
            self.assertEqual(persisted.name, "Financial Summary 2026")
            self.assertEqual(persisted.current_version_number, 1)

            # Verify initial version record
            self.assertEqual(len(persisted.versions), 1)
            v = persisted.versions[0]
            self.assertEqual(v.version_number, 1)
            self.assertEqual(v.checksum, version_data["checksum"])

            # Verify physical file in storage
            storage = get_storage_backend()
            self.assertTrue(storage.exists(v.file_location))
            retrieved = storage.retrieve(v.file_location)
            self.assertEqual(retrieved, VALID_PDF_BYTES)
        finally:
            db.close()

    def test_upload_supported_non_pdf_file_types(self) -> None:
        # PNG Image
        png_resp = self._upload_test_document(
            filename="diagram.png",
            content=VALID_PNG_BYTES,
            name="Architecture Diagram",
        )
        self.assertEqual(png_resp.status_code, 201)
        self.assertEqual(png_resp.json()["document"]["file_type"], "image")

        # DOCX Document
        docx_resp = self._upload_test_document(
            filename="handbook.docx",
            content=VALID_DOCX_BYTES,
            name="Company Handbook",
        )
        self.assertEqual(docx_resp.status_code, 201)
        self.assertEqual(docx_resp.json()["document"]["file_type"], "docx")

    def test_list_documents_filtering_and_search(self) -> None:
        # Upload 2 documents
        self._upload_test_document(name="Alpha Architecture Spec")
        self._upload_test_document(name="Beta User Guide")

        self._authenticate(self.owner_user)

        # List all
        resp = self.client.get(f"/organizations/{self.organization.id}/documents")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["total"], 2)
        self.assertEqual(len(data["documents"]), 2)

        # Filter by collection
        resp_col = self.client.get(
            f"/organizations/{self.organization.id}/documents?collection_id={self.collection.id}"
        )
        self.assertEqual(resp_col.status_code, 200)
        self.assertEqual(resp_col.json()["total"], 2)

        # Filter by status
        resp_status = self.client.get(
            f"/organizations/{self.organization.id}/documents?status=active"
        )
        self.assertEqual(resp_status.status_code, 200)
        self.assertEqual(resp_status.json()["total"], 2)

        # Search term
        resp_search = self.client.get(
            f"/organizations/{self.organization.id}/documents?search=Architecture"
        )
        self.assertEqual(resp_search.status_code, 200)
        self.assertEqual(resp_search.json()["total"], 1)
        self.assertEqual(resp_search.json()["documents"][0]["name"], "Alpha Architecture Spec")

    def test_get_document_metadata_by_id(self) -> None:
        up = self._upload_test_document(name="Detail Test Document")
        doc_id = up.json()["document"]["id"]

        self._authenticate(self.owner_user)
        resp = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["id"], doc_id)
        self.assertEqual(resp.json()["name"], "Detail Test Document")

    def test_update_document_metadata(self) -> None:
        up = self._upload_test_document(name="Initial Name")
        doc_id = up.json()["document"]["id"]

        self._authenticate(self.owner_user)
        patch_payload = {
            "name": "Updated Name 2026",
            "description": "Updated Description",
            "tags": ["updated", "tags"],
            "language": "fr",
        }
        patch_resp = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json=patch_payload,
        )
        self.assertEqual(patch_resp.status_code, 200)
        doc = patch_resp.json()["document"]
        self.assertEqual(doc["name"], "Updated Name 2026")
        self.assertEqual(doc["description"], "Updated Description")
        self.assertEqual(doc["tags"], ["updated", "tags"])
        self.assertEqual(doc["language"], "fr")

        # Verify persistence after reload
        reload_resp = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}")
        self.assertEqual(reload_resp.json()["name"], "Updated Name 2026")

    def test_replace_document_content_creates_new_version(self) -> None:
        up = self._upload_test_document(name="Versioned Doc", content=VALID_PDF_BYTES)
        doc_id = up.json()["document"]["id"]
        v1_version_id = up.json()["document"]["current_version_id"]

        # Content for version 2 (PNG image)
        self._authenticate(self.owner_user)
        replace_files = {"file": ("new_diagram.png", io.BytesIO(VALID_PNG_BYTES), "image/png")}

        rep_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files=replace_files,
        )
        self.assertEqual(rep_resp.status_code, 200)
        rep_data = rep_resp.json()["document"]

        self.assertEqual(rep_data["current_version_number"], 2)
        self.assertNotEqual(rep_data["current_version_id"], v1_version_id)
        self.assertEqual(rep_data["file_type"], "image")

        # Verify DB and Storage: Both versions must exist!
        db = TestSessionLocal()
        try:
            persisted = db.get(Document, uuid.UUID(doc_id))
            self.assertEqual(len(persisted.versions), 2)
            v1 = [v for v in persisted.versions if v.version_number == 1][0]
            v2 = [v for v in persisted.versions if v.version_number == 2][0]

            storage = get_storage_backend()
            # V1 file intact
            self.assertTrue(storage.exists(v1.file_location))
            self.assertEqual(storage.retrieve(v1.file_location), VALID_PDF_BYTES)

            # V2 file intact
            self.assertTrue(storage.exists(v2.file_location))
            self.assertEqual(storage.retrieve(v2.file_location), VALID_PNG_BYTES)
        finally:
            db.close()

    def test_archive_document_and_restrictions(self) -> None:
        up = self._upload_test_document(name="Doc to Archive")
        doc_id = up.json()["document"]["id"]

        self._authenticate(self.owner_user)
        archive_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/archive"
        )
        self.assertEqual(archive_resp.status_code, 200)
        self.assertEqual(archive_resp.json()["status"], "archived")

        # Idempotent re-archive succeeds
        re_archive = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/archive"
        )
        self.assertEqual(re_archive.status_code, 200)

        # Cannot update metadata of archived document
        patch_resp = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json={"name": "Illegal Name Update"},
        )
        self.assertEqual(patch_resp.status_code, 400)
        self.assertIn("archived", patch_resp.json()["detail"].lower())

        # Cannot replace content of archived document
        replace_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("test.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
        )
        self.assertEqual(replace_resp.status_code, 400)
        self.assertIn("archived", replace_resp.json()["detail"].lower())

    def test_delete_document_cleans_up_db_and_storage(self) -> None:
        up = self._upload_test_document(name="Doc to Delete", content=VALID_PDF_BYTES)
        doc_id = up.json()["document"]["id"]

        # Replace once so we have 2 version files to delete
        self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("v2.png", io.BytesIO(VALID_PNG_BYTES), "image/png")},
        )

        db = TestSessionLocal()
        try:
            persisted = db.get(Document, uuid.UUID(doc_id))
            file_locations = [v.file_location for v in persisted.versions]
            self.assertEqual(len(file_locations), 2)
            storage = get_storage_backend()
            for loc in file_locations:
                self.assertTrue(storage.exists(loc))
        finally:
            db.close()

        # Delete document via API
        self._authenticate(self.owner_user)
        del_resp = self.client.delete(f"/organizations/{self.organization.id}/documents/{doc_id}")
        self.assertEqual(del_resp.status_code, 200)

        # Verify DB rows gone
        db = TestSessionLocal()
        try:
            self.assertIsNone(db.get(Document, uuid.UUID(doc_id)))
            self.assertEqual(
                db.execute(
                    text("SELECT count(*) FROM document_versions WHERE document_id = :did"),
                    {"did": doc_id},
                ).scalar(),
                0,
            )
            # Verify storage files deleted
            storage = get_storage_backend()
            for loc in file_locations:
                self.assertFalse(storage.exists(loc))
        finally:
            db.close()

    def test_retrieve_document_content_inline_and_download(self) -> None:
        up = self._upload_test_document(
            filename="secure_manual.pdf", content=VALID_PDF_BYTES
        )
        doc_id = up.json()["document"]["id"]

        self._authenticate(self.owner_user)

        # Inline view
        resp_inline = self.client.get(
            f"/organizations/{self.organization.id}/documents/{doc_id}/content"
        )
        self.assertEqual(resp_inline.status_code, 200)
        self.assertEqual(resp_inline.content, VALID_PDF_BYTES)
        self.assertIn("inline", resp_inline.headers["content-disposition"])
        self.assertEqual(resp_inline.headers["content-type"], "application/pdf")

        # Attachment download
        resp_dl = self.client.get(
            f"/organizations/{self.organization.id}/documents/{doc_id}/content?download=true"
        )
        self.assertEqual(resp_dl.status_code, 200)
        self.assertIn("attachment", resp_dl.headers["content-disposition"])
        self.assertIn("secure_manual.pdf", resp_dl.headers["content-disposition"])

    # =========================================================================
    # B. Input & Storage Validation
    # =========================================================================

    def test_unsupported_file_extension_rejected(self) -> None:
        resp = self._upload_test_document(
            filename="malicious.exe", content=b"MZ\x90\x00executable content"
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("unsupported file extension", resp.json()["detail"].lower())

    def test_spoofed_pdf_magic_bytes_rejected(self) -> None:
        resp = self._upload_test_document(
            filename="fake.pdf", content=b"NOT A REAL PDF FILE HEADER"
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("invalid header", resp.json()["detail"].lower())

    def test_empty_file_rejected(self) -> None:
        resp = self._upload_test_document(filename="empty.pdf", content=b"")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("empty", resp.json()["detail"].lower())

    def test_oversized_file_rejected(self) -> None:
        # Temporarily set max size to 10 bytes for test
        with patch.object(settings, "max_upload_file_size_bytes", 10):
            resp = self._upload_test_document(
                filename="big.pdf", content=VALID_PDF_BYTES
            )
            self.assertEqual(resp.status_code, 400)
            self.assertIn("maximum allowed size", resp.json()["detail"].lower())

    def test_upload_to_nonexistent_collection_rejected(self) -> None:
        fake_col_id = uuid.uuid4()
        resp = self._upload_test_document(collection_id=fake_col_id)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("collection does not exist", resp.json()["detail"].lower())

    def test_filename_path_traversal_sanitized_safely(self) -> None:
        resp = self._upload_test_document(
            filename="../../../etc/passwd.pdf", content=VALID_PDF_BYTES
        )
        self.assertEqual(resp.status_code, 201)
        doc = resp.json()["document"]
        # Filename stored in version must be sanitized to "passwd.pdf", not "../../"
        self.assertEqual(doc["current_version"]["file_name"], "passwd.pdf")

    # =========================================================================
    # C. RBAC Authorization
    # =========================================================================

    def test_unauthenticated_request_rejected(self) -> None:
        self.client.cookies.clear()
        resp = self.client.get(f"/organizations/{self.organization.id}/documents")
        self.assertEqual(resp.status_code, 401)

    def test_viewer_can_read_and_download_but_cannot_manage(self) -> None:
        up = self._upload_test_document(name="Viewer Read Doc")
        doc_id = up.json()["document"]["id"]
        self._publish_doc_for_test(doc_id)

        self._authenticate(self.viewer_user)

        # Viewer can list
        list_resp = self.client.get(f"/organizations/{self.organization.id}/documents")
        self.assertEqual(list_resp.status_code, 200)

        # Viewer can get details
        get_resp = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}")
        self.assertEqual(get_resp.status_code, 200)

        # Viewer can download content
        content_resp = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content")
        self.assertEqual(content_resp.status_code, 200)

        # Viewer CANNOT upload
        up_resp = self._upload_test_document(user=self.viewer_user)
        self.assertEqual(up_resp.status_code, 403)

        # Viewer CANNOT update metadata
        patch_resp = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json={"name": "Viewer Rename Attempt"},
        )
        self.assertEqual(patch_resp.status_code, 403)

        # Viewer CANNOT replace
        rep_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("v2.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
        )
        self.assertEqual(rep_resp.status_code, 403)

        # Viewer CANNOT archive
        arc_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/archive"
        )
        self.assertEqual(arc_resp.status_code, 403)

        # Viewer CANNOT delete
        del_resp = self.client.delete(f"/organizations/{self.organization.id}/documents/{doc_id}")
        self.assertEqual(del_resp.status_code, 403)

    def test_admin_has_full_documents_manage_permission(self) -> None:
        up = self._upload_test_document(name="Admin Manage Doc", user=self.admin_user)
        self.assertEqual(up.status_code, 201)
        doc_id = up.json()["document"]["id"]

        self._authenticate(self.admin_user)
        # Admin can update
        patch_resp = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json={"description": "Admin updated description"},
        )
        self.assertEqual(patch_resp.status_code, 200)

        # Admin can delete
        del_resp = self.client.delete(f"/organizations/{self.organization.id}/documents/{doc_id}")
        self.assertEqual(del_resp.status_code, 200)

    def test_custom_role_with_explicit_permissions(self) -> None:
        # Custom role with ONLY documents.view
        role_view_only = self._create_custom_role(
            self.organization,
            name="Doc Reviewer",
            permission_names=["organization.view", "documents.view"],
        )
        user_view = self._create_user("custom_view@example.com")
        mem_view = OrganizationMembership(
            user_id=user_view.id,
            organization_id=self.organization.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=role_view_only.id,
        )
        self.db.add(mem_view)
        self.db.commit()

        up = self._upload_test_document(name="Custom Role Test Doc")
        doc_id = up.json()["document"]["id"]

        self._authenticate(user_view)
        # Can view
        self.assertEqual(
            self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}").status_code,
            200,
        )
        # Cannot delete
        self.assertEqual(
            self.client.delete(f"/organizations/{self.organization.id}/documents/{doc_id}").status_code,
            403,
        )

    # =========================================================================
    # D. Multi-Tenancy & Cross-Tenant Resource Isolation
    # =========================================================================

    def test_cross_tenant_document_access_strictly_isolated(self) -> None:
        # Organization A doc
        up_a = self._upload_test_document(name="Org A Secret Document")
        doc_a_id = up_a.json()["document"]["id"]

        # User from Organization B attempts to access Org A's document
        self._authenticate(self.other_owner_user)

        # Org B cannot list Org A's documents (fails tenant membership check on Org A URL)
        resp_list = self.client.get(f"/organizations/{self.organization.id}/documents")
        self.assertEqual(resp_list.status_code, 403)

        # Org B querying its own URL with Org A's document ID returns 404
        resp_get = self.client.get(
            f"/organizations/{self.other_organization.id}/documents/{doc_a_id}"
        )
        self.assertEqual(resp_get.status_code, 404)

        # Org B cannot patch Org A's doc
        resp_patch = self.client.patch(
            f"/organizations/{self.other_organization.id}/documents/{doc_a_id}",
            json={"name": "Hacked Document"},
        )
        self.assertEqual(resp_patch.status_code, 404)

        # Org B cannot replace Org A's doc content
        resp_rep = self.client.post(
            f"/organizations/{self.other_organization.id}/documents/{doc_a_id}/replace",
            files={"file": ("v2.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
        )
        self.assertEqual(resp_rep.status_code, 404)

        # Org B cannot archive Org A's doc
        resp_arc = self.client.post(
            f"/organizations/{self.other_organization.id}/documents/{doc_a_id}/archive"
        )
        self.assertEqual(resp_arc.status_code, 404)

        # Org B cannot delete Org A's doc
        resp_del = self.client.delete(
            f"/organizations/{self.other_organization.id}/documents/{doc_a_id}"
        )
        self.assertEqual(resp_del.status_code, 404)

        # Org B cannot retrieve Org A's doc content
        resp_content = self.client.get(
            f"/organizations/{self.other_organization.id}/documents/{doc_a_id}/content"
        )
        self.assertEqual(resp_content.status_code, 404)

    def test_cannot_upload_document_using_another_organizations_collection(self) -> None:
        self._authenticate(self.owner_user)
        # Uploading to Org A using collection belonging to Org B
        files = {"file": ("cross_col.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")}
        data = {
            "collection_id": str(self.other_collection.id),
            "name": "Cross Tenant Collection Attempt",
        }
        resp = self.client.post(
            f"/organizations/{self.organization.id}/documents",
            files=files,
            data=data,
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("does not exist within this organization", resp.json()["detail"].lower())

    # =========================================================================
    # E. Collection Deletion & Filesystem Integrity (Check 3)
    # =========================================================================

    def test_delete_empty_collection_succeeds(self) -> None:
        empty_col = self._create_collection(
            organization=self.organization, owner=self.owner_user, name="Empty Shelf"
        )
        self._authenticate(self.owner_user)

        resp = self.client.delete(
            f"/organizations/{self.organization.id}/collections/{empty_col.id}"
        )
        self.assertEqual(resp.status_code, 204)
        # Verify collection is gone
        db = TestSessionLocal()
        try:
            self.assertIsNone(db.get(Collection, empty_col.id))
        finally:
            db.close()

    def test_delete_collection_containing_documents_prevented_by_default(self) -> None:
        target_col = self._create_collection(
            organization=self.organization, owner=self.owner_user, name="Protected Shelf"
        )
        up_resp = self._upload_test_document(
            name="Important Policy",
            collection_id=target_col.id,
            filename="policy.pdf",
            content=VALID_PDF_BYTES,
        )
        self.assertEqual(up_resp.status_code, 201)
        doc = up_resp.json()["document"]
        doc_id = uuid.UUID(doc["id"])
        file_loc = self._get_version_file_location(uuid.UUID(doc["current_version"]["id"]))

        storage = get_storage_backend()
        self.assertTrue(storage.exists(file_loc))

        # Attempt to delete collection without cascade
        self._authenticate(self.owner_user)
        resp = self.client.delete(
            f"/organizations/{self.organization.id}/collections/{target_col.id}"
        )
        # Must return 409 Conflict
        self.assertEqual(resp.status_code, 409)
        self.assertIn("contains 1 document", resp.json()["detail"])

        # Verify DB records and physical file are completely preserved
        db = TestSessionLocal()
        try:
            self.assertIsNotNone(db.get(Collection, target_col.id))
            self.assertIsNotNone(db.get(Document, doc_id))
        finally:
            db.close()
        self.assertTrue(storage.exists(file_loc))

    def test_delete_collection_with_documents_and_multiple_versions_cascade(self) -> None:
        target_col = self._create_collection(
            organization=self.organization, owner=self.owner_user, name="Multi Version Shelf"
        )
        # Upload doc
        up_resp = self._upload_test_document(
            name="Versioned Doc",
            collection_id=target_col.id,
            filename="v1.pdf",
            content=VALID_PDF_BYTES,
        )
        doc_id = uuid.UUID(up_resp.json()["document"]["id"])
        v1_loc = self._get_version_file_location(uuid.UUID(up_resp.json()["document"]["current_version"]["id"]))

        # Replace doc (creates v2)
        v2_pdf = VALID_PDF_BYTES + b"\n%extra v2 bytes"
        rep_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("v2.pdf", io.BytesIO(v2_pdf), "application/pdf")},
        )
        self.assertEqual(rep_resp.status_code, 200)
        v2_loc = self._get_version_file_location(uuid.UUID(rep_resp.json()["document"]["current_version"]["id"]))

        storage = get_storage_backend()
        self.assertTrue(storage.exists(v1_loc))
        self.assertTrue(storage.exists(v2_loc))

        # Also create a document in OTHER organization to verify it is NOT affected
        other_up = self._upload_test_document(
            name="Other Org Doc",
            collection_id=self.other_collection.id,
            user=self.other_owner_user,
            organization=self.other_organization,
        )
        other_doc_id = uuid.UUID(other_up.json()["document"]["id"])
        other_v_loc = self._get_version_file_location(uuid.UUID(other_up.json()["document"]["current_version"]["id"]))
        self.assertTrue(storage.exists(other_v_loc))

        # Delete collection with cascade=true
        self._authenticate(self.owner_user)
        del_resp = self.client.delete(
            f"/organizations/{self.organization.id}/collections/{target_col.id}?cascade=true"
        )
        self.assertEqual(del_resp.status_code, 204)

        # Verify DB records deleted
        db = TestSessionLocal()
        try:
            self.assertIsNone(db.get(Collection, target_col.id))
            self.assertIsNone(db.get(Document, doc_id))
            # Verify other org doc is completely intact in DB
            self.assertIsNotNone(db.get(Document, other_doc_id))
        finally:
            db.close()

        # Verify physical files cleaned up for deleted collection
        self.assertFalse(storage.exists(v1_loc))
        self.assertFalse(storage.exists(v2_loc))

        # Verify other org file is NOT touched
        self.assertTrue(storage.exists(other_v_loc))

    def test_delete_collection_cascade_db_failure_preserves_files(self) -> None:
        target_col = self._create_collection(
            organization=self.organization, owner=self.owner_user, name="Failure Test Shelf"
        )
        up_resp = self._upload_test_document(
            name="Doc To Keep",
            collection_id=target_col.id,
            filename="v1.pdf",
            content=VALID_PDF_BYTES,
        )
        v1_loc = self._get_version_file_location(uuid.UUID(up_resp.json()["document"]["current_version"]["id"]))
        storage = get_storage_backend()
        self.assertTrue(storage.exists(v1_loc))

        # Patch db.commit to simulate DB failure during collection deletion
        with patch.object(Session, "commit", side_effect=RuntimeError("Simulated DB commit error")):
            with self.assertRaises(RuntimeError):
                from app.services.collection_service import delete_collection
                db = TestSessionLocal()
                try:
                    delete_collection(
                        db,
                        organization_id=self.organization.id,
                        collection_id=target_col.id,
                        cascade=True,
                    )
                finally:
                    db.close()

        # Physical file MUST still exist because DB commit failed
        self.assertTrue(storage.exists(v1_loc))

    # =========================================================================
    # F. File Size Limits & Custom Role Permission Flow (Check 1 & Check 4)
    # =========================================================================

    def test_upload_exceeding_max_file_size_rejected(self) -> None:
        self._authenticate(self.owner_user)
        # Patch max_upload_file_size_bytes to a small value (100 bytes)
        with patch.object(settings, "max_upload_file_size_bytes", 100):
            files = {"file": ("large.pdf", io.BytesIO(b"%PDF-" + b"x" * 200), "application/pdf")}
            data = {"collection_id": str(self.collection.id)}
            resp = self.client.post(
                f"/organizations/{self.organization.id}/documents",
                files=files,
                data=data,
            )
            self.assertEqual(resp.status_code, 400)
            self.assertIn("exceeds maximum allowed size", resp.json()["detail"].lower())

    def test_member_role_has_view_only_access(self) -> None:
        up = self._upload_test_document(name="Member View Only Doc")
        doc_id = up.json()["document"]["id"]
        self._publish_doc_for_test(doc_id)

        self._authenticate(self.member_user)

        # Member can list
        self.assertEqual(
            self.client.get(f"/organizations/{self.organization.id}/documents").status_code,
            200,
        )
        # Member can get details
        self.assertEqual(
            self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}").status_code,
            200,
        )
        # Member can view content
        self.assertEqual(
            self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content").status_code,
            200,
        )
        # Member CANNOT upload
        up_resp = self._upload_test_document(user=self.member_user)
        self.assertEqual(up_resp.status_code, 403)

        # Member CANNOT patch
        self.assertEqual(
            self.client.patch(
                f"/organizations/{self.organization.id}/documents/{doc_id}",
                json={"name": "Member Renamed"},
            ).status_code,
            403,
        )
        # Member CANNOT replace
        self.assertEqual(
            self.client.post(
                f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
                files={"file": ("v2.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
            ).status_code,
            403,
        )
        # Member CANNOT archive
        self.assertEqual(
            self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/archive").status_code,
            403,
        )
        # Member CANNOT delete
        self.assertEqual(
            self.client.delete(f"/organizations/{self.organization.id}/documents/{doc_id}").status_code,
            403,
        )

    def test_custom_role_with_documents_manage_can_perform_all_mutations(self) -> None:
        # Custom role with documents.view and documents.manage
        role_manage = self._create_custom_role(
            self.organization,
            name="Document Specialist",
            permission_names=["organization.view", "documents.view", "documents.manage"],
        )
        specialist_user = self._create_user("specialist@example.com")
        mem = OrganizationMembership(
            user_id=specialist_user.id,
            organization_id=self.organization.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=role_manage.id,
        )
        self.db.add(mem)
        self.db.commit()

        self._authenticate(specialist_user)

        # 1. Upload
        up_resp = self._upload_test_document(name="Specialist Doc", user=specialist_user)
        self.assertEqual(up_resp.status_code, 201)
        doc_id = up_resp.json()["document"]["id"]

        # 2. Update metadata
        patch_resp = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json={"description": "Updated by specialist"},
        )
        self.assertEqual(patch_resp.status_code, 200)

        # 3. Replace content
        rep_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("v2.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
        )
        self.assertEqual(rep_resp.status_code, 200)

        # 4. Archive
        arc_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/archive"
        )
        self.assertEqual(arc_resp.status_code, 200)

        # 5. Delete
        del_resp = self.client.delete(
            f"/organizations/{self.organization.id}/documents/{doc_id}"
        )
        self.assertEqual(del_resp.status_code, 200)

    def test_custom_role_with_documents_upload_alone(self) -> None:
        """Verify role with documents.upload alone can upload and replace, but cannot archive or delete."""
        role_uploader = self._create_custom_role(
            self.organization,
            name="Uploader Role",
            permission_names=["organization.view", "documents.view", "documents.upload"],
        )
        uploader_user = self._create_user("uploader@example.com")
        mem = OrganizationMembership(
            user_id=uploader_user.id,
            organization_id=self.organization.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=role_uploader.id,
        )
        self.db.add(mem)
        self.db.commit()

        self._authenticate(uploader_user)

        # 1. Upload succeeds with documents.upload alone
        up_resp = self._upload_test_document(name="Uploader Doc", user=uploader_user)
        self.assertEqual(up_resp.status_code, 201)
        doc_id = up_resp.json()["document"]["id"]

        # 2. Replace content succeeds with documents.upload
        rep_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("v2.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
        )
        self.assertEqual(rep_resp.status_code, 200)

        # 3. Archive is FORBIDDEN (requires documents.manage)
        arc_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/archive"
        )
        self.assertEqual(arc_resp.status_code, 403)

        # 4. Delete is FORBIDDEN without documents.delete or documents.manage
        del_resp = self.client.delete(
            f"/organizations/{self.organization.id}/documents/{doc_id}"
        )
        self.assertEqual(del_resp.status_code, 403)

    # =========================================================================
    # J. Restoration Lifecycle Tests (Phase 6)
    # =========================================================================

    def test_document_restore_lifecycle(self) -> None:
        """Verify archive -> restore lifecycle, mutation locks, and RBAC enforcement."""
        up_resp = self._upload_test_document(name="Lifecycle Doc")
        self.assertEqual(up_resp.status_code, 201)
        doc_id = up_resp.json()["document"]["id"]

        # 1. Archive document
        arc_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/archive"
        )
        self.assertEqual(arc_resp.status_code, 200)
        self.assertEqual(arc_resp.json()["status"], "archived")

        # 2. While archived, mutations are blocked
        patch_resp = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json={"name": "Attempted Name Change"},
        )
        self.assertEqual(patch_resp.status_code, 400)
        self.assertIn("archived", patch_resp.json()["detail"].lower())

        rep_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("v2.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
        )
        self.assertEqual(rep_resp.status_code, 400)
        self.assertIn("archived", rep_resp.json()["detail"].lower())

        # 3. Unauthorized user (member) cannot restore
        self._authenticate(self.member_user)
        mem_restore = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/restore"
        )
        self.assertEqual(mem_restore.status_code, 403)

        # 4. Authorized user (owner) restores document
        self._authenticate(self.owner_user)
        rest_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/restore"
        )
        self.assertEqual(rest_resp.status_code, 200)
        self.assertEqual(rest_resp.json()["message"], "Document restored successfully.")
        self.assertEqual(rest_resp.json()["status"], "active")

        # Verify document is active in detail GET
        detail = self.client.get(
            f"/organizations/{self.organization.id}/documents/{doc_id}"
        )
        self.assertEqual(detail.json()["status"], "active")

        # 5. Mutations succeed again after restoration
        patch_after = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json={"name": "Restored Active Doc"},
        )
        self.assertEqual(patch_after.status_code, 200)
        self.assertEqual(patch_after.json()["document"]["name"], "Restored Active Doc")

        # 6. Repeated restore is idempotent
        repeat_rest = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/restore"
        )
        self.assertEqual(repeat_rest.status_code, 200)
        self.assertEqual(repeat_rest.json()["status"], "active")

        # 7. Unauthenticated request rejected
        self.client.cookies.clear()
        unauth_rest = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/restore"
        )
        self.assertEqual(unauth_rest.status_code, 401)

        # 8. Cross-organization restore rejected with 404
        self._authenticate(self.other_owner_user)
        cross_rest = self.client.post(
            f"/organizations/{self.other_organization.id}/documents/{doc_id}/restore"
        )
        self.assertEqual(cross_rest.status_code, 404)

    # =========================================================================
    # K. Multi-Tenant Organization Owner/Member Separation (Phase 2 & 3)
    # =========================================================================

    def test_multi_organization_owner_and_member_role_separation(self) -> None:
        """Test exact scenario: One user has Owner in Org A and Member in Org B.
        
        Privileges and resources from Org A must NEVER authorize actions in Org B.
        """
        multi_user = self._create_user("multi_devil@example.com")

        # Owner in Org A (self.organization)
        owner_role = self.db.scalar(
            select(OrganizationRole).where(
                OrganizationRole.organization_id == self.organization.id,
                OrganizationRole.name == "owner",
            )
        )
        mem_a = OrganizationMembership(
            user_id=multi_user.id,
            organization_id=self.organization.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.OWNER,
            organization_role_id=owner_role.id,
        )
        self.db.add(mem_a)

        # Member in Org B (self.other_organization)
        member_role = self.db.scalar(
            select(OrganizationRole).where(
                OrganizationRole.organization_id == self.other_organization.id,
                OrganizationRole.name == "member",
            )
        )
        mem_b = OrganizationMembership(
            user_id=multi_user.id,
            organization_id=self.other_organization.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=member_role.id,
        )
        self.db.add(mem_b)
        self.db.commit()

        self._authenticate(multi_user)

        # 1. In Org A (where user is Owner): can upload
        up_a = self.client.post(
            f"/organizations/{self.organization.id}/documents",
            files={"file": ("org_a_doc.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
            data={"collection_id": str(self.collection.id), "name": "Org A Doc"},
        )
        self.assertEqual(up_a.status_code, 201)
        doc_a_id = up_a.json()["document"]["id"]

        # 2. In Org B (where user is Member):
        # Can view documents list in Org B
        list_b = self.client.get(f"/organizations/{self.other_organization.id}/documents")
        self.assertEqual(list_b.status_code, 200)

        # CANNOT upload in Org B (Member lacks documents.manage)
        up_b = self.client.post(
            f"/organizations/{self.other_organization.id}/documents",
            files={"file": ("org_b_doc.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
            data={"collection_id": str(self.other_collection.id), "name": "Org B Doc"},
        )
        self.assertEqual(up_b.status_code, 403)
        self.assertIn("permission", up_b.json()["detail"].lower())

        # CANNOT use Org A's collection ID in Org B upload attempt (rejected 403 or 400)
        up_cross_col = self.client.post(
            f"/organizations/{self.other_organization.id}/documents",
            files={"file": ("cross_col.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
            data={"collection_id": str(self.collection.id), "name": "Cross Col Doc"},
        )
        self.assertIn(up_cross_col.status_code, (400, 403))

        # CANNOT access Org A's document via Org B URL path
        get_cross = self.client.get(
            f"/organizations/{self.other_organization.id}/documents/{doc_a_id}"
        )
        self.assertEqual(get_cross.status_code, 404)

        # CANNOT retrieve Org A's document content via Org B URL path
        content_cross = self.client.get(
            f"/organizations/{self.other_organization.id}/documents/{doc_a_id}/content"
        )
        self.assertEqual(content_cross.status_code, 404)

        # CANNOT patch, replace, archive, restore, or delete Org A's document via Org B path
        self.assertEqual(
            self.client.patch(
                f"/organizations/{self.other_organization.id}/documents/{doc_a_id}",
                json={"name": "Hacked"},
            ).status_code,
            403,  # RBAC check on Org B membership rejects before reaching doc
        )
        self.assertEqual(
            self.client.delete(
                f"/organizations/{self.other_organization.id}/documents/{doc_a_id}"
            ).status_code,
            403,
        )

    # =========================================================================
    # L. Storage Backend Directory Anchoring Test (Phase 4)
    # =========================================================================

    def test_storage_backend_anchors_relative_paths(self) -> None:
        """Verify that relative storage roots resolve deterministically relative to backend root."""
        from app.core.storage import LocalStorageBackend
        backend = LocalStorageBackend("test_relative_storage_path")
        backend_root = Path(__file__).resolve().parent.parent
        expected_base = (backend_root / "test_relative_storage_path").resolve()
        self.assertEqual(backend.base_dir, expected_base)
        self.assertTrue(backend.base_dir.is_absolute())
        # Clean up created test folder
        if backend.base_dir.exists():
            shutil.rmtree(backend.base_dir, ignore_errors=True)

    # =========================================================================
    # M. Document Versioning & Version History Tests (Module 8)
    # =========================================================================

    def test_list_document_versions_lifecycle(self) -> None:
        """Verify versions list increments on replacement, orders descending, and identifies current version."""
        self._set_current_user(self.owner_user)

        # 1. Initial upload -> Version 1
        upload_res = self._upload_document(VALID_PDF_BYTES, "spec_v1.pdf")
        self.assertEqual(upload_res.status_code, 201)
        doc_id = upload_res.json()["document"]["id"]

        # List versions: exactly 1 version
        v_res1 = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions")
        self.assertEqual(v_res1.status_code, 200)
        v_data1 = v_res1.json()
        self.assertEqual(v_data1["total"], 1)
        self.assertEqual(len(v_data1["versions"]), 1)
        self.assertEqual(v_data1["versions"][0]["version_number"], 1)
        self.assertTrue(v_data1["versions"][0]["is_current"])
        v1_id = v_data1["versions"][0]["id"]
        self.assertEqual(v_data1["current_version_id"], v1_id)

        # 2. Replace content -> Version 2
        rep_v2_bytes = VALID_PDF_BYTES + b"\n%version 2 content"
        rep_res2 = self._replace_document(doc_id, rep_v2_bytes, "spec_v2.pdf")
        self.assertEqual(rep_res2.status_code, 200)

        # List versions: 2 versions, ordered descending [v2, v1]
        v_res2 = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions")
        self.assertEqual(v_res2.status_code, 200)
        v_data2 = v_res2.json()
        self.assertEqual(v_data2["total"], 2)
        self.assertEqual(len(v_data2["versions"]), 2)
        self.assertEqual(v_data2["versions"][0]["version_number"], 2)
        self.assertTrue(v_data2["versions"][0]["is_current"])
        self.assertEqual(v_data2["versions"][1]["version_number"], 1)
        self.assertFalse(v_data2["versions"][1]["is_current"])

        # 3. Replace content again -> Version 3
        rep_v3_bytes = VALID_PDF_BYTES + b"\n%version 3 content"
        rep_res3 = self._replace_document(doc_id, rep_v3_bytes, "spec_v3.pdf")
        self.assertEqual(rep_res3.status_code, 200)

        v_res3 = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions")
        self.assertEqual(v_res3.status_code, 200)
        v_data3 = v_res3.json()
        self.assertEqual(v_data3["total"], 3)
        self.assertEqual([v["version_number"] for v in v_data3["versions"]], [3, 2, 1])
        self.assertTrue(v_data3["versions"][0]["is_current"])
        self.assertFalse(v_data3["versions"][1]["is_current"])
        self.assertFalse(v_data3["versions"][2]["is_current"])

    def test_get_specific_version_metadata(self) -> None:
        """Verify retrieving metadata for a specific version."""
        self._set_current_user(self.owner_user)
        up = self._upload_document(VALID_PDF_BYTES, "original.pdf")
        doc_id = up.json()["document"]["id"]

        rep = self._replace_document(doc_id, VALID_PDF_BYTES + b"\n%v2", "replacement.pdf")
        doc = rep.json()["document"]

        # Fetch versions
        v_res = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions")
        versions = v_res.json()["versions"]
        v2 = versions[0]
        v1 = versions[1]

        # Get v1
        v1_detail = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1['id']}")
        self.assertEqual(v1_detail.status_code, 200)
        v1_data = v1_detail.json()
        self.assertEqual(v1_data["version_number"], 1)
        self.assertEqual(v1_data["file_name"], "original.pdf")
        self.assertFalse(v1_data["is_current"])
        self.assertIsNotNone(v1_data["checksum"])

        # Get v2
        v2_detail = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v2['id']}")
        self.assertEqual(v2_detail.status_code, 200)
        v2_data = v2_detail.json()
        self.assertEqual(v2_data["version_number"], 2)
        self.assertEqual(v2_data["file_name"], "replacement.pdf")
        self.assertTrue(v2_data["is_current"])

        # Non-existent version ID returns 404
        fake_vid = str(uuid.uuid4())
        self.assertEqual(
            self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{fake_vid}").status_code,
            404,
        )

    def test_get_historical_version_content(self) -> None:
        """Verify downloading the exact historical binary content of each version."""
        self._set_current_user(self.owner_user)
        content_v1 = VALID_PDF_BYTES
        content_v2 = VALID_PDF_BYTES + b"\n%distinct version 2 body"

        up = self._upload_document(content_v1, "v1.pdf")
        doc_id = up.json()["document"]["id"]

        self._replace_document(doc_id, content_v2, "v2.pdf")

        v_res = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions")
        v2_info, v1_info = v_res.json()["versions"][0], v_res.json()["versions"][1]

        # Current content endpoint returns v2
        cur_content = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content")
        self.assertEqual(cur_content.status_code, 200)
        self.assertEqual(cur_content.content, content_v2)

        # Historical version 1 content endpoint returns exact v1 bytes
        hist_v1 = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_info['id']}/content")
        self.assertEqual(hist_v1.status_code, 200)
        self.assertEqual(hist_v1.content, content_v1)
        self.assertIn("v1.pdf", hist_v1.headers.get("content-disposition", ""))

        # Historical version 2 content endpoint returns exact v2 bytes
        hist_v2 = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v2_info['id']}/content?download=true")
        self.assertEqual(hist_v2.status_code, 200)
        self.assertEqual(hist_v2.content, content_v2)
        self.assertIn("attachment", hist_v2.headers.get("content-disposition", ""))

    def test_restore_historical_version_as_current(self) -> None:
        """Verify restoring an older version creates a new version N+1 with the historical content."""
        self._set_current_user(self.owner_user)
        content_v1 = VALID_PDF_BYTES
        content_v2 = VALID_PDF_BYTES + b"\n%v2 changes"

        up = self._upload_document(content_v1, "v1.pdf")
        doc_id = up.json()["document"]["id"]
        self._replace_document(doc_id, content_v2, "v2.pdf")

        v_res = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions")
        v1_info = v_res.json()["versions"][1]

        # Restore v1
        restore_res = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_info['id']}/restore"
        )
        self.assertEqual(restore_res.status_code, 200)
        restored_doc = restore_res.json()["document"]

        # Creates Version 3
        self.assertEqual(restored_doc["current_version_number"], 3)

        # Check versions list: 3 versions total, v3 is current
        v_after = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions").json()
        self.assertEqual(v_after["total"], 3)
        self.assertEqual(v_after["versions"][0]["version_number"], 3)
        self.assertTrue(v_after["versions"][0]["is_current"])
        self.assertEqual(v_after["versions"][0]["checksum"], v1_info["checksum"])

        # Current content matches v1's content
        cur = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content")
        self.assertEqual(cur.content, content_v1)

        # Idempotent call to restore currently active version returns without creating another version
        v3_id = v_after["versions"][0]["id"]
        idem_res = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v3_id}/restore"
        )
        self.assertEqual(idem_res.status_code, 200)
        self.assertEqual(idem_res.json()["document"]["current_version_number"], 3)

    def test_restore_version_rejected_on_archived_document(self) -> None:
        """Verify that historical versions cannot be restored if document is archived."""
        self._set_current_user(self.owner_user)
        up = self._upload_document(VALID_PDF_BYTES, "test.pdf")
        doc_id = up.json()["document"]["id"]
        self._replace_document(doc_id, VALID_PDF_BYTES + b"\n%v2", "test2.pdf")

        # Archive doc
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/archive")

        v_res = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions").json()
        v1_id = v_res["versions"][1]["id"]

        # Attempt restore
        restore_res = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_id}/restore"
        )
        self.assertEqual(restore_res.status_code, 400)
        self.assertIn("archived", restore_res.json()["detail"].lower())

    def test_rbac_version_endpoints(self) -> None:
        """Verify role-based access control across version endpoints."""
        self._set_current_user(self.owner_user)
        up = self._upload_document(VALID_PDF_BYTES, "policy.pdf")
        doc_id = up.json()["document"]["id"]
        self._replace_document(doc_id, VALID_PDF_BYTES + b"\n%v2", "policy_v2.pdf")
        self._publish_doc_for_test(doc_id)

        v_res = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions").json()
        v1_id = v_res["versions"][1]["id"]

        # Switch to Member (has documents.view, lacks documents.manage)
        self._set_current_user(self.member_user)

        # Member CAN list versions
        m_list = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions")
        self.assertEqual(m_list.status_code, 200)
        self.assertEqual(m_list.json()["total"], 2)

        # Member CAN view specific version metadata
        m_get = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_id}")
        self.assertEqual(m_get.status_code, 200)

        # Member CAN download historical version content
        m_dl = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_id}/content")
        self.assertEqual(m_dl.status_code, 200)
        self.assertEqual(m_dl.content, VALID_PDF_BYTES)

        # Member CANNOT replace document
        m_rep = self._replace_document(doc_id, VALID_PDF_BYTES + b"\n%v3", "hack.pdf")
        self.assertEqual(m_rep.status_code, 403)

        # Member CANNOT restore historical version
        m_rest = self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_id}/restore")
        self.assertEqual(m_rest.status_code, 403)

        # Switch to Viewer (has documents.view)
        self._set_current_user(self.viewer_user)
        self.assertEqual(
            self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions").status_code,
            200,
        )
        self.assertEqual(
            self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_id}/restore").status_code,
            403,
        )

        # Unauthenticated request rejected
        self.client.cookies.clear()
        self.assertEqual(
            self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions").status_code,
            401,
        )

    def test_multi_tenant_isolation_on_versions(self) -> None:
        """Verify cross-tenant version listing, inspection, download, and restoration are strictly isolated."""
        self._set_current_user(self.owner_user)

        # Org A has Document A
        up_a = self._upload_document(VALID_PDF_BYTES, "org_a_doc.pdf")
        doc_a_id = up_a.json()["document"]["id"]
        self._replace_document(doc_a_id, VALID_PDF_BYTES + b"\n%v2", "org_a_v2.pdf")

        v_res_a = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_a_id}/versions").json()
        v1_a_id = v_res_a["versions"][1]["id"]

        # Org B actor (initialized in setUp())
        self._set_current_user(self.other_owner_user)

        # Org B user cannot list Org A document versions
        self.assertEqual(
            self.client.get(f"/organizations/{self.other_organization.id}/documents/{doc_a_id}/versions").status_code,
            404,
        )

        # Org B user cannot get Org A version metadata
        self.assertEqual(
            self.client.get(f"/organizations/{self.other_organization.id}/documents/{doc_a_id}/versions/{v1_a_id}").status_code,
            404,
        )

        # Org B user cannot download Org A version content
        self.assertEqual(
            self.client.get(f"/organizations/{self.other_organization.id}/documents/{doc_a_id}/versions/{v1_a_id}/content").status_code,
            404,
        )

        # Org B user cannot restore Org A version
        self.assertEqual(
            self.client.post(f"/organizations/{self.other_organization.id}/documents/{doc_a_id}/versions/{v1_a_id}/restore").status_code,
            404,
        )

        # Cross-document rejection: passing Org A version ID to Org B document
        up_b = self.client.post(
            f"/organizations/{self.other_organization.id}/documents",
            files={"file": ("b.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
            data={"collection_id": str(self.other_collection.id), "name": "Doc B"},
        )
        doc_b_id = up_b.json()["document"]["id"]

        self.assertEqual(
            self.client.get(f"/organizations/{self.other_organization.id}/documents/{doc_b_id}/versions/{v1_a_id}").status_code,
            404,
        )
        self.assertEqual(
            self.client.post(f"/organizations/{self.other_organization.id}/documents/{doc_b_id}/versions/{v1_a_id}/restore").status_code,
            404,
        )

    def test_replace_rollback_when_database_fails_after_storage(self) -> None:
        """Verify that if database commit fails during replacement, DB rolls back and new file is deleted from storage."""
        self._set_current_user(self.owner_user)

        up = self._upload_document(VALID_PDF_BYTES, "initial.pdf")
        self.assertEqual(up.status_code, 201)
        doc_id = up.json()["document"]["id"]
        v1_id = up.json()["document"]["current_version_id"]

        storage = get_storage_backend()
        v1_location = self._get_version_file_location(uuid.UUID(v1_id))
        self.assertTrue(storage.exists(v1_location))

        stored_keys = []
        original_store = storage.store

        def store_spy(*args, **kwargs):
            key = original_store(*args, **kwargs)
            stored_keys.append(key)
            return key

        real_commit = Session.commit

        def failing_commit(session_self):
            if stored_keys:
                raise RuntimeError("Simulated DB Crash during replace commit")
            return real_commit(session_self)

        with patch.object(storage, "store", side_effect=store_spy), \
             patch("sqlalchemy.orm.Session.commit", failing_commit):
            rep = self._replace_document(doc_id, VALID_PDF_BYTES + b"\n%v2", "attempt_v2.pdf")
            self.assertEqual(rep.status_code, 500)
            self.assertIn("previous version preserved", rep.json()["detail"].lower())

        # Verify new file was deleted by compensation
        self.assertEqual(len(stored_keys), 1)
        self.assertFalse(storage.exists(stored_keys[0]))

        # Verify DB still has version 1
        db = TestSessionLocal()
        try:
            doc = db.get(Document, uuid.UUID(doc_id))
            self.assertEqual(doc.current_version_number, 1)
            self.assertEqual(doc.current_version_id, uuid.UUID(v1_id))
            ver_count = db.query(DocumentVersion).filter(DocumentVersion.document_id == uuid.UUID(doc_id)).count()
            self.assertEqual(ver_count, 1)
        finally:
            db.close()

        # Verify v1 storage content remains intact
        self.assertTrue(storage.exists(v1_location))

    def test_replace_aborts_cleanly_when_storage_fails_before_db_commit(self) -> None:
        """Verify that if file storage fails before writing to DB, document remains intact and no version is created."""
        from app.core.storage import StorageError
        self._set_current_user(self.owner_user)

        up = self._upload_document(VALID_PDF_BYTES, "initial.pdf")
        self.assertEqual(up.status_code, 201)
        doc_id = up.json()["document"]["id"]
        v1_id = up.json()["document"]["current_version_id"]

        storage = get_storage_backend()
        v1_location = self._get_version_file_location(uuid.UUID(v1_id))

        with patch.object(storage, "store", side_effect=StorageError("Simulated Storage Failure")):
            rep = self._replace_document(doc_id, VALID_PDF_BYTES + b"\n%v2", "attempt_v2.pdf")
            self.assertEqual(rep.status_code, 500)

        # Verify DB still has version 1
        db = TestSessionLocal()
        try:
            doc = db.get(Document, uuid.UUID(doc_id))
            self.assertEqual(doc.current_version_number, 1)
            self.assertEqual(doc.current_version_id, uuid.UUID(v1_id))
            ver_count = db.query(DocumentVersion).filter(DocumentVersion.document_id == uuid.UUID(doc_id)).count()
            self.assertEqual(ver_count, 1)
        finally:
            db.close()

        # Verify v1 file is intact
        self.assertTrue(storage.exists(v1_location))

    def test_own_document_metadata_update_and_other_document_forbidden(self) -> None:
        """Verify uploader can edit own document metadata; other uploader in same org is forbidden."""
        role_uploader = self._create_custom_role(
            self.organization,
            name="Uploader Role 2",
            permission_names=["organization.view", "documents.view", "documents.upload"],
        )
        user_shinchan = self._create_user("shinchan_meta@example.com")
        user_devil = self._create_user("devil_meta@example.com")
        self._add_membership(user_shinchan, self.organization, role_id=role_uploader.id)
        self._add_membership(user_devil, self.organization, role_id=role_uploader.id)

        # 1. Shinchan uploads a document
        self._authenticate(user_shinchan)
        up_resp = self._upload_test_document(name="Shinchan Guide", user=user_shinchan)
        self.assertEqual(up_resp.status_code, 201)
        doc_id = up_resp.json()["document"]["id"]

        # 2. Shinchan updates own metadata -> 200 OK
        patch_resp = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json={
                "name": "Shinchan Guide (Revised)",
                "description": "Updated description by owner.",
                "tags": ["knowledge", "updated"],
            },
        )
        self.assertEqual(patch_resp.status_code, 200)
        self.assertEqual(patch_resp.json()["document"]["name"], "Shinchan Guide (Revised)")
        self.assertEqual(patch_resp.json()["document"]["description"], "Updated description by owner.")

        # 3. Devil attempts to update Shinchan's document -> 403 Forbidden
        self._authenticate(user_devil)
        devil_patch = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json={"name": "Hijacked by Devil"},
        )
        self.assertEqual(devil_patch.status_code, 403)
        self.assertIn("Only the document owner or an authorized document manager", devil_patch.json()["detail"])

        # 4. Admin (documents.manage) can update Shinchan's document -> 200 OK
        self._authenticate(self.owner_user)
        admin_patch = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json={"name": "Admin Approved Title"},
        )
        self.assertEqual(admin_patch.status_code, 200)
        self.assertEqual(admin_patch.json()["document"]["name"], "Admin Approved Title")

    def test_metadata_update_collection_reassignment_same_vs_cross_tenant(self) -> None:
        """Verify collection reassignment in metadata update enforces same-tenant boundary."""
        role_uploader = self._create_custom_role(
            self.organization,
            name="Uploader Role 3",
            permission_names=["organization.view", "documents.view", "documents.upload"],
        )
        uploader = self._create_user("uploader_col@example.com")
        self._add_membership(uploader, self.organization, role_id=role_uploader.id)

        # Create a second collection in same org
        col_same_org = self._create_collection(
            organization=self.organization,
            owner=self.owner_user,
            name="Second Shelf",
        )

        # Upload document
        self._authenticate(uploader)
        up = self._upload_test_document(name="Shelf Test Doc", user=uploader)
        doc_id = up.json()["document"]["id"]

        # Reassign to same org collection -> 200 OK
        patch_same = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json={"collection_id": str(col_same_org.id)},
        )
        self.assertEqual(patch_same.status_code, 200)
        self.assertEqual(patch_same.json()["document"]["collection_id"], str(col_same_org.id))

        # Reassign to other org collection -> 400 Bad Request
        patch_foreign = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json={"collection_id": str(self.other_collection.id)},
        )
        self.assertEqual(patch_foreign.status_code, 400)
        self.assertIn("Target collection does not exist within this organization", patch_foreign.json()["detail"])

    def test_own_document_replace_and_other_document_forbidden(self) -> None:
        """Verify owner can replace own document; non-owner without documents.manage is rejected."""
        role_uploader = self._create_custom_role(
            self.organization,
            name="Uploader Role 4",
            permission_names=["organization.view", "documents.view", "documents.upload"],
        )
        user_shinchan = self._create_user("shinchan_rep@example.com")
        user_devil = self._create_user("devil_rep@example.com")
        self._add_membership(user_shinchan, self.organization, role_id=role_uploader.id)
        self._add_membership(user_devil, self.organization, role_id=role_uploader.id)

        self._authenticate(user_shinchan)
        up_resp = self._upload_test_document(name="Shinchan Report", user=user_shinchan)
        doc_id = up_resp.json()["document"]["id"]

        # Shinchan replaces own content -> 200 OK (creates v2)
        rep_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("v2.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
        )
        self.assertEqual(rep_resp.status_code, 200)
        self.assertEqual(rep_resp.json()["document"]["current_version_number"], 2)

        # Devil attempts to replace Shinchan's document -> 403 Forbidden
        self._authenticate(user_devil)
        devil_rep = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("devil_v3.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
        )
        self.assertEqual(devil_rep.status_code, 403)
        self.assertIn("Only the document owner or an authorized document manager can replace content", devil_rep.json()["detail"])

    def test_own_document_delete_lifecycle_and_conflict(self) -> None:
        """Verify delete permissions, active review conflict (409), and ownership restrictions."""
        role_uploader_delete = self._create_custom_role(
            self.organization,
            name="Uploader With Delete",
            permission_names=["organization.view", "documents.view", "documents.upload", "documents.delete"],
        )
        user_shinchan = self._create_user("shinchan_del@example.com")
        user_devil = self._create_user("devil_del@example.com")
        self._add_membership(user_shinchan, self.organization, role_id=role_uploader_delete.id)
        self._add_membership(user_devil, self.organization, role_id=role_uploader_delete.id)

        self._authenticate(user_shinchan)
        up_resp = self._upload_test_document(name="Shinchan Draft Doc", user=user_shinchan)
        doc_id = up_resp.json()["document"]["id"]

        # 1. Devil (with documents.delete) attempts to delete Shinchan's document -> 403 Forbidden
        self._authenticate(user_devil)
        devil_del = self.client.delete(f"/organizations/{self.organization.id}/documents/{doc_id}")
        self.assertEqual(devil_del.status_code, 403)
        self.assertIn("Only the document owner or an authorized document manager can delete documents", devil_del.json()["detail"])

        # 2. Shinchan submits document for review (status -> submitted)
        self._authenticate(user_shinchan)
        sub_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/submit",
            json={"comment": "Ready for governance review"},
        )
        self.assertEqual(sub_resp.status_code, 201)

        # 3. Shinchan attempts to delete document under active review -> 409 Conflict
        active_del = self.client.delete(f"/organizations/{self.organization.id}/documents/{doc_id}")
        self.assertEqual(active_del.status_code, 409)
        self.assertIn("Cannot delete document while it is in an active review cycle", active_del.json()["detail"])

        # 4. Owner deletes own draft document after creating a fresh one -> 200 OK
        fresh_up = self._upload_test_document(name="Mistaken Draft Doc", user=user_shinchan)
        fresh_doc_id = fresh_up.json()["document"]["id"]
        own_del = self.client.delete(f"/organizations/{self.organization.id}/documents/{fresh_doc_id}")
        self.assertEqual(own_del.status_code, 200)
        self.assertEqual(own_del.json()["message"], "Document deleted successfully.")

    def test_version_restore_owner_and_rbac(self) -> None:
        """Verify version restoration rules:
        - Owner with documents.upload can restore their own document version.
        - Non-owner with documents.upload is rejected with 403.
        - Active review prevents restoration with 409 Conflict.
        - Authorized manager (documents.manage) can restore any document version.
        """
        role_uploader = self._create_custom_role(
            self.organization,
            name="Uploader Restore Role",
            permission_names=["organization.view", "documents.view", "documents.upload"],
        )
        user_shinchan = self._create_user("shinchan_restore@example.com")
        user_devil = self._create_user("devil_restore@example.com")
        self._add_membership(user_shinchan, self.organization, role_id=role_uploader.id)
        self._add_membership(user_devil, self.organization, role_id=role_uploader.id)

        # 1. Shinchan uploads v1
        self._authenticate(user_shinchan)
        up_resp = self._upload_test_document(name="Shinchan Restore Doc", user=user_shinchan)
        doc_id = up_resp.json()["document"]["id"]

        # Shinchan replaces content to create v2
        rep_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("v2.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")},
        )
        self.assertEqual(rep_resp.status_code, 200)
        self.assertEqual(rep_resp.json()["document"]["current_version_number"], 2)

        # Fetch versions list to find v1 id
        v_list = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions").json()
        self.assertEqual(v_list["total"], 2)
        v1_id = v_list["versions"][1]["id"]
        self.assertEqual(v_list["versions"][1]["version_number"], 1)

        # 2. Devil (non-owner with upload) attempts to restore Shinchan's doc -> 403 Forbidden
        self._authenticate(user_devil)
        devil_restore = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_id}/restore"
        )
        self.assertEqual(devil_restore.status_code, 403)
        self.assertIn("Only the document owner or an authorized document manager", devil_restore.json()["detail"])

        # 3. Shinchan submits document for review (active review)
        self._authenticate(user_shinchan)
        sub_resp = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/submit",
            json={"comment": "Under review for approval"},
        )
        self.assertEqual(sub_resp.status_code, 201)

        # 4. Shinchan attempts to restore version during active review -> 409 Conflict
        active_restore = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_id}/restore"
        )
        self.assertEqual(active_restore.status_code, 409)
        self.assertIn("active review cycle", active_restore.json()["detail"].lower())

        # Admin rejects the review cycle to bring it back to rejected/draft
        self._authenticate(self.owner_user)
        rej_resp = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "reject", "comment": "Needs version adjustment."},
        )
        self.assertEqual(rej_resp.status_code, 200)

        # 5. Shinchan (owner with documents.upload) now restores v1 -> 200 OK (becomes v3)
        self._authenticate(user_shinchan)
        own_restore = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_id}/restore"
        )
        self.assertEqual(own_restore.status_code, 200)
        self.assertEqual(own_restore.json()["document"]["current_version_number"], 3)
        self.assertEqual(own_restore.json()["document"]["approval_status"], "draft")

        # 6. Admin (with documents.manage) can also restore Shinchan's document -> 200 OK (becomes v4)
        self._authenticate(self.owner_user)
        admin_restore = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_id}/restore"
        )
        self.assertEqual(admin_restore.status_code, 200)
        self.assertEqual(admin_restore.json()["document"]["current_version_number"], 4)




