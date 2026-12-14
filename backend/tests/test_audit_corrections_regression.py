"""Focused regression test suite verifying post-audit security, RBAC, and lifecycle corrections:

1. Version Lifecycle & Active Knowledge Version:
   - v1 remains active while v2 is draft or under review.
   - Reviewer approval of v2 updates published_version_id but does NOT prematurely activate v2.
   - v2 chunking/processing success does not prematurely activate v2.
   - v2 processing failure leaves v1 active and online.
   - Safe activation boundary switches active knowledge version only upon verified promotion.
2. Explicit processing.retry enforcement:
   - User with processing.manage alone receives 403 on retry.
   - Explicit processing.retry required.
   - canRetry response field accurately reflects eligible status, retry cap, and caller permission.
3. Ownership on review resubmission:
   - Only original requester can resubmit revision-requested review.
   - Other uploaders, reviewers, and admins cannot hijack or resubmit.
   - Original requester_id is preserved.
4. Active review mutation lock:
   - Content replacement during submitted or under_review is rejected with 409 Conflict.
   - Metadata update during submitted or under_review is rejected with 409 Conflict.
   - Legitimate mutations in draft and revision_requested remain permitted.
"""

from datetime import datetime, timezone
import io
from pathlib import Path
import shutil
import unittest
import uuid

from sqlalchemy import select, text

from app.core.config import settings
from app.core.storage import get_storage_backend, reset_storage_backend
from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.document_chunk import DocumentChunk
from app.models.document_review import (
    DocumentReview,
    DocumentReviewEvent,
    ReviewDecision,
    ReviewStatus,
)
from app.models.organization import Organization
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole
from app.models.permission import Permission
from app.models.processing_job import (
    ProcessingJob,
    ProcessingJobStatus,
    ProcessingStage,
)
from app.models.role_permission import RolePermission
from app.models.user import User
from app.services import approval_service, document_service, processing_service
from tests.members_test_support import (
    OrganizationApiTestCase,
    TestSessionLocal,
)

PDF_V1_CONTENT = b"%PDF-1.4\n1 0 obj\n<< /Title (Version 1 Active Knowledge) >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF"
PDF_V2_CONTENT = b"%PDF-1.4\n1 0 obj\n<< /Title (Version 2 Replacement Candidate) >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF"


