"""Comprehensive API tests for Document Governance and Approval Workflow (Module 9).

Verifies:
- Complete status lifecycle: Draft -> Submitted -> Under Review -> Approved / Rejected / Revision Requested -> Published
- Persistent review records and immutable review audit history (DocumentReview & DocumentReviewEvent)
- Separation of duties: submitter cannot self-approve their own submission (403)
- Mandatory comments on rejection and revision requests (400)
- Resubmission workflow from revision_requested back to submitted
- Version integrity: replacement does not inherit approval; exact DocumentVersion is reviewed
- Multi-tenancy isolation: cross-tenant queue, detail, and decision access returns 404
- RBAC permissions: documents.manage for submit/publish; documents.review/approve/reject for reviewers
- Custom Reviewer role permissions assignment
- Retrieval eligibility boundary: only approved/published/indexed versions on active docs are eligible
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
from app.models.role_permission import RolePermission
from app.models.user import User
from app.services.approval_service import is_version_eligible_for_retrieval
from tests.members_test_support import (
    OrganizationApiTestCase,
    TestSessionLocal,
)

VALID_PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"


class DocumentApprovalApiTests(OrganizationApiTestCase):
    """Test suite for Document Governance and Approval Workflow (Module 9)."""

    def _clear_test_data(self) -> None:
        """Clean all document, review, version, and collection rows before memberships."""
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

        self.test_storage_dir = Path("storage_data/test_approvals").resolve()
        self.test_storage_dir.mkdir(parents=True, exist_ok=True)
        self._orig_storage_root = settings.storage_local_root
        settings.storage_local_root = str(self.test_storage_dir)
        reset_storage_backend()

        # Primary organization & system roles
        self.organization = self._create_organization("Gov Alpha Corp")
        self._create_all_system_roles(self.organization)

        # Primary actors
        self.owner_user, self.owner_membership = self._create_owner(
            self.organization, email="gov_owner@example.com"
        )
        self.admin_user = self._create_user("gov_admin@example.com")
        self.admin_membership = self._create_membership(
            self.admin_user, self.organization, role_name="admin"
        )
        self.member_user = self._create_user("gov_member@example.com")
        self.member_membership = self._create_membership(
            self.member_user, self.organization, role_name="member"
        )
        self.viewer_user = self._create_user("gov_viewer@example.com")
        self.viewer_membership = self._create_membership(
            self.viewer_user, self.organization, role_name="viewer"
        )

        # Primary collection
        self.collection = self._create_collection(
            organization=self.organization,
            owner=self.owner_user,
            name="Compliance Shelf",
        )

        # Secondary tenant for isolation tests
        self.other_organization = self._create_organization("Gov Beta Tenant")
        self._create_all_system_roles(self.other_organization)
        self.other_owner_user, self.other_owner_membership = self._create_owner(
            self.other_organization, email="other_gov_owner@example.com"
        )
        self.other_collection = self._create_collection(
            organization=self.other_organization,
            owner=self.other_owner_user,
            name="Beta Compliance Shelf",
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
            description="Test collection for approval tests",
            tags=["test"],
            status=CollectionStatus.ACTIVE,
            visibility=CollectionVisibility.INTERNAL,
        )
        self.db.add(col)
        self.db.commit()
        self.db.refresh(col)
        return col

    def _set_current_user(self, user: User) -> None:
        self._authenticate(user)

    def _upload_document(
        self,
        content: bytes = VALID_PDF_BYTES,
        filename: str = "security_policy.pdf",
        collection_id: uuid.UUID | None = None,
        organization: Organization | None = None,
        name: str | None = "Security Policy",
        user: User | None = None,
    ):
        acting_user = user or self.owner_user
        self._authenticate(acting_user)

        target_org = organization or self.organization
        target_col_id = collection_id or self.collection.id
        files = {"file": (filename, io.BytesIO(content), "application/pdf")}
        data = {
            "collection_id": str(target_col_id),
            "name": name or "Security Policy",
            "description": "Standard operating policy",
            "tags": "policy, security",
            "language": "en",
        }

        return self.client.post(
            f"/organizations/{target_org.id}/documents",
            files=files,
            data=data,
        )

    # =========================================================================
    # A. Lifecycle & Persistence Tests
    # =========================================================================

    def test_submit_draft_document_for_review_and_queue_listing(self) -> None:
        """Verify upload starts as draft, submit places it in queue with review records."""
        self._set_current_user(self.owner_user)

        # 1. Upload -> starts in draft
        up_res = self._upload_document()
        self.assertEqual(up_res.status_code, 201)
        doc = up_res.json()["document"]
        doc_id = doc["id"]
        v1_id = doc["current_version_id"]

        self.assertEqual(doc["approval_status"], "draft")
        self.assertEqual(doc["current_version"]["approval_status"], "draft")

        # Not in approval queue yet
        q_before = self.client.get(f"/organizations/{self.organization.id}/approval-queue")
        self.assertEqual(q_before.status_code, 200)
        self.assertEqual(q_before.json()["total"], 0)

        # 2. Submit for review
        sub_res = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/submit",
            json={"comment": "Ready for governance review"},
        )
        self.assertEqual(sub_res.status_code, 201)
        detail = sub_res.json()
        self.assertEqual(detail["status"], "submitted")
        self.assertEqual(detail["item"]["documentName"], "Security Policy")
        self.assertEqual(detail["item"]["version"], "v1")
        self.assertEqual(len(detail["item"]["approvalHistory"]), 1)
        self.assertEqual(detail["item"]["approvalHistory"][0]["action"], "Submitted for approval")

        # 3. Document and version status updated
        doc_after = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}").json()
        self.assertEqual(doc_after["approval_status"], "submitted")
        self.assertEqual(doc_after["current_version"]["approval_status"], "submitted")

        # 4. Now appears in approval queue
        q_after = self.client.get(f"/organizations/{self.organization.id}/approval-queue")
        self.assertEqual(q_after.status_code, 200)
        q_data = q_after.json()
        self.assertEqual(q_data["total"], 1)
        self.assertEqual(q_data["items"][0]["documentId"], doc_id)
        self.assertEqual(q_data["items"][0]["status"], "submitted")

        # Test queue status filters
        q_pending = self.client.get(f"/organizations/{self.organization.id}/approval-queue?status=pending").json()
        self.assertEqual(q_pending["total"], 1)
        q_all = self.client.get(f"/organizations/{self.organization.id}/approval-queue?status=all").json()
        self.assertEqual(q_all["total"], 1)
        q_completed = self.client.get(f"/organizations/{self.organization.id}/approval-queue?status=completed").json()
        self.assertEqual(q_completed["total"], 0)

    def test_claim_and_place_under_review(self) -> None:
        """Verify reviewer claiming an item moves it to under_review and sets reviewer identity."""
        self._set_current_user(self.owner_user)
        up = self._upload_document()
        doc_id = up.json()["document"]["id"]
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")

        # Switch to Admin (reviewer)
        self._set_current_user(self.admin_user)

        claim_res = self.client.post(f"/organizations/{self.organization.id}/approval-queue/{doc_id}/claim")
        self.assertEqual(claim_res.status_code, 200)
        data = claim_res.json()
        self.assertEqual(data["status"], "under_review")
        self.assertIsNotNone(data["reviewerId"])
        self.assertEqual(data["item"]["reviewerName"], f"{self.admin_user.first_name} {self.admin_user.last_name or ''}".strip())

        # Review events record the claim
        history = data["item"]["approvalHistory"]
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["action"], "Placed under review")

    def test_approve_lifecycle_separation_of_duties(self) -> None:
        """Verify separation of duties: submitter cannot self-approve; another reviewer must approve."""
        self._set_current_user(self.owner_user)
        up = self._upload_document()
        doc_id = up.json()["document"]["id"]
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")

        # Submitter (Owner) attempts to approve their own document -> 403 Forbidden!
        self_appr = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "approve", "comment": "I approve my own work"},
        )
        self.assertEqual(self_appr.status_code, 403)
        self.assertIn("separation of duties", self_appr.json()["detail"].lower())

        # Submitter attempts to claim their own document -> 403 Forbidden!
        self_claim = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/claim",
        )
        self.assertEqual(self_claim.status_code, 403)
        self.assertIn("separation of duties", self_claim.json()["detail"].lower())

        # Submitter attempts to request revision on their own document -> 403 Forbidden!
        self_rev = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "request_revision", "comment": "I request revision on my own work"},
        )
        self.assertEqual(self_rev.status_code, 403)
        self.assertIn("separation of duties", self_rev.json()["detail"].lower())

        # Switch to Admin (separate authorized reviewer)
        self._set_current_user(self.admin_user)

        appr_res = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "approve", "comment": "Thoroughly verified, looks great."},
        )
        self.assertEqual(appr_res.status_code, 200)
        data = appr_res.json()
        self.assertEqual(data["status"], "published")
        self.assertEqual(data["decision"], "approve")

        # Document and version reflect published status
        doc_res = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}").json()
        self.assertEqual(doc_res["approval_status"], "published")

        # Retrieval eligibility check
        db = TestSessionLocal()
        try:
            doc_orm = db.get(Document, uuid.UUID(doc_id))
            ver_orm = db.get(DocumentVersion, doc_orm.current_version_id)
            self.assertTrue(is_version_eligible_for_retrieval(ver_orm, doc_orm))
        finally:
            db.close()

    def test_reject_requires_comment(self) -> None:
        """Verify rejection requires mandatory comment and transitions status to rejected."""
        self._set_current_user(self.owner_user)
        up = self._upload_document()
        doc_id = up.json()["document"]["id"]
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")

        self._set_current_user(self.admin_user)

        # Attempt reject without comment -> 400 Bad Request
        rej_no_comment = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "reject", "comment": ""},
        )
        self.assertEqual(rej_no_comment.status_code, 400)
        self.assertIn("comment", rej_no_comment.json()["detail"].lower())

        # Attempt reject with short comment (< 5 chars) -> 400
        rej_short = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "reject", "comment": "no"},
        )
        self.assertEqual(rej_short.status_code, 400)

        # Valid rejection
        rej_valid = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "reject", "comment": "Policy references outdated compliance regulations."},
        )
        self.assertEqual(rej_valid.status_code, 200)
        data = rej_valid.json()
        self.assertEqual(data["status"], "rejected")
        self.assertEqual(data["decision"], "reject")
        self.assertIn("outdated", data["comment"])

        # Retrieval eligibility is False
        db = TestSessionLocal()
        try:
            doc_orm = db.get(Document, uuid.UUID(doc_id))
            ver_orm = db.get(DocumentVersion, doc_orm.current_version_id)
            self.assertFalse(is_version_eligible_for_retrieval(ver_orm, doc_orm))
        finally:
            db.close()

    def test_request_revision_and_resubmit_lifecycle(self) -> None:
        """Verify revision request flow and submitter resubmission."""
        self._set_current_user(self.owner_user)
        up = self._upload_document()
        doc_id = up.json()["document"]["id"]
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")

        self._set_current_user(self.admin_user)

        # Revision request without comment -> 400
        rev_fail = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "request_revision", "comment": "bad"},
        )
        self.assertEqual(rev_fail.status_code, 400)

        # Valid revision request
        rev_res = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "request_revision", "comment": "Please expand section 3 on encryption standards."},
        )
        self.assertEqual(rev_res.status_code, 200)
        self.assertEqual(rev_res.json()["status"], "revision_requested")

        # Submitter addresses feedback and resubmits
        self._set_current_user(self.owner_user)
        resub_res = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/resubmit",
            json={"comment": "Section 3 has been updated with AES-256 specifications."},
        )
        self.assertEqual(resub_res.status_code, 200)
        self.assertEqual(resub_res.json()["status"], "submitted")

        # Admin reviewer approves resubmitted version
        self._set_current_user(self.admin_user)
        appr = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "approve", "comment": "AES-256 additions verified."},
        )
        self.assertEqual(appr.status_code, 200)
        self.assertEqual(appr.json()["status"], "published")

    def test_publish_approved_version(self) -> None:
        """Verify publishing an approved version, and rejection when publishing unapproved versions."""
        self._set_current_user(self.owner_user)
        up = self._upload_document()
        doc_id = up.json()["document"]["id"]

        # Attempting to publish draft -> 400 Bad Request
        pub_draft = self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/publish")
        self.assertEqual(pub_draft.status_code, 404)  # No review record exists yet

        # Submit and approve
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")
        self._set_current_user(self.admin_user)
        self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "approve", "comment": "Approved for publication"},
        )

        # Owner publishes approved document
        self._set_current_user(self.owner_user)
        pub_res = self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/publish")
        self.assertEqual(pub_res.status_code, 200)
        self.assertEqual(pub_res.json()["status"], "published")

        # Retrieval eligible
        db = TestSessionLocal()
        try:
            doc_orm = db.get(Document, uuid.UUID(doc_id))
            ver_orm = db.get(DocumentVersion, doc_orm.current_version_id)
            self.assertTrue(is_version_eligible_for_retrieval(ver_orm, doc_orm))
        finally:
            db.close()

    def test_invalid_state_transitions_rejected(self) -> None:
        """Verify invalid lifecycle transitions return 400 Bad Request."""
        self._set_current_user(self.owner_user)
        up = self._upload_document()
        doc_id = up.json()["document"]["id"]

        # Cannot resubmit when not in revision_requested
        resub_invalid = self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/resubmit")
        self.assertEqual(resub_invalid.status_code, 404)

        # Submit -> approve
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")
        self._set_current_user(self.admin_user)
        self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "approve", "comment": "Approved"},
        )

        # Cannot re-decide an approved review without a new submission
        dup_appr = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "reject", "comment": "Trying to reject after approved"},
        )
        self.assertEqual(dup_appr.status_code, 400)
        self.assertIn("cannot decide review", dup_appr.json()["detail"].lower())

    # =========================================================================
    # B. Version Integrity & Content Replacement
    # =========================================================================

    def test_replacement_version_starts_as_draft_and_does_not_inherit_approval(self) -> None:
        """Verify that when an approved document is replaced, Version 2 starts as draft and does NOT inherit approval."""
        self._set_current_user(self.owner_user)
        up = self._upload_document(VALID_PDF_BYTES, "v1.pdf")
        doc_id = up.json()["document"]["id"]
        v1_id = up.json()["document"]["current_version_id"]

        # Submit and approve Version 1
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")
        self._set_current_user(self.admin_user)
        self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "approve", "comment": "v1 approved"},
        )

        # Verify v1 is published
        v_res = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions").json()
        self.assertEqual(v_res["versions"][0]["approval_status"], "published")

        # Submitter uploads Version 2 (replace file)
        self._set_current_user(self.owner_user)
        rep = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/replace",
            files={"file": ("v2.pdf", io.BytesIO(VALID_PDF_BYTES + b"\n%v2 changes"), "application/pdf")},
        )
        self.assertEqual(rep.status_code, 200)
        doc_after_rep = rep.json()["document"]

        # CRITICAL CHECK: Version 2 is current, and its status is DRAFT (NOT approved!)
        self.assertEqual(doc_after_rep["current_version_number"], 2)
        self.assertEqual(doc_after_rep["approval_status"], "draft")
        self.assertEqual(doc_after_rep["current_version"]["approval_status"], "draft")

        # Version 1 in historical record REMAINS published
        v_list = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}/versions").json()
        self.assertEqual(v_list["versions"][0]["version_number"], 2)
        self.assertEqual(v_list["versions"][0]["approval_status"], "draft")
        self.assertEqual(v_list["versions"][1]["version_number"], 1)
        self.assertEqual(v_list["versions"][1]["approval_status"], "published")

        # Retrieval check: Version 2 is NOT eligible; Version 1 is eligible
        db = TestSessionLocal()
        try:
            doc_orm = db.get(Document, uuid.UUID(doc_id))
            ver1 = db.get(DocumentVersion, uuid.UUID(v1_id))
            ver2 = db.get(DocumentVersion, doc_orm.current_version_id)
            self.assertFalse(is_version_eligible_for_retrieval(ver2, doc_orm))
            self.assertTrue(is_version_eligible_for_retrieval(ver1, doc_orm))
        finally:
            db.close()

    # =========================================================================
    # C. RBAC & Custom Role Tests
    # =========================================================================

    def test_rbac_and_custom_reviewer_role(self) -> None:
        """Verify role permissions: Member/Viewer blocked; Custom Reviewer role succeeds."""
        self._set_current_user(self.owner_user)
        up = self._upload_document()
        doc_id = up.json()["document"]["id"]

        # 1. Member cannot submit (lacks documents.manage / documents.upload)
        self._set_current_user(self.member_user)
        m_sub = self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")
        self.assertEqual(m_sub.status_code, 403)

        # 2. Viewer cannot view approval queue (lacks documents.review)
        self._set_current_user(self.viewer_user)
        v_q = self.client.get(f"/organizations/{self.organization.id}/approval-queue")
        self.assertEqual(v_q.status_code, 403)

        # 3. Create Custom Role "Reviewer" with review/approve/reject permissions
        self._set_current_user(self.owner_user)
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")

        custom_user = self._create_user("custom_reviewer@example.com")
        self.db.commit()
        db = TestSessionLocal()
        try:
            rev_role = OrganizationRole(
                organization_id=self.organization.id,
                name="Document Reviewer",
                description="Auditor responsible for document approvals",
                is_system=False,
            )
            db.add(rev_role)
            db.flush()

            # Assign review permissions
            perm_names = ["documents.view", "documents.review", "documents.approve", "documents.reject"]
            for pname in perm_names:
                perm = db.scalar(select(Permission).where(Permission.name == pname))
                if perm:
                    db.add(RolePermission(role_id=rev_role.id, permission_id=perm.id))

            # Assign user to membership with custom role
            mem = OrganizationMembership(
                user_id=custom_user.id,
                organization_id=self.organization.id,
                status=OrganizationMembershipStatus.ACTIVE,
                role=OrganizationMembershipRole.MEMBER,
                organization_role_id=rev_role.id,
            )
            db.add(mem)
            db.commit()
        finally:
            db.close()

        # 4. Custom Reviewer can list queue, claim review, and approve!
        self._set_current_user(custom_user)
        q_rev = self.client.get(f"/organizations/{self.organization.id}/approval-queue")
        self.assertEqual(q_rev.status_code, 200)
        self.assertEqual(q_rev.json()["total"], 1)

        claim_rev = self.client.post(f"/organizations/{self.organization.id}/approval-queue/{doc_id}/claim")
        self.assertEqual(claim_rev.status_code, 200)

        appr_rev = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={"action": "approve", "comment": "Audited and approved by custom reviewer role"},
        )
        self.assertEqual(appr_rev.status_code, 200)
        self.assertEqual(appr_rev.json()["status"], "published")

        # But Custom Reviewer cannot publish because they lack documents.manage
        pub_rev = self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/publish")
        self.assertEqual(pub_rev.status_code, 403)

    # =========================================================================
    # D. Multi-Tenancy Isolation
    # =========================================================================

    def test_multi_tenant_isolation_on_governance(self) -> None:
        """Verify that organization B cannot view or decide reviews belonging to organization A."""
        # Org A has a submitted document
        self._set_current_user(self.owner_user)
        up_a = self._upload_document(VALID_PDF_BYTES, "org_a.pdf")
        doc_a_id = up_a.json()["document"]["id"]
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_a_id}/submit")

        # Switch to Org B owner
        self._set_current_user(self.other_owner_user)

        # Org B queue is empty
        q_b = self.client.get(f"/organizations/{self.other_organization.id}/approval-queue")
        self.assertEqual(q_b.status_code, 200)
        self.assertEqual(q_b.json()["total"], 0)

        # Org B user cannot view Org A document review detail -> 404
        self.assertEqual(
            self.client.get(f"/organizations/{self.other_organization.id}/approval-queue/{doc_a_id}").status_code,
            404,
        )

        # Org B user cannot claim Org A review -> 404
        self.assertEqual(
            self.client.post(f"/organizations/{self.other_organization.id}/approval-queue/{doc_a_id}/claim").status_code,
            404,
        )

        # Org B user cannot decide Org A review -> 404
        self.assertEqual(
            self.client.post(
                f"/organizations/{self.other_organization.id}/approval-queue/{doc_a_id}/decide",
                json={"action": "approve", "comment": "Cross-tenant intrusion attempt"},
            ).status_code,
            404,
        )

    # =========================================================================
    # E. Archived Document Restrictions
    # =========================================================================

    def test_cannot_submit_or_review_archived_document(self) -> None:
        """Verify that archived documents cannot be submitted or reviewed."""
        self._set_current_user(self.owner_user)
        up = self._upload_document()
        doc_id = up.json()["document"]["id"]

        # Archive document
        self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/archive")

        # Attempt to submit archived document -> 400 Bad Request
        sub_res = self.client.post(f"/organizations/{self.organization.id}/documents/{doc_id}/submit")
        self.assertEqual(sub_res.status_code, 400)
        self.assertIn("archived", sub_res.json()["detail"].lower())

    # =========================================================================
    # F. Retrieval Eligibility Comprehensive Contract
    # =========================================================================

    def test_retrieval_eligibility_contract(self) -> None:
        """Unit verification of the exact is_version_eligible_for_retrieval contract."""
        class MockDoc:
            status = DocumentStatus.ACTIVE

        class MockVersion:
            approval_status = "draft"
            document = MockDoc()

        doc = MockDoc()
        ver = MockVersion()

        # Unapproved states are strictly ineligible
        for invalid_status in ["draft", "submitted", "under_review", "rejected", "revision_requested", "unknown"]:
            ver.approval_status = invalid_status
            self.assertFalse(is_version_eligible_for_retrieval(ver, doc))

        # Approved states are eligible
        for valid_status in ["approved", "published", "indexed"]:
            ver.approval_status = valid_status
            self.assertTrue(is_version_eligible_for_retrieval(ver, doc))

        # Archived document is NEVER eligible even if version was approved
        doc.status = DocumentStatus.ARCHIVED
        ver.document.status = DocumentStatus.ARCHIVED
        for valid_status in ["approved", "published", "indexed"]:
            ver.approval_status = valid_status
            self.assertFalse(is_version_eligible_for_retrieval(ver, doc))

    def test_review_comment_confidentiality_requester_vs_unrelated_member(self) -> None:
        """Verify review comment confidentiality: requester & reviewer see comments; unrelated member gets 403."""
        role_uploader = self._create_custom_role(
            self.organization,
            name="Confidential Uploader Role",
            permission_names=["organization.view", "documents.view", "documents.upload"],
        )
        uploader_user = self._create_user("conf_uploader@example.com")
        self.db.add(OrganizationMembership(
            user_id=uploader_user.id,
            organization_id=self.organization.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=role_uploader.id,
        ))

        role_reviewer = self._create_custom_role(
            self.organization,
            name="Confidential Reviewer Role",
            permission_names=["organization.view", "documents.view", "documents.review", "documents.approve"],
        )
        reviewer_user = self._create_user("conf_reviewer@example.com")
        self.db.add(OrganizationMembership(
            user_id=reviewer_user.id,
            organization_id=self.organization.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=role_reviewer.id,
        ))
        self.db.commit()

        # 1. Requester uploads and submits
        self._set_current_user(uploader_user)
        up = self._upload_document(name="Confidentiality Test Doc", user=uploader_user)
        self.assertEqual(up.status_code, 201)
        doc_id = up.json()["document"]["id"]

        sub = self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/submit",
            json={"comment": "Please review my work"},
        )
        self.assertEqual(sub.status_code, 201)

        # 2. Reviewer claims and requests revision with comment
        self._set_current_user(reviewer_user)
        self.client.post(f"/organizations/{self.organization.id}/approval-queue/{doc_id}/claim")
        dec = self.client.post(
            f"/organizations/{self.organization.id}/approval-queue/{doc_id}/decide",
            json={
                "action": "request_revision",
                "comment": "CONFIDENTIAL_INSTRUCTION: Please rewrite Section 3 for compliance.",
            },
        )
        self.assertEqual(dec.status_code, 200)

        # 3. Requester calls GET /approval-queue/{doc_id} -> 200 OK, sees their revision instructions
        self._set_current_user(uploader_user)
        req_view = self.client.get(f"/organizations/{self.organization.id}/approval-queue/{doc_id}")
        self.assertEqual(req_view.status_code, 200)
        self.assertEqual(
            req_view.json()["currentReview"]["decisionComment"],
            "CONFIDENTIAL_INSTRUCTION: Please rewrite Section 3 for compliance.",
        )

        # 4. Reviewer calls GET /approval-queue/{doc_id} -> 200 OK, sees comments
        self._set_current_user(reviewer_user)
        rev_view = self.client.get(f"/organizations/{self.organization.id}/approval-queue/{doc_id}")
        self.assertEqual(rev_view.status_code, 200)
        self.assertEqual(
            rev_view.json()["currentReview"]["decisionComment"],
            "CONFIDENTIAL_INSTRUCTION: Please rewrite Section 3 for compliance.",
        )

        # 5. Unrelated member (viewer: only documents.view) calls GET /approval-queue/{doc_id} -> 403 Forbidden!
        self._set_current_user(self.viewer_user)
        unrelated_view = self.client.get(f"/organizations/{self.organization.id}/approval-queue/{doc_id}")
        self.assertEqual(unrelated_view.status_code, 403)
        self.assertIn("Only the document requester or an authorized reviewer may access review details", unrelated_view.json()["detail"])

        # 6. Unrelated member can view document metadata with shared governance status, but no comment text leaks
        doc_view = self.client.get(f"/organizations/{self.organization.id}/documents/{doc_id}")
        self.assertEqual(doc_view.status_code, 200)
        self.assertEqual(doc_view.json()["approval_status"], "revision_requested")
        self.assertNotIn("CONFIDENTIAL_INSTRUCTION", str(doc_view.json()))

    def test_reviewer_can_download_exact_submitted_version(self) -> None:
        """Verify reviewer can download the exact submitted version binary from the version endpoint."""
        role_uploader = self._create_custom_role(
            self.organization,
            name="Dl Uploader Role",
            permission_names=["organization.view", "documents.view", "documents.upload"],
        )
        uploader_user = self._create_user("dl_uploader@example.com")
        self.db.add(OrganizationMembership(
            user_id=uploader_user.id,
            organization_id=self.organization.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=role_uploader.id,
        ))

        role_reviewer = self._create_custom_role(
            self.organization,
            name="Dl Reviewer Role",
            permission_names=["organization.view", "documents.view", "documents.review", "documents.approve"],
        )
        reviewer_user = self._create_user("dl_reviewer@example.com")
        self.db.add(OrganizationMembership(
            user_id=reviewer_user.id,
            organization_id=self.organization.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=role_reviewer.id,
        ))
        self.db.commit()

        self._set_current_user(uploader_user)
        up = self._upload_document(name="Downloadable Review Doc", user=uploader_user)
        self.assertEqual(up.status_code, 201)
        doc_id = up.json()["document"]["id"]
        v1_id = up.json()["document"]["current_version_id"]

        # Submit
        self.client.post(
            f"/organizations/{self.organization.id}/documents/{doc_id}/submit",
            json={"comment": "Please inspect content"},
        )

        # 1. Reviewer without documents.download can preview inline (200 OK)
        self._set_current_user(reviewer_user)
        preview_res = self.client.get(
            f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_id}/content"
        )
        self.assertEqual(preview_res.status_code, 200)
        self.assertEqual(preview_res.content, VALID_PDF_BYTES)
        self.assertIn("inline", preview_res.headers.get("Content-Disposition", ""))

        # 2. Reviewer without documents.download CANNOT download binary (403 Forbidden)
        dl_denied = self.client.get(
            f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_id}/content?download=true"
        )
        self.assertEqual(dl_denied.status_code, 403)
        self.assertIn("permission to download", dl_denied.json()["detail"].lower())

        # 3. Once granted documents.download, reviewer can download submitted version binary
        perm_dl = self.db.scalar(select(Permission).where(Permission.name == "documents.download"))
        self.db.add(RolePermission(role_id=role_reviewer.id, permission_id=perm_dl.id))
        self.db.commit()

        content_res = self.client.get(
            f"/organizations/{self.organization.id}/documents/{doc_id}/versions/{v1_id}/content?download=true"
        )
        self.assertEqual(content_res.status_code, 200)
        self.assertEqual(content_res.content, VALID_PDF_BYTES)
        self.assertIn("attachment", content_res.headers.get("Content-Disposition", ""))


