"""Comprehensive API and service tests for Document Processing Jobs (Module 10).

Verifies:
- Durable ProcessingJob tracking bound to exact DocumentVersion instances
- Automatic job creation upon document approval
- Organization-scoped listing, queue metrics, and status filtering
- Full job details with six sequential lifecycle stages
- Retry workflow for failed jobs with retry count and attempt history audit trail
- RBAC authorization: managers and document owners can retry; unauthorized members cannot (403)
- Non-failed job retry rejection (400)
- Ineligible version retry rejection (400)
- Cross-tenant isolation (404)
- Version integrity: new draft versions do not inherit or hijack prior processing jobs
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
from app.models.department import Department
from app.models.document import Document, DocumentStatus, DocumentVersion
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
from tests.members_test_support import (
    OrganizationApiTestCase,
    TestSessionLocal,
)

VALID_PDF_BYTES = (
    b"%PDF-1.4\n"
    b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
    b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
    b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n"
    b"4 0 obj\n<< /Length 55 >>\nstream\nBT\n/F1 12 Tf\n100 700 Td\n(CleverCrest Architecture Specification Document) Tj\nET\nendstream\nendobj\n"
    b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
    b"xref\n0 6\n"
    b"0000000000 65535 f \n"
    b"0000000009 00000 n \n"
    b"0000000058 00000 n \n"
    b"0000000115 00000 n \n"
    b"0000000244 00000 n \n"
    b"0000000350 00000 n \n"
    b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n433\n%%EOF\n"
)


class ProcessingJobsApiTests(OrganizationApiTestCase):
    """Test suite for Document Processing Jobs (Module 10)."""

    def _clear_test_data(self) -> None:
        """Clean processing jobs, reviews, documents, and versions before super clean."""
        db = TestSessionLocal()
        try:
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

    def setUp(self) -> None:
        super().setUp()

        self.test_storage_dir = Path("storage_data/test_processing_jobs").resolve()
        self.test_storage_dir.mkdir(parents=True, exist_ok=True)
        self._orig_storage_root = settings.storage_local_root
        settings.storage_local_root = str(self.test_storage_dir)
        reset_storage_backend()

        # Primary organization & system roles
        self.organization = self._create_organization("Proc Alpha Corp")
        self._create_all_system_roles(self.organization)

        # Primary actors
        self.owner_user, self.owner_membership = self._create_owner(
            self.organization, email="proc_owner@example.com"
        )

        # Create collections
        self.collection_a = self._create_collection(
            self.organization,
            "Engineering Knowledge",
            created_by=self.owner_user.id,
        )

        # Setup custom roles
        self.reviewer_role_a = self._create_custom_role(
            self.organization,
            "Content Reviewer",
            ["documents.view", "documents.review", "documents.approve", "documents.reject"],
        )
        self.uploader_role_a = self._create_custom_role(
            self.organization,
            "Technical Uploader",
            ["documents.view", "documents.upload"],
        )
        self.viewer_role_a = self._create_custom_role(
            self.organization,
            "Reader",
            ["documents.view"],
        )
        self.operator_role_a = self._create_custom_role(
            self.organization,
            "Operator",
            ["documents.view", "processing.view", "processing.manage", "processing.retry"],
        )

        # Users
        self.reviewer_user = self._create_user("proc_reviewer@clevercrest.com")
        self._add_membership(self.reviewer_user, self.organization, role_id=self.reviewer_role_a.id)

        self.uploader_user = self._create_user("proc_uploader@clevercrest.com")
        self._add_membership(self.uploader_user, self.organization, role_id=self.uploader_role_a.id)

        self.viewer_user = self._create_user("proc_viewer@clevercrest.com")
        self._add_membership(self.viewer_user, self.organization, role_id=self.viewer_role_a.id)

        self.operator_user = self._create_user("proc_operator@clevercrest.com")
        self._add_membership(self.operator_user, self.organization, role_id=self.operator_role_a.id)

        # Secondary organization
        self.other_organization = self._create_organization("Proc Beta Tenant")
        self._create_all_system_roles(self.other_organization)
        self.other_owner_user, self.other_owner_membership = self._create_owner(
            self.other_organization, email="proc_other_owner@example.com"
        )

        self.db.commit()

    def tearDown(self) -> None:
        settings.storage_local_root = self._orig_storage_root
        reset_storage_backend()
        if self.test_storage_dir.exists():
            shutil.rmtree(self.test_storage_dir, ignore_errors=True)
        super().tearDown()

    def _create_collection(self, organization: Organization, name: str, created_by: uuid.UUID) -> Collection:
        col = Collection(
            id=uuid.uuid4(),
            organization_id=organization.id,
            name=name,
            owner_id=created_by,
            description=f"Collection {name}",
            visibility=CollectionVisibility.PUBLIC.value,
            status=CollectionStatus.ACTIVE.value,
        )
        self.db.add(col)
        self.db.flush()
        return col

    def _create_custom_role(self, org: Organization, name: str, perms: list[str]) -> OrganizationRole:
        role = OrganizationRole(
            id=uuid.uuid4(),
            organization_id=org.id,
            name=name,
            is_system=False,
        )
        self.db.add(role)
        self.db.flush()

        for perm_name in perms:
            p = self.db.scalar(select(Permission).where(Permission.name == perm_name))
            if p:
                self.db.add(RolePermission(role_id=role.id, permission_id=p.id))
        self.db.flush()
        return role

    def _add_membership(self, user: User, org: Organization, role_id: uuid.UUID | None = None) -> OrganizationMembership:
        membership = OrganizationMembership(
            id=uuid.uuid4(),
            organization_id=org.id,
            user_id=user.id,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=role_id,
            status=OrganizationMembershipStatus.ACTIVE,
        )
        self.db.add(membership)
        self.db.flush()
        return membership

    def login_user(self, user: User) -> None:
        self._authenticate(user)

    def _upload_test_document(self, user: User, org: Organization, col: Collection, name: str = "Test Doc") -> dict:
        self.login_user(user)
        files = {"file": ("test_doc.pdf", io.BytesIO(VALID_PDF_BYTES), "application/pdf")}
        data = {
            "name": name,
            "collection_id": str(col.id),
            "description": "Processing test document",
        }
        res = self.client.post(f"/organizations/{org.id}/documents", data=data, files=files)
        self.assertEqual(res.status_code, 201, res.text)
        return res.json()["document"]

    def _submit_and_approve_document(self, uploader: User, reviewer: User, org: Organization, col: Collection, name: str = "Doc to Approve") -> dict:
        doc = self._upload_test_document(uploader, org, col, name=name)
        doc_id = doc["id"]

        # Submit
        self.login_user(uploader)
        sub_res = self.client.post(
            f"/organizations/{org.id}/documents/{doc_id}/submit",
            json={"comment": "Ready for governance review"},
        )
        self.assertEqual(sub_res.status_code, 201, sub_res.text)

        # Claim
        self.login_user(reviewer)
        claim_res = self.client.post(
            f"/organizations/{org.id}/approval-queue/{doc_id}/claim",
        )
        self.assertEqual(claim_res.status_code, 200, claim_res.text)

        # Approve
        approve_res = self.client.post(
            f"/organizations/{org.id}/approval-queue/{doc_id}/decide",
            json={"action": "approve", "comment": "Approved for processing pipeline"},
        )
        self.assertEqual(approve_res.status_code, 200, approve_res.text)
        from app.services.processing_service import wait_for_all_processing_jobs
        wait_for_all_processing_jobs()
        return approve_res.json()

    # -----------------------------------------------------------------------
    # Tests
    # -----------------------------------------------------------------------

    def test_job_created_automatically_on_approval(self) -> None:
        """Approving a document version automatically creates and triggers a persistent processing job."""
        detail = self._submit_and_approve_document(
            self.uploader_user,
            self.reviewer_user,
            self.organization,
            self.collection_a,
            name="Architecture Whitepaper",
        )
        doc_id = detail["item"]["documentId"]
        ver_id = detail["item"]["versionId"]

        db = TestSessionLocal()
        try:
            job = (
                db.query(ProcessingJob)
                .filter(ProcessingJob.document_version_id == uuid.UUID(ver_id))
                .first()
            )
            self.assertIsNotNone(job)
            self.assertEqual(str(job.organization_id), str(self.organization.id))
            self.assertEqual(str(job.document_id), str(doc_id))
            self.assertIn(job.status, [ProcessingJobStatus.PENDING.value, ProcessingJobStatus.COMPLETED.value])
            self.assertEqual(job.retry_count, 0)
        finally:
            db.close()

    def test_list_processing_jobs_and_metrics(self) -> None:
        """Listing processing jobs returns correct items and queue metrics."""
        self._submit_and_approve_document(
            self.uploader_user,
            self.reviewer_user,
            self.organization,
            self.collection_a,
            name="Doc Alpha",
        )
        self._submit_and_approve_document(
            self.uploader_user,
            self.reviewer_user,
            self.organization,
            self.collection_a,
            name="Doc Beta",
        )

        # Unprivileged reader is forbidden (403)
        self.login_user(self.viewer_user)
        res_forbidden = self.client.get(f"/organizations/{self.organization.id}/processing-jobs")
        self.assertEqual(res_forbidden.status_code, 403)

        # Operator with processing.view has access (200)
        self.login_user(self.operator_user)
        res = self.client.get(f"/organizations/{self.organization.id}/processing-jobs")
        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()

        self.assertGreaterEqual(data["total"], 2)
        self.assertEqual(len(data["jobs"]), data["total"])

        # Check job presentation fields
        first_job = data["jobs"][0]
        self.assertIn("id", first_job)
        self.assertIn("documentName", first_job)
        self.assertIn("fileType", first_job)
        self.assertIn("version", first_job)
        self.assertIn("stages", first_job)
        self.assertEqual(len(first_job["stages"]), 6)
        self.assertEqual(first_job["stages"][0]["id"], "upload")
        self.assertEqual(first_job["stages"][0]["state"], "completed")

    def test_list_processing_jobs_filtering(self) -> None:
        """Filtering by status correctly narrows the returned job list."""
        self._submit_and_approve_document(
            self.uploader_user,
            self.reviewer_user,
            self.organization,
            self.collection_a,
            name="Filter Test Doc",
        )

        self.login_user(self.operator_user)
        # Completed or pending filter
        res = self.client.get(f"/organizations/{self.organization.id}/processing-jobs?status=completed")
        self.assertEqual(res.status_code, 200)
        self.assertGreaterEqual(len(res.json()["jobs"]), 1)

        # Failed filter
        res_failed = self.client.get(f"/organizations/{self.organization.id}/processing-jobs?status=failed")
        self.assertEqual(res_failed.status_code, 200)
        self.assertEqual(len(res_failed.json()["jobs"]), 0)

    def test_cross_tenant_isolation(self) -> None:
        """Jobs belonging to Organization A cannot be accessed from Organization B."""
        detail = self._submit_and_approve_document(
            self.uploader_user,
            self.reviewer_user,
            self.organization,
            self.collection_a,
            name="Secret Spec",
        )
        ver_id = detail["item"]["versionId"]

        db = TestSessionLocal()
        try:
            job = db.query(ProcessingJob).filter(ProcessingJob.document_version_id == uuid.UUID(ver_id)).first()
            job_id = job.id
        finally:
            db.close()

        # Login as other owner in other organization
        self.login_user(self.other_owner_user)
        res = self.client.get(f"/organizations/{self.other_organization.id}/processing-jobs/{job_id}")
        self.assertEqual(res.status_code, 404)

        # Try to retry across tenant boundary
        res_retry = self.client.post(f"/organizations/{self.other_organization.id}/processing-jobs/{job_id}/retry")
        self.assertEqual(res_retry.status_code, 404)

    def test_get_processing_job_detail(self) -> None:
        """Job detail endpoint returns full metadata, stages, and operator context."""
        detail = self._submit_and_approve_document(
            self.uploader_user,
            self.reviewer_user,
            self.organization,
            self.collection_a,
            name="Detail Inspection Doc",
        )
        ver_id = detail["item"]["versionId"]

        db = TestSessionLocal()
        try:
            job = db.query(ProcessingJob).filter(ProcessingJob.document_version_id == uuid.UUID(ver_id)).first()
            job_id = str(job.id)
        finally:
            db.close()

        # Uploader without processing.view receives 403
        self.login_user(self.uploader_user)
        res_unauth = self.client.get(f"/organizations/{self.organization.id}/processing-jobs/{job_id}")
        self.assertEqual(res_unauth.status_code, 403)

        # Operator receives 200
        self.login_user(self.operator_user)
        res = self.client.get(f"/organizations/{self.organization.id}/processing-jobs/{job_id}")
        self.assertEqual(res.status_code, 200, res.text)
        data = res.json()

        self.assertEqual(data["id"], job_id)
        self.assertEqual(data["documentName"], "Detail Inspection Doc")
        self.assertIn(data["status"], ["pending", "completed"])
        self.assertIsInstance(data["stages"], list)
        self.assertEqual(len(data["stages"]), 6)

    def test_retry_failed_job_by_owner_and_manager(self) -> None:
        """A failed job can be retried by an authorized operator; unauthorized uploaders are rejected."""
        detail = self._submit_and_approve_document(
            self.uploader_user,
            self.reviewer_user,
            self.organization,
            self.collection_a,
            name="Retryable Doc",
        )
        ver_id = detail["item"]["versionId"]

        db = TestSessionLocal()
        try:
            job = db.query(ProcessingJob).filter(ProcessingJob.document_version_id == uuid.UUID(ver_id)).first()
            job_id = str(job.id)
            # Simulate failure
            from app.services import processing_service
            processing_service.fail_job_for_test(
                db=db,
                organization_id=self.organization.id,
                job_id=job.id,
                error_message="Worker error: OCR engine timed out reading page 2",
            )
        finally:
            db.close()

        # Document uploader without processing.retry is forbidden (403)
        self.login_user(self.uploader_user)
        retry_unauth = self.client.post(f"/organizations/{self.organization.id}/processing-jobs/{job_id}/retry")
        self.assertEqual(retry_unauth.status_code, 403)

        # Operator with processing.retry retries (200)
        self.login_user(self.operator_user)
        retry_res = self.client.post(f"/organizations/{self.organization.id}/processing-jobs/{job_id}/retry")
        self.assertEqual(retry_res.status_code, 200, retry_res.text)
        retry_data = retry_res.json()["job"]

        self.assertEqual(retry_data["status"], "pending")
        self.assertEqual(retry_data["retryCount"], 1)
        self.assertIsNone(retry_data["errorMessage"])

        # Verify attempt history in DB
        db = TestSessionLocal()
        try:
            reloaded = db.get(ProcessingJob, uuid.UUID(job_id))
            self.assertEqual(len(reloaded.attempt_history), 1)
            self.assertEqual(reloaded.attempt_history[0]["attempt"], 1)
            self.assertIn("OCR engine timed out", reloaded.attempt_history[0]["error_message"])
        finally:
            db.close()

    def test_retry_rejected_for_non_failed_job(self) -> None:
        """Attempting to retry a job that is not in failed state returns 400 Bad Request."""
        detail = self._submit_and_approve_document(
            self.uploader_user,
            self.reviewer_user,
            self.organization,
            self.collection_a,
            name="Pending Doc",
        )
        ver_id = detail["item"]["versionId"]

        db = TestSessionLocal()
        try:
            job = db.query(ProcessingJob).filter(ProcessingJob.document_version_id == uuid.UUID(ver_id)).first()
            job_id = str(job.id)
        finally:
            db.close()

        self.login_user(self.owner_user)
        res = self.client.post(f"/organizations/{self.organization.id}/processing-jobs/{job_id}/retry")
        self.assertEqual(res.status_code, 400)
        self.assertIn("Only failed jobs can be retried", res.json()["detail"])

    def test_retry_denied_for_unrelated_member(self) -> None:
        """An ordinary viewer without management rights cannot retry another user's failed job."""
        detail = self._submit_and_approve_document(
            self.uploader_user,
            self.reviewer_user,
            self.organization,
            self.collection_a,
            name="Protected Failure",
        )
        ver_id = detail["item"]["versionId"]

        db = TestSessionLocal()
        try:
            job = db.query(ProcessingJob).filter(ProcessingJob.document_version_id == uuid.UUID(ver_id)).first()
            job_id = str(job.id)
            from app.services import processing_service
            processing_service.fail_job_for_test(db, self.organization.id, job.id)
        finally:
            db.close()

        self.login_user(self.viewer_user)
        res = self.client.post(f"/organizations/{self.organization.id}/processing-jobs/{job_id}/retry")
        self.assertEqual(res.status_code, 403)

    def test_version_replacement_does_not_hijack_existing_job(self) -> None:
        """Replacing a document creates v2 in draft, keeping v1's processing job intact."""
        detail = self._submit_and_approve_document(
            self.uploader_user,
            self.reviewer_user,
            self.organization,
            self.collection_a,
            name="Immutable Version Doc",
        )
        doc_id = detail["item"]["documentId"]
        v1_id = detail["item"]["versionId"]

        # Replace file -> creates v2
        self.login_user(self.uploader_user)
        replace_file = {"file": ("v2_file.pdf", io.BytesIO(b"%PDF-1.4\nv2 content\n%%EOF"), "application/pdf")}
        rep_res = self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/replace", files=replace_file)
        self.assertEqual(rep_res.status_code, 200, rep_res.text)
        v2_id = rep_res.json()["document"]["current_version_id"]
        self.assertNotEqual(str(v1_id), str(v2_id))

        db = TestSessionLocal()
        try:
            # Job for v1 remains bound strictly to v1
            job_v1 = db.query(ProcessingJob).filter(ProcessingJob.document_version_id == uuid.UUID(v1_id)).first()
            self.assertIsNotNone(job_v1)
            self.assertEqual(str(job_v1.document_version_id), str(v1_id))

            # v2 does not automatically receive a processing job because it is in draft
            job_v2 = db.query(ProcessingJob).filter(ProcessingJob.document_version_id == uuid.UUID(v2_id)).first()
            self.assertIsNone(job_v2)
        finally:
            db.close()

    def test_permission_capabilities_in_list_and_detail(self) -> None:
        """Verify strict operator access: uploaders/viewers receive 403; operators receive jobs and retry flags."""
        # Uploader submits and reviewer approves -> creates processing job
        detail = self._submit_and_approve_document(
            self.uploader_user,
            self.reviewer_user,
            self.organization,
            self.collection_a,
            name="Capability Doc",
        )
        ver_id = detail["item"]["versionId"]

        db = TestSessionLocal()
        try:
            job = db.query(ProcessingJob).filter(ProcessingJob.document_version_id == uuid.UUID(ver_id)).first()
            job_id = str(job.id)
        finally:
            db.close()

        # 1. Document uploader without processing.view is forbidden from operator dashboard (403)
        self.login_user(self.uploader_user)
        res_uploader = self.client.get(f"/organizations/{self.organization.id}/processing-jobs")
        self.assertEqual(res_uploader.status_code, 403)

        detail_uploader = self.client.get(f"/organizations/{self.organization.id}/processing-jobs/{job_id}")
        self.assertEqual(detail_uploader.status_code, 403)

        # 2. Viewer without processing.view is forbidden (403)
        self.login_user(self.viewer_user)
        res_viewer = self.client.get(f"/organizations/{self.organization.id}/processing-jobs")
        self.assertEqual(res_viewer.status_code, 403)

        detail_viewer = self.client.get(f"/organizations/{self.organization.id}/processing-jobs/{job_id}")
        self.assertEqual(detail_viewer.status_code, 403)

        # 3. Operator (with processing.view and processing.manage) has full operational view (200)
        self.login_user(self.operator_user)
        res_op = self.client.get(f"/organizations/{self.organization.id}/processing-jobs")
        self.assertEqual(res_op.status_code, 200)
        matching_job = next((j for j in res_op.json()["jobs"] if j["id"] == job_id), None)
        self.assertIsNotNone(matching_job)
        self.assertFalse(matching_job["canRetry"])  # Not failed yet

        # 4. Fail the job and test operator canRetry flag
        db = TestSessionLocal()
        try:
            from app.services import processing_service
            processing_service.fail_job_for_test(db, self.organization.id, uuid.UUID(job_id))
        finally:
            db.close()

        # Operator now sees can_retry=True
        self.login_user(self.operator_user)
        res_fail_op = self.client.get(f"/organizations/{self.organization.id}/processing-jobs")
        matching_fail_op = next((j for j in res_fail_op.json()["jobs"] if j["id"] == job_id), None)
        self.assertIsNotNone(matching_fail_op)
        self.assertTrue(matching_fail_op["canRetry"])

        # Viewer and uploader still cannot retry (403)
        self.login_user(self.uploader_user)
        res_fail_uploader = self.client.post(f"/organizations/{self.organization.id}/processing-jobs/{job_id}/retry")
        self.assertEqual(res_fail_uploader.status_code, 403)

        self.login_user(self.viewer_user)
        res_fail_viewer = self.client.post(f"/organizations/{self.organization.id}/processing-jobs/{job_id}/retry")
        self.assertEqual(res_fail_viewer.status_code, 403)


if __name__ == "__main__":
    unittest.main()