class AuditCorrectionsRegressionTests(OrganizationApiTestCase):
    """Forensic regression test suite for confirmed audit defects."""

    def _clear_test_data(self) -> None:
        """Clean all document, chunk, job, review, version, and collection rows before memberships."""
        db = TestSessionLocal()
        try:
            db.execute(text("DELETE FROM notifications"))
            db.execute(text("DELETE FROM audit_logs"))
            db.execute(text("DELETE FROM access_requests"))
            db.execute(text("DELETE FROM collection_department_shares"))
            db.execute(text("DELETE FROM chunk_embeddings"))
            db.execute(text("DELETE FROM document_chunks"))
            db.execute(text("DELETE FROM processing_jobs"))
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

    def login_user(self, user: User) -> None:
        self._authenticate(user)

    def setUp(self) -> None:
        super().setUp()
        self._orig_storage_root = settings.storage_local_root
        self.test_storage_dir = Path("./test_storage_corrections")
        self.test_storage_dir.mkdir(parents=True, exist_ok=True)
        settings.storage_local_root = str(self.test_storage_dir)
        reset_storage_backend()

        self.organization = self._create_organization("Audit Test Org")
        self._create_all_system_roles(self.organization)

        # Users and roles
        self.owner_user, self.owner_membership = self._create_owner(
            self.organization, email="audit_owner@example.com"
        )
        # Uploader role (has documents.view, documents.upload, documents.download)
        self.uploader_role = self._create_custom_role(
            self.organization,
            name="Uploader Role",
            permissions=["organization.view", "documents.view", "documents.upload", "documents.download"],
        )
        self.uploader_user = self._create_user(email="audit_uploader@example.com")
        self.uploader_membership = self._create_membership_with_role(
            self.uploader_user, self.organization, role=self.uploader_role
        )
        self.other_uploader_user = self._create_user(email="audit_uploader2@example.com")
        self.other_uploader_membership = self._create_membership_with_role(
            self.other_uploader_user, self.organization, role=self.uploader_role
        )

        # Reviewer role (has documents.view, documents.review, documents.approve)
        self.reviewer_role = self._create_custom_role(
            self.organization,
            name="Reviewer Role",
            permissions=["organization.view", "documents.view", "documents.review", "documents.approve"],
        )
        self.reviewer_user = self._create_user(email="audit_reviewer@example.com")
        self.reviewer_membership = self._create_membership_with_role(
            self.reviewer_user, self.organization, role=self.reviewer_role
        )

        # Custom manager role (has processing.manage but NOT processing.retry)
        self.manager_user = self._create_user(email="audit_manager_only@example.com")
        self.manager_role = self._create_custom_role(
            self.organization,
            name="Job Manager Only",
            permissions=["processing.view", "processing.manage", "documents.view"],
        )
        self.manager_membership = self._create_membership_with_role(
            self.manager_user, self.organization, role=self.manager_role
        )

        # Custom retry operator role (has processing.retry explicitly)
        self.retry_user = self._create_user(email="audit_retry_operator@example.com")
        self.retry_role = self._create_custom_role(
            self.organization,
            name="Retry Operator",
            permissions=["processing.view", "processing.retry", "documents.view"],
        )
        self.retry_membership = self._create_membership_with_role(
            self.retry_user, self.organization, role=self.retry_role
        )

        # Document manager without download role
        self.doc_manager_role = self._create_custom_role(
            self.organization,
            name="Doc Manager No Download",
            permissions=["organization.view", "documents.view", "documents.manage"],
        )
        self.doc_manager_user = self._create_user(email="audit_doc_manager@example.com")
        self.doc_manager_membership = self._create_membership_with_role(
            self.doc_manager_user, self.organization, role=self.doc_manager_role
        )

        # Authorized downloader role (explicit documents.download)
        self.downloader_role = self._create_custom_role(
            self.organization,
            name="Authorized Downloader",
            permissions=["organization.view", "documents.view", "documents.download"],
        )
        self.downloader_user = self._create_user(email="audit_downloader@example.com")
        self.downloader_membership = self._create_membership_with_role(
            self.downloader_user, self.organization, role=self.downloader_role
        )

        # Ordinary member (has system role "member" -> lacks upload, download, review, manage)
        self.ordinary_member_user = self._create_user(email="audit_ordinary_member@example.com")
        self.ordinary_member_membership = self._create_membership(
            self.ordinary_member_user, self.organization, role_name="member"
        )

        # Collection
        self.collection = Collection(
            organization_id=self.organization.id,
            owner_id=self.owner_user.id,
            name="Engineering Knowledge",
            tags=["eng"],
            status=CollectionStatus.ACTIVE,
            visibility=CollectionVisibility.INTERNAL,
        )
        self.db.add(self.collection)
        self.db.commit()
        self.db.refresh(self.collection)

        # Secondary tenant for cross-tenant isolation testing
        self.other_organization = self._create_organization("Audit Other Org")
        self._create_all_system_roles(self.other_organization)
        self.other_owner_user, self.other_owner_membership = self._create_owner(
            self.other_organization, email="other_audit_owner@example.com"
        )
        self.other_collection = Collection(
            organization_id=self.other_organization.id,
            owner_id=self.other_owner_user.id,
            name="Other Org Knowledge",
            tags=["other"],
            status=CollectionStatus.ACTIVE,
            visibility=CollectionVisibility.INTERNAL,
        )
        self.db.add(self.other_collection)
        self.db.commit()
        self.db.refresh(self.other_collection)

    def tearDown(self) -> None:
        settings.storage_local_root = self._orig_storage_root
        reset_storage_backend()
        if self.test_storage_dir.exists():
            shutil.rmtree(self.test_storage_dir, ignore_errors=True)
        super().tearDown()

    def _create_custom_role(self, organization: Organization, name: str, permissions: list[str]) -> OrganizationRole:
        role = OrganizationRole(
            organization_id=organization.id,
            name=name,
            description=f"Custom role {name}",
            is_system=False,
        )
        self.db.add(role)
        self.db.flush()

        for perm_name in permissions:
            perm = self.db.scalar(select(Permission).where(Permission.name == perm_name))
            if perm:
                self.db.add(RolePermission(role_id=role.id, permission_id=perm.id))
        self.db.commit()
        self.db.refresh(role)
        return role

    def _create_membership_with_role(self, user: User, organization: Organization, role: OrganizationRole) -> OrganizationMembership:
        membership = OrganizationMembership(
            organization_id=organization.id,
            user_id=user.id,
            organization_role_id=role.id,
            role=OrganizationMembershipRole.MEMBER,
            status=OrganizationMembershipStatus.ACTIVE,
        )
        self.db.add(membership)
        self.db.commit()
        self.db.refresh(membership)
        return membership

    def _upload_initial_doc(self, content: bytes = PDF_V1_CONTENT, name: str = "System Architecture") -> dict:
        self.login_user(self.uploader_user)
        res = self.client.post(
            f"/organizations/{self.organization.id}/documents",
            files={"file": ("architecture_v1.pdf", io.BytesIO(content), "application/pdf")},
            data={"collection_id": str(self.collection.id), "name": name, "tags": "arch, spec", "language": "en"},
        )
        self.assertEqual(res.status_code, 201, res.text)
        return res.json()["document"]

    # =========================================================================
    # Phase 1: Version Lifecycle & Active Knowledge Version
    # =========================================================================

    def test_version_lifecycle_prevents_premature_knowledge_activation(self) -> None:
        """v1 remains the active knowledge version until v2 indexing activation event completes."""
        # Step 1: Upload v1, submit, approve & publish v1 -> v1 is published and active
        doc_data = self._upload_initial_doc()
        doc_id = doc_data["id"]
        v1_id = doc_data["current_version_id"]

        # Submit v1
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")
        # Reviewer approves v1
        self.login_user(self.reviewer_user)
        self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "approve", "comment": "Approved initial architecture spec"},
        )

        db = TestSessionLocal()
        try:
            doc = db.get(Document, uuid.UUID(doc_id))
            self.assertEqual(str(doc.published_version_id), v1_id)
            self.assertEqual(str(doc.active_knowledge_version_id), v1_id)
        finally:
            db.close()

        # Step 2: Uploader creates replacement v2
        self.login_user(self.uploader_user)
        replace_res = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("architecture_v2.pdf", io.BytesIO(PDF_V2_CONTENT), "application/pdf")},
        )
        self.assertEqual(replace_res.status_code, 200, replace_res.text)
        v2_id = replace_res.json()["document"]["current_version_id"]
        self.assertNotEqual(v1_id, v2_id)

        # v1 remains published and active knowledge!
        db = TestSessionLocal()
        try:
            doc = db.get(Document, uuid.UUID(doc_id))
            self.assertEqual(str(doc.current_version_id), v2_id)
            self.assertEqual(str(doc.published_version_id), v1_id)
            self.assertEqual(str(doc.active_knowledge_version_id), v1_id)
            self.assertEqual(doc.approval_status, "draft")
        finally:
            db.close()

        # Step 3: v2 is submitted for review
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")
        db = TestSessionLocal()
        try:
            doc = db.get(Document, uuid.UUID(doc_id))
            self.assertEqual(str(doc.active_knowledge_version_id), v1_id)
        finally:
            db.close()

        # Step 4: Reviewer approves and publishes v2
        self.login_user(self.reviewer_user)
        decide_res = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "approve", "comment": "Approved v2 updates"},
        )
        self.assertEqual(decide_res.status_code, 200, decide_res.text)

        # Critical verification:
        # doc.published_version_id is now v2 (governance decision)
        # BUT doc.active_knowledge_version_id MUST REMAIN v1!
        db = TestSessionLocal()
        try:
            doc = db.get(Document, uuid.UUID(doc_id))
            self.assertEqual(str(doc.published_version_id), v2_id)
            self.assertEqual(str(doc.active_knowledge_version_id), v1_id, "v1 must remain active knowledge upon v2 approval!")
        finally:
            db.close()

        # Step 5 & 6: Content served by get_document_content serves v1!
        content_res = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content")
        self.assertEqual(content_res.status_code, 200)
        self.assertIn(b"Version 1 Active Knowledge", content_res.content)
        self.assertNotIn(b"Version 2 Replacement Candidate", content_res.content)

        # Step 6 failure simulation: Even if v2 processing fails, v1 remains active knowledge
        db = TestSessionLocal()
        try:
            job = db.query(ProcessingJob).filter(ProcessingJob.document_version_id == uuid.UUID(v2_id)).first()
            processing_service.fail_job_for_test(db, self.organization.id, job.id, "Simulated chunking failure")
            doc = db.get(Document, uuid.UUID(doc_id))
            self.assertEqual(str(doc.active_knowledge_version_id), v1_id)
        finally:
            db.close()

        # Step 8: Safe future activation boundary switches active knowledge version to v2
        db = TestSessionLocal()
        try:
            activated_doc = document_service.activate_document_knowledge_version(
                db=db,
                organization_id=self.organization.id,
                document_id=uuid.UUID(doc_id),
                version_id=uuid.UUID(v2_id),
            )
            self.assertEqual(str(activated_doc.active_knowledge_version_id), v2_id)
        finally:
            db.close()

        # Content served now reflects activated v2
        content_v2_res = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content")
        self.assertEqual(content_v2_res.status_code, 200)
        self.assertIn(b"Version 2 Replacement Candidate", content_v2_res.content)

    # =========================================================================
    # Phase 2: Explicit Retry Permission Enforcement
    # =========================================================================

    def test_processing_retry_permission_strictly_enforced(self) -> None:
        """processing.manage alone cannot retry; explicit processing.retry is required."""
        doc_data = self._upload_initial_doc(name="Processing Retry Test Doc")
        doc_id = doc_data["id"]
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")
        self.login_user(self.reviewer_user)
        self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "approve"},
        )

        db = TestSessionLocal()
        try:
            job = db.query(ProcessingJob).filter(ProcessingJob.document_id == uuid.UUID(doc_id)).first()
            job_id = str(job.id)
            processing_service.fail_job_for_test(db, self.organization.id, job.id, "Simulated engine error")
        finally:
            db.close()

        # 1. User with ONLY processing.manage receives 403 Forbidden on retry
        self.login_user(self.manager_user)
        manage_res = self.client.post(f"/organizations/{self.organization.id}/processing-jobs/{job_id}/retry")
        self.assertEqual(manage_res.status_code, 403, "processing.manage alone must NOT permit retry!")

        # Job detail for manager-only shows canRetry: false
        detail_res = self.client.get(f"/organizations/{self.organization.id}/processing-jobs/{job_id}")
        self.assertEqual(detail_res.status_code, 200)
        self.assertFalse(detail_res.json()["canRetry"])

        # 2. User with explicit processing.retry succeeds (200 OK)
        self.login_user(self.retry_user)
        retry_detail = self.client.get(f"/organizations/{self.organization.id}/processing-jobs/{job_id}").json()
        self.assertTrue(retry_detail["canRetry"], "User with processing.retry must have canRetry=True on failed job")

        retry_res = self.client.post(f"/organizations/{self.organization.id}/processing-jobs/{job_id}/retry")
        self.assertEqual(retry_res.status_code, 200, retry_res.text)
        self.assertEqual(retry_res.json()["job"]["status"], "pending")
        self.assertEqual(retry_res.json()["job"]["retryCount"], 1)

    # =========================================================================
    # Phase 3: Original Requester Ownership on Resubmission
    # =========================================================================

    def test_resubmission_strictly_restricted_to_original_requester(self) -> None:
        """Only the original submission requester may resubmit revisions; other uploaders and admins are rejected."""
        doc_data = self._upload_initial_doc(name="Revision Ownership Test Doc")
        doc_id = doc_data["id"]

        # Uploader submits
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")

        # Reviewer requests revision
        self.login_user(self.reviewer_user)
        self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "request_revision", "comment": "Please add security appendix section."},
        )

        # 1. Another uploader (with documents.upload) attempts resubmission -> 403 Forbidden
        self.login_user(self.other_uploader_user)
        other_res = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/resubmit",
            json={"comment": "Hijacked resubmission by another uploader"},
        )
        self.assertEqual(other_res.status_code, 403)
        self.assertIn("only the original submission requester", other_res.json()["detail"].lower())

        # 2. Reviewer attempts resubmission -> 403 Forbidden
        self.login_user(self.reviewer_user)
        rev_res = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/resubmit",
            json={"comment": "Resubmission by reviewer"},
        )
        self.assertEqual(rev_res.status_code, 403)

        # 3. Organization admin/owner attempts resubmission -> 403 Forbidden (no bypass)
        self.login_user(self.owner_user)
        owner_res = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/resubmit",
            json={"comment": "Admin resubmission bypass attempt"},
        )
        self.assertEqual(owner_res.status_code, 403)

        # 4. Original requester resubmits -> 200 OK
        self.login_user(self.uploader_user)
        valid_res = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/resubmit",
            json={"comment": "Addressed reviewer comments in appendix."},
        )
        self.assertEqual(valid_res.status_code, 200, valid_res.text)
        self.assertEqual(valid_res.json()["status"], "submitted")

        # Confirm requester_id remained uploader_user
        db = TestSessionLocal()
        try:
            rev = db.query(DocumentReview).filter(DocumentReview.document_id == uuid.UUID(doc_id)).first()
            self.assertEqual(rev.requester_id, self.uploader_user.id)
        finally:
            db.close()

    # =========================================================================
    # Phase 4: Active Review Mutation Lock
    # =========================================================================

    def test_active_review_locks_content_replacement_and_metadata_mutation(self) -> None:
        """Documents in submitted or under_review state reject replacement and metadata updates with 409 Conflict."""
        doc_data = self._upload_initial_doc(name="Active Review Mutation Lock Doc")
        doc_id = doc_data["id"]

        # In draft state: metadata update and replacement are allowed
        patch_draft = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json={"description": "Updated draft description"},
        )
        self.assertEqual(patch_draft.status_code, 200)

        # Uploader submits for review -> status is 'submitted'
        sub_res = self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")
        self.assertEqual(sub_res.status_code, 201)

        # 1. Attempting metadata update while submitted -> 409 Conflict
        patch_submitted = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json={"name": "Altered Under Review Title"},
        )
        self.assertEqual(patch_submitted.status_code, 409, patch_submitted.text)
        self.assertIn("active review cycle", patch_submitted.json()["detail"].lower())

        # 2. Attempting file replacement while submitted -> 409 Conflict
        replace_submitted = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("infiltrate.pdf", io.BytesIO(PDF_V2_CONTENT), "application/pdf")},
        )
        self.assertEqual(replace_submitted.status_code, 409, replace_submitted.text)
        self.assertIn("active review cycle", replace_submitted.json()["detail"].lower())

        # Transition to 'under_review'
        self.login_user(self.reviewer_user)
        self.client.post(f"/organizations/{self.organization.id}/approval-queue/{doc_id}/claim")

        # 3. Attempting metadata update and replacement while under_review -> 409 Conflict
        self.login_user(self.owner_user)
        patch_under_review = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json={"tags": ["hacked"]},
        )
        self.assertEqual(patch_under_review.status_code, 409)

        replace_under_review = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("infiltrate.pdf", io.BytesIO(PDF_V2_CONTENT), "application/pdf")},
        )
        self.assertEqual(replace_under_review.status_code, 409)

        # Reviewer requests revision -> status becomes 'revision_requested'
        self.login_user(self.reviewer_user)
        self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "request_revision", "comment": "Needs new chart"},
        )

        # 4. In revision_requested state: author CAN update metadata and replace content!
        self.login_user(self.uploader_user)
        patch_revision = self.client.patch(
            f"/organizations/{self.organization.id}/documents/{doc_id}",
            json={"description": "Author fixed chart"},
        )
        self.assertEqual(patch_revision.status_code, 200)

        replace_revision = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("architecture_revision.pdf", io.BytesIO(PDF_V2_CONTENT), "application/pdf")},
        )
        self.assertEqual(replace_revision.status_code, 200)

    # =========================================================================
    # Additional Lifecycle Safety & Targeted Fixes Tests
    # =========================================================================

    def test_knowledge_activation_guard_matrix(self) -> None:
        """Every invalid combination of document published, version approved, tenancy, and document matching is rejected."""
        # 1. Setup doc A in Org A
        doc_a = self._upload_initial_doc(name="Doc A Activation Matrix")
        doc_a_id = uuid.UUID(doc_a["id"])
        v1_a_id = uuid.UUID(doc_a["current_version_id"])

        # Create doc B in Org A
        self.login_user(self.uploader_user)
        up_b = self.client.post(
            f"/organizations/{self.organization.id}/documents",
            files={"file": ("doc_b.pdf", io.BytesIO(PDF_V1_CONTENT), "application/pdf")},
            data={"collection_id": str(self.collection.id), "name": "Doc B", "tags": "b", "language": "en"},
        )
        self.assertEqual(up_b.status_code, 201)
        doc_b_id = uuid.UUID(up_b.json()["document"]["id"])
        v1_b_id = uuid.UUID(up_b.json()["document"]["current_version_id"])

        # Create doc C in Org B (different tenant)
        self.login_user(self.other_owner_user)
        up_c = self.client.post(
            f"/organizations/{self.other_organization.id}/documents",
            files={"file": ("doc_c.pdf", io.BytesIO(PDF_V1_CONTENT), "application/pdf")},
            data={"collection_id": str(self.other_collection.id), "name": "Doc C", "tags": "c", "language": "en"},
        )
        self.assertEqual(up_c.status_code, 201)
        doc_c_id = uuid.UUID(up_c.json()["document"]["id"])
        v1_c_id = uuid.UUID(up_c.json()["document"]["current_version_id"])

        db = TestSessionLocal()
        try:
            # Case 1: Document NOT published (draft) + Version NOT approved (draft) -> 400 Bad Request
            with self.assertRaises(Exception) as ctx:
                document_service.activate_document_knowledge_version(
                    db=db,
                    organization_id=self.organization.id,
                    document_id=doc_a_id,
                    version_id=v1_a_id,
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("published governance status", ctx.exception.detail.lower())

            # Case 2: Document NOT published (draft) + Version approved -> 400 Bad Request
            ver_a = db.get(DocumentVersion, v1_a_id)
            ver_a.approval_status = "approved"
            db.commit()
            with self.assertRaises(Exception) as ctx:
                document_service.activate_document_knowledge_version(
                    db=db,
                    organization_id=self.organization.id,
                    document_id=doc_a_id,
                    version_id=v1_a_id,
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("published governance status", ctx.exception.detail.lower())

            # Case 3: Document published + Version NOT approved (draft) -> 400 Bad Request
            doc_a_orm = db.get(Document, doc_a_id)
            doc_a_orm.approval_status = "published"
            ver_a.approval_status = "draft"
            db.commit()
            with self.assertRaises(Exception) as ctx:
                document_service.activate_document_knowledge_version(
                    db=db,
                    organization_id=self.organization.id,
                    document_id=doc_a_id,
                    version_id=v1_a_id,
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("target version must be in approved or published status", ctx.exception.detail.lower())

            # Case 4: Document published + Version rejected -> 400 Bad Request
            ver_a.approval_status = "rejected"
            db.commit()
            with self.assertRaises(Exception) as ctx:
                document_service.activate_document_knowledge_version(
                    db=db,
                    organization_id=self.organization.id,
                    document_id=doc_a_id,
                    version_id=v1_a_id,
                )
            self.assertEqual(ctx.exception.status_code, 400)

            # Case 5: Document published + Version revision_requested -> 400 Bad Request
            ver_a.approval_status = "revision_requested"
            db.commit()
            with self.assertRaises(Exception) as ctx:
                document_service.activate_document_knowledge_version(
                    db=db,
                    organization_id=self.organization.id,
                    document_id=doc_a_id,
                    version_id=v1_a_id,
                )
            self.assertEqual(ctx.exception.status_code, 400)

            # Case 6: Document ARCHIVED + Version approved -> 400 Bad Request
            doc_a_orm.status = DocumentStatus.ARCHIVED
            ver_a.approval_status = "approved"
            db.commit()
            with self.assertRaises(Exception) as ctx:
                document_service.activate_document_knowledge_version(
                    db=db,
                    organization_id=self.organization.id,
                    document_id=doc_a_id,
                    version_id=v1_a_id,
                )
            self.assertEqual(ctx.exception.status_code, 400)
            doc_a_orm.status = DocumentStatus.ACTIVE
            db.commit()

            # Case 7: Target version belongs to a DIFFERENT document (v1_b on doc_a) -> 404 Not Found
            ver_b = db.get(DocumentVersion, v1_b_id)
            ver_b.approval_status = "approved"
            db.commit()
            with self.assertRaises(Exception) as ctx:
                document_service.activate_document_knowledge_version(
                    db=db,
                    organization_id=self.organization.id,
                    document_id=doc_a_id,
                    version_id=v1_b_id,
                )
            self.assertEqual(ctx.exception.status_code, 404)
            self.assertIn("not found for this document", ctx.exception.detail.lower())

            # Case 8: Cross-Tenant Isolation: Target version from Org B on doc_a in Org A -> 404 Not Found
            ver_c = db.get(DocumentVersion, v1_c_id)
            ver_c.approval_status = "approved"
            db.commit()
            with self.assertRaises(Exception) as ctx:
                document_service.activate_document_knowledge_version(
                    db=db,
                    organization_id=self.organization.id,
                    document_id=doc_a_id,
                    version_id=v1_c_id,
                )
            self.assertEqual(ctx.exception.status_code, 404)

            # Case 9: Cross-Tenant Isolation: Request doc_c from Org B under Org A -> 404 Not Found
            with self.assertRaises(Exception) as ctx:
                document_service.activate_document_knowledge_version(
                    db=db,
                    organization_id=self.organization.id,
                    document_id=doc_c_id,
                    version_id=v1_c_id,
                )
            self.assertEqual(ctx.exception.status_code, 404)

            # Case 10: VALID COMBINATION: Document published + Version approved -> SUCCESS (200)
            ver_a.approval_status = "published"
            db.commit()
            res = document_service.activate_document_knowledge_version(
                db=db,
                organization_id=self.organization.id,
                document_id=doc_a_id,
                version_id=v1_a_id,
            )
            self.assertEqual(str(res.active_knowledge_version_id), str(v1_a_id))
        finally:
            db.close()

    def test_migration_backfill_safety_forward_reconciliation(self) -> None:
        """Forward migration safely reconciles active_knowledge_version_id based on verified processing and chunks."""
        doc_data = self._upload_initial_doc(name="Backfill Audit Doc")
        doc_id = uuid.UUID(doc_data["id"])
        v1_id = uuid.UUID(doc_data["current_version_id"])

        db = TestSessionLocal()
        try:
            doc = db.get(Document, doc_id)
            doc.approval_status = "published"
            doc.published_version_id = v1_id
            doc.active_knowledge_version_id = v1_id
            db.commit()

            # Scenario A: Legacy published row has NO completed processing job and NO chunks
            # Forward migration rule: reset active_knowledge_version_id to NULL
            db.execute(text("""
                UPDATE documents
                SET active_knowledge_version_id = NULL
                WHERE id = :doc_id
                  AND (
                      NOT EXISTS (
                          SELECT 1 FROM processing_jobs pj
                          WHERE pj.document_version_id = :v_id AND pj.status = 'completed'
                      )
                      OR NOT EXISTS (
                          SELECT 1 FROM document_chunks dc
                          WHERE dc.document_version_id = :v_id
                      )
                  );
            """), {"doc_id": doc_id, "v_id": v1_id})
            db.commit()

            doc = db.get(Document, doc_id)
            self.assertIsNone(doc.active_knowledge_version_id, "Unverified legacy row must have active_knowledge_version_id = NULL")
            self.assertEqual(doc.published_version_id, v1_id, "Published version in governance is preserved")

            # Scenario B: Target version completes processing job AND produces chunks
            now = datetime.now(timezone.utc)
            job = ProcessingJob(
                id=uuid.uuid4(),
                organization_id=self.organization.id,
                document_id=doc_id,
                document_version_id=v1_id,
                status=ProcessingJobStatus.COMPLETED.value,
                current_stage=ProcessingStage.CHUNK.value,
                retry_count=0,
                attempt_history=[],
                created_at=now,
                updated_at=now,
            )
            db.add(job)
            chunk = DocumentChunk(
                id=uuid.uuid4(),
                organization_id=self.organization.id,
                document_id=doc_id,
                document_version_id=v1_id,
                chunk_index=0,
                content="Verified extracted chunk content for active knowledge.",
                char_count=55,
                token_count=10,
                provenance={},
                checksum="a" * 64,
                created_at=now,
            )
            db.add(chunk)
            db.commit()

            # Reconcile forward: row with verified job + chunks safely receives active_knowledge_version_id
            db.execute(text("""
                UPDATE documents d
                SET active_knowledge_version_id = d.published_version_id
                WHERE d.id = :doc_id
                  AND d.published_version_id IS NOT NULL
                  AND d.active_knowledge_version_id IS NULL
                  AND EXISTS (
                      SELECT 1 FROM processing_jobs pj
                      WHERE pj.document_version_id = d.published_version_id AND pj.status = 'completed'
                  )
                  AND EXISTS (
                      SELECT 1 FROM document_chunks dc
                      WHERE dc.document_version_id = d.published_version_id
                  );
            """), {"doc_id": doc_id})
            db.commit()

            doc = db.get(Document, doc_id)
            self.assertEqual(doc.active_knowledge_version_id, v1_id, "Verified processed row safely receives active_knowledge_version_id")
        finally:
            db.close()

    def test_unpublished_content_and_download_access_controls(self) -> None:
        """Ordinary members cannot view unpublished content, cannot download without documents.download, and cannot access cross-org docs."""
        doc_data = self._upload_initial_doc(name="Confidential Draft Architecture")
        doc_id = doc_data["id"]
        v1_id = doc_data["current_version_id"]

        # 1. Ordinary member (has documents.view, but not uploader, reviewer, or manager)
        self.login_user(self.ordinary_member_user)

        # 1a. List documents -> draft document is omitted
        list_res = self.client.get(f"/organizations/{self.organization.id}/documents")
        self.assertEqual(list_res.status_code, 200)
        self.assertNotIn(doc_id, [d["id"] for d in list_res.json()["documents"]])

        # 1b. Content retrieval of unpublished document -> 404 Not Found
        content_res = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content")
        self.assertEqual(content_res.status_code, 404, "Ordinary member must NOT access unpublished draft content")

        # 1c. Version content retrieval of unpublished document -> 404 Not Found
        ver_content_res = self.client.get(
            f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_id}/content"
        )
        self.assertEqual(ver_content_res.status_code, 404)

        # 1d. Version list of unpublished document -> 404 Not Found
        ver_list_res = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions")
        self.assertEqual(ver_list_res.status_code, 404)

        # 1e. Guessed document ID -> 404 Not Found
        random_id = str(uuid.uuid4())
        guess_res = self.client.get(f"/organizations/{self.organization.id}/documents/{random_id}/content")
        self.assertEqual(guess_res.status_code, 404)

        # 1f. Cross-organization ID -> 403 Forbidden (no access to other tenant)
        cross_res = self.client.get(f"/organizations/{self.other_organization.id}/documents/{doc_id}/content")
        self.assertEqual(cross_res.status_code, 403, "Cross-tenant access must be rejected with 403 Forbidden")

        # 2. Original Uploader can preview their own draft submission
        self.login_user(self.uploader_user)
        uploader_content = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content")
        self.assertEqual(uploader_content.status_code, 200, "Author can preview their own draft content")
        self.assertIn(b"Version 1 Active Knowledge", uploader_content.content)

        # Uploader submits for review
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")

        # 3. Reviewer can inspect content under review inline, but CANNOT download binary without documents.download
        self.login_user(self.reviewer_user)
        rev_content = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content")
        self.assertEqual(rev_content.status_code, 200, "Reviewer can inspect content under review inline")
        rev_dl = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content?download=true")
        self.assertEqual(rev_dl.status_code, 403, "Reviewer without documents.download must NOT download binary")

        # 4. Reviewer approves & publishes v1
        self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "approve"},
        )

        # 5. Uploader creates replacement v2 (draft)
        self.login_user(self.uploader_user)
        rep = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("v2.pdf", io.BytesIO(PDF_V2_CONTENT), "application/pdf")},
        )
        self.assertEqual(rep.status_code, 200)

        # 6. Now document is published, but has a draft v2 replacement
        # Ordinary member retrieves content -> receives v1 content, NOT draft v2!
        self.login_user(self.ordinary_member_user)
        ordinary_pub_content = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content")
        self.assertEqual(ordinary_pub_content.status_code, 200)
        self.assertIn(b"Version 1 Active Knowledge", ordinary_pub_content.content)
        self.assertNotIn(b"Version 2 Replacement Candidate", ordinary_pub_content.content)

        # 7. Download permission checks across roles without documents.download:
        # 7a. Ordinary member download -> 403 Forbidden
        ordinary_dl = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content?download=true")
        self.assertEqual(ordinary_dl.status_code, 403, "Ordinary member without documents.download must be rejected with 403")

        # 7b. Reviewer download without documents.download -> 403 Forbidden
        self.login_user(self.reviewer_user)
        reviewer_dl = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content?download=true")
        self.assertEqual(reviewer_dl.status_code, 403, "Reviewer without documents.download must be rejected with 403")

        # 7c. Document manager download without documents.download -> 403 Forbidden (documents.manage != documents.download)
        self.login_user(self.doc_manager_user)
        manager_dl = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content?download=true")
        self.assertEqual(manager_dl.status_code, 403, "Manager without documents.download must be rejected with 403")

        # 8. Authorized Downloader (role with explicit documents.download) succeeds on download
        self.login_user(self.downloader_user)
        downloader_dl = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content?download=true")
        self.assertEqual(downloader_dl.status_code, 200)
        self.assertIn("attachment", downloader_dl.headers.get("content-disposition", "").lower())
        self.assertIn(b"Version 1 Active Knowledge", downloader_dl.content)

        # 9. Organization Owner succeeds on download
        self.login_user(self.owner_user)
        owner_dl = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content?download=true")
        self.assertEqual(owner_dl.status_code, 200)
        self.assertIn("attachment", owner_dl.headers.get("content-disposition", "").lower())

    def test_complete_authorization_lifecycle_and_download_matrix(self) -> None:
        """Comprehensive verification of permissions across all lifecycle states, roles, and endpoints."""
        # --- State 1: DRAFT (Initial v1) ---
        doc_data = self._upload_initial_doc(name="Lifecycle Matrix Document")
        doc_id = doc_data["id"]
        v1_id = doc_data["current_version_id"]

        # Submissions / Mine workflow: author sees own submission
        self.login_user(self.uploader_user)
        my_subs = self.client.get(f"/organizations/{self.organization.id}/documents/submissions/mine")
        self.assertEqual(my_subs.status_code, 200)
        self.assertIn(doc_id, [d["id"] for d in my_subs.json()["documents"]])
        # Does NOT leak internal chunk records or processing internals
        self.assertNotIn("chunk", str(my_subs.json()).lower())
        self.assertNotIn("token_count", str(my_subs.json()).lower())

        # Author can preview inline & download (author role has documents.download)
        author_preview = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content")
        self.assertEqual(author_preview.status_code, 200)
        self.assertIn("inline", author_preview.headers.get("content-disposition", "").lower())
        author_dl = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content?download=true")
        self.assertEqual(author_dl.status_code, 200)
        self.assertIn("attachment", author_dl.headers.get("content-disposition", "").lower())

        # Ordinary member in draft state: content and versions are completely masked (404)
        self.login_user(self.ordinary_member_user)
        self.assertEqual(self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content").status_code, 404)
        self.assertEqual(self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions").status_code, 404)
        self.assertEqual(self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_id}/content").status_code, 404)

        # Reviewer without download in draft state: can preview inline, cannot download
        self.login_user(self.reviewer_user)
        self.assertEqual(self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content").status_code, 200)
        self.assertEqual(self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content?download=true").status_code, 403)

        # Manager without download in draft state: can preview inline, cannot download
        self.login_user(self.doc_manager_user)
        self.assertEqual(self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content").status_code, 200)
        self.assertEqual(self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content?download=true").status_code, 403)

        # --- State 2: SUBMITTED & UNDER REVIEW ---
        self.login_user(self.uploader_user)
        sub_res = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/submit",
            json={"comment": "Ready for initial audit"},
        )
        self.assertEqual(sub_res.status_code, 201)

        # Reviewer claims review -> under_review
        self.login_user(self.reviewer_user)
        claim_res = self.client.post(f"/organizations/{self.organization.id}/approval-queue/{doc_id}/claim")
        self.assertEqual(claim_res.status_code, 200)

        # Mutation lock: Author cannot edit metadata or replace content during active review
        self.login_user(self.uploader_user)
        lock_patch = self.client.patch(f"/organizations/{self.organization.id}/documents/{doc_id}", json={"name": "Hacked"})
        self.assertEqual(lock_patch.status_code, 409)
        lock_rep = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("hack.pdf", io.BytesIO(PDF_V2_CONTENT), "application/pdf")},
        )
        self.assertEqual(lock_rep.status_code, 409)

        # --- State 3: REVISION REQUESTED ---
        self.login_user(self.reviewer_user)
        req_res = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "request_revision", "comment": "Please clarify security architecture in Chapter 2."},
        )
        self.assertEqual(req_res.status_code, 200)

        # Author inspects review feedback in queue
        self.login_user(self.uploader_user)
        req_queue = self.client.get(f"/organizations/{self.organization.id}/approval-queue/{doc_id}")
        self.assertEqual(req_queue.status_code, 200)
        self.assertIn("clarify security architecture", req_queue.json()["currentReview"]["decisionComment"])

        # Ordinary member cannot inspect review details
        self.login_user(self.ordinary_member_user)
        self.assertEqual(self.client.get(f"/organizations/{self.organization.id}/approval-queue/{doc_id}").status_code, 403)

        # Author mutates document in revision_requested state
        self.login_user(self.uploader_user)
        patch_ok = self.client.patch(f"/organizations/{self.organization.id}/documents/{doc_id}", json={"description": "Updated Chapter 2"})
        self.assertEqual(patch_ok.status_code, 200)

        # --- State 4: RESUBMISSION, APPROVAL & PUBLICATION ---
        resub = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/submit",
            json={"comment": "Security architecture clarified."},
        )
        self.assertEqual(resub.status_code, 201)

        self.login_user(self.reviewer_user)
        app_res = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "approve", "comment": "Architecture approved for production."},
        )
        self.assertEqual(app_res.status_code, 200)

        # Now document is PUBLISHED!
        # Ordinary member can view metadata, list, and view content inline
        self.login_user(self.ordinary_member_user)
        pub_list = self.client.get(f"/organizations/{self.organization.id}/documents")
        self.assertEqual(pub_list.status_code, 200)
        self.assertIn(doc_id, [d["id"] for d in pub_list.json()["documents"]])

        pub_detail = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}")
        self.assertEqual(pub_detail.status_code, 200)
        self.assertEqual(pub_detail.json()["approval_status"], "published")

        pub_content_inline = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content")
        self.assertEqual(pub_content_inline.status_code, 200)
        self.assertIn("inline", pub_content_inline.headers.get("content-disposition", "").lower())

        # Ordinary member binary download is strictly REJECTED (403 Forbidden)
        pub_content_dl = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content?download=true")
        self.assertEqual(pub_content_dl.status_code, 403)
        self.assertIn("permission to download", pub_content_dl.json()["detail"].lower())

        # Downloader user can download binary (200 OK attachment)
        self.login_user(self.downloader_user)
        dl_ok = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content?download=true")
        self.assertEqual(dl_ok.status_code, 200)
        self.assertIn("attachment", dl_ok.headers.get("content-disposition", "").lower())

        # Manager without download is REJECTED on download (403 Forbidden)
        self.login_user(self.doc_manager_user)
        mgr_dl_denied = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content?download=true")
        self.assertEqual(mgr_dl_denied.status_code, 403)

        # Reviewer without download is REJECTED on download (403 Forbidden)
        self.login_user(self.reviewer_user)
        rev_dl_denied = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content?download=true")
        self.assertEqual(rev_dl_denied.status_code, 403)

        # --- State 5: REPLACEMENT VERSION (v2 draft replacement on published doc) ---
        self.login_user(self.uploader_user)
        rep_v2 = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("v2_spec.pdf", io.BytesIO(PDF_V2_CONTENT), "application/pdf")},
        )
        self.assertEqual(rep_v2.status_code, 200)
        v2_id = rep_v2.json()["document"]["current_version_id"]

        # Ordinary member accessing content gets PUBLISHED v1 (never draft v2!)
        self.login_user(self.ordinary_member_user)
        ord_v1_served = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/content")
        self.assertEqual(ord_v1_served.status_code, 200)
        self.assertIn(b"Version 1 Active Knowledge", ord_v1_served.content)
        self.assertNotIn(b"Version 2 Replacement Candidate", ord_v1_served.content)

        # Ordinary member version listing shows ONLY published v1
        ord_versions = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions")
        self.assertEqual(ord_versions.status_code, 200)
        self.assertEqual(ord_versions.json()["total"], 1)
        self.assertEqual(ord_versions.json()["versions"][0]["version_number"], 1)

        # Privileged reviewer sees both versions
        self.login_user(self.reviewer_user)
        rev_versions = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions")
        self.assertEqual(rev_versions.status_code, 200)
        self.assertEqual(rev_versions.json()["total"], 2)


if __name__ == "__main__":
    unittest.main()
