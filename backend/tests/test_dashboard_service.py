"""Tests for Dashboard Service, Permission Scoping, and Branding (Phase 2).

Verifies:
1. Unit tests for empty jobs and varied processing job formatting.
2. API-level integration tests against the isolated test database covering:
   - Owner, Admin, Member, Viewer, and Custom Roles
   - Permission gating on all 6 metrics and 3 operational collections
   - Strict data-scope enforcement for Members (visible colleagues, accessible collections),
     Documents (published + accessible collections only), and AI Conversations (owner-only)
   - Branding `logo_url` returned in GET /organizations for all active members
   - Cross-tenant protection
"""

from datetime import datetime, timezone
import unittest
from unittest.mock import MagicMock, patch
import uuid

from app.models.audit_log import AuditLog
from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.conversation import Conversation
from app.models.department import Department, DepartmentMembership, DepartmentStatus
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.document_review import DocumentReview, ReviewStatus
from app.models.organization import Organization
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.processing_job import ProcessingJob, ProcessingJobStatus, ProcessingStage
from app.models.user import User
from app.services.dashboard_service import get_dashboard_overview
from tests.members_test_support import OrganizationApiTestCase


class DashboardServiceUnitTests(unittest.TestCase):
    """Unit tests with mocked database session."""

    def setUp(self):
        self.org_id = uuid.uuid4()
        self.user_id = uuid.uuid4()
        self.membership_id = uuid.uuid4()

        self.mock_membership = MagicMock(spec=OrganizationMembership)
        self.mock_membership.id = self.membership_id
        self.mock_membership.organization_id = self.org_id
        self.mock_membership.user_id = self.user_id

        self.mock_org = MagicMock(spec=Organization)
        self.mock_org.id = self.org_id
        self.mock_org.name = "Acme Corp"

        self.mock_user = MagicMock(spec=User)
        self.mock_user.id = self.user_id
        self.mock_user.first_name = "Jane"

    @patch("app.services.dashboard_service.members_service.is_organization_admin_or_owner", return_value=True)
    @patch("app.services.dashboard_service.check_user_permission", return_value=True)
    def test_dashboard_empty_jobs_and_reviews(self, _mock_perm, _mock_admin):
        """Dashboard overview succeeds when there are no jobs or pending reviews."""
        mock_db = MagicMock()
        mock_db.get.side_effect = lambda model, id_: self.mock_org if model is Organization else self.mock_user

        mock_db.scalar.return_value = 0
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = []
        mock_db.scalars.return_value = mock_scalars

        overview = get_dashboard_overview(
            mock_db,
            organization_id=self.org_id,
            membership=self.mock_membership,
        )

        self.assertEqual(overview.greetingName, "Jane")
        self.assertEqual(overview.organizationName, "Acme Corp")
        self.assertEqual(overview.pendingApprovals, [])
        self.assertEqual(overview.processingSummary, [])
        self.assertEqual(len(overview.metrics), 6)

    @patch("app.services.dashboard_service.members_service.is_organization_admin_or_owner", return_value=True)
    @patch("app.services.dashboard_service.check_user_permission", return_value=True)
    def test_dashboard_with_various_processing_jobs(self, _mock_perm, _mock_admin):
        """Dashboard handles populated jobs, None stages, None timestamps, and varied statuses."""
        mock_db = MagicMock()
        mock_db.get.side_effect = lambda model, id_: self.mock_org if model is Organization else self.mock_user
        mock_db.scalar.return_value = 1

        now = datetime.now(timezone.utc)

        j1 = MagicMock(spec=ProcessingJob)
        j1.id = uuid.uuid4()
        j1.status = ProcessingJobStatus.COMPLETED.value
        j1.current_stage = ProcessingStage.INDEX.value
        j1.created_at = now
        j1.updated_at = now

        j2 = MagicMock(spec=ProcessingJob)
        j2.id = uuid.uuid4()
        j2.status = ProcessingJobStatus.PENDING.value
        j2.current_stage = None
        j2.created_at = now
        j2.updated_at = None

        j3 = MagicMock(spec=ProcessingJob)
        j3.id = uuid.uuid4()
        j3.status = ProcessingJobStatus.CHUNKING.value
        j3.current_stage = "chunking"
        j3.created_at = None
        j3.updated_at = None

        j4 = MagicMock(spec=ProcessingJob)
        j4.id = uuid.uuid4()
        j4.status = "failed"
        j4.current_stage = ""
        j4.created_at = now
        j4.updated_at = now

        def mock_scalars_call(query):
            res = MagicMock()
            query_str = str(query)
            if "processing_jobs" in query_str:
                res.all.return_value = [j1, j2, j3, j4]
            else:
                res.all.return_value = []
            return res

        mock_db.scalars.side_effect = mock_scalars_call

        overview = get_dashboard_overview(
            mock_db,
            organization_id=self.org_id,
            membership=self.mock_membership,
        )

        self.assertEqual(len(overview.processingSummary), 4)
        self.assertEqual(overview.processingSummary[0].title, "Index Job")
        self.assertEqual(overview.processingSummary[0].status, "approved")
        self.assertTrue(overview.processingSummary[0].metadata.startswith("Updated "))

        self.assertEqual(overview.processingSummary[1].title, "Processing Job")
        self.assertEqual(overview.processingSummary[1].status, "processing")
        self.assertTrue(overview.processingSummary[1].metadata.startswith("Updated "))

        self.assertEqual(overview.processingSummary[2].title, "Chunking Job")
        self.assertEqual(overview.processingSummary[2].status, "processing")
        self.assertEqual(overview.processingSummary[2].metadata, "Processing")

        self.assertEqual(overview.processingSummary[3].title, "Processing Job")
        self.assertEqual(overview.processingSummary[3].status, "failed")


class DashboardApiIntegrationTests(OrganizationApiTestCase):
    """API-level integration tests for GET /organizations/{id}/dashboard and branding."""

    def _seed_workspace_fixture(self):
        org = self._create_organization("Dashboard Corp")
        org.logo_url = "https://cdn.example.com/dashboard-corp.png"
        self.db.flush()

        owner, owner_mem = self._create_owner(org, "owner@dashboard.test")

        admin_user = self._create_user("admin@dashboard.test")
        admin_mem = self._create_membership(
            admin_user,
            org,
            role_name="admin",
            legacy_role=OrganizationMembershipRole.ADMIN,
        )

        member_user = self._create_user("member@dashboard.test")
        member_mem = self._create_membership(
            member_user,
            org,
            role_name="member",
            legacy_role=OrganizationMembershipRole.MEMBER,
        )

        viewer_user = self._create_user("viewer@dashboard.test")
        viewer_mem = self._create_membership(
            viewer_user,
            org,
            role_name="viewer",
            legacy_role=OrganizationMembershipRole.VIEWER,
        )

        outside_colleague = self._create_user("other_dept_member@dashboard.test")
        outside_mem = self._create_membership(
            outside_colleague,
            org,
            role_name="member",
            legacy_role=OrganizationMembershipRole.MEMBER,
        )

        # Departments: Member is only in Eng; outside_colleague is only in HR.
        dept_eng = Department(
            organization_id=org.id,
            name="Engineering",
            status=DepartmentStatus.ACTIVE,
        )
        dept_hr = Department(
            organization_id=org.id,
            name="HR",
            status=DepartmentStatus.ACTIVE,
        )
        self.db.add_all([dept_eng, dept_hr])
        self.db.flush()

        self.db.add_all(
            [
                DepartmentMembership(
                    department_id=dept_eng.id,
                    organization_membership_id=member_mem.id,
                    is_primary=True,
                ),
                DepartmentMembership(
                    department_id=dept_hr.id,
                    organization_membership_id=outside_mem.id,
                    is_primary=True,
                ),
            ]
        )

        # Collections:
        # 1. Org-wide collection (accessible to all)
        # 2. Engineering collection (accessible to Member)
        # 3. HR collection (NOT accessible to Member or Viewer)
        col_org = Collection(
            organization_id=org.id,
            name="Company Handbook",
            owner_id=owner.id,
            department_id=None,
            status=CollectionStatus.ACTIVE,
            visibility=CollectionVisibility.INTERNAL,
        )
        col_eng = Collection(
            organization_id=org.id,
            name="Engineering Docs",
            owner_id=owner.id,
            department_id=dept_eng.id,
            status=CollectionStatus.ACTIVE,
            visibility=CollectionVisibility.INTERNAL,
        )
        col_hr = Collection(
            organization_id=org.id,
            name="HR Confidential",
            owner_id=owner.id,
            department_id=dept_hr.id,
            status=CollectionStatus.ACTIVE,
            visibility=CollectionVisibility.PRIVATE,
        )
        self.db.add_all([col_org, col_eng, col_hr])
        self.db.flush()

        def _make_doc(col: Collection, name: str, *, published: bool) -> Document:
            doc = Document(
                organization_id=org.id,
                collection_id=col.id,
                created_by_user_id=owner.id,
                name=name,
                file_type="pdf",
                status=DocumentStatus.ACTIVE,
                approval_status="published" if published else "submitted",
            )
            self.db.add(doc)
            self.db.flush()
            ver = DocumentVersion(
                document_id=doc.id,
                version_number=1,
                file_location=f"local/{doc.id}.pdf",
                file_name=f"{name}.pdf",
                file_size_bytes=1024,
                file_type="pdf",
                mime_type="application/pdf",
                checksum=uuid.uuid4().hex,
                uploaded_by=owner.id,
                approval_status="published" if published else "submitted",
            )
            self.db.add(ver)
            self.db.flush()
            doc.current_version_id = ver.id
            if published:
                doc.published_version_id = ver.id
                doc.active_knowledge_version_id = ver.id
            return doc

        # Published in Org-wide (visible to all)
        _make_doc(col_org, "Employee Guide", published=True)
        # Published in Eng (visible to Member, NOT Viewer since Viewer has no dept)
        _make_doc(col_eng, "Architecture RFC", published=True)
        # Draft/Submitted in Eng (NOT visible to Member/Viewer, visible to Owner/Admin)
        doc_pending = _make_doc(col_eng, "Pending Spec", published=False)
        # Published in HR (NOT visible to Member/Viewer, visible to Owner/Admin)
        _make_doc(col_hr, "Payroll Policy", published=True)

        # Pending review record for doc_pending
        review = DocumentReview(
            organization_id=org.id,
            document_id=doc_pending.id,
            version_id=doc_pending.current_version_id,
            requester_id=owner.id,
            status=ReviewStatus.SUBMITTED.value,
        )
        self.db.add(review)

        # Processing job
        job = ProcessingJob(
            organization_id=org.id,
            document_id=doc_pending.id,
            document_version_id=doc_pending.current_version_id,
            status=ProcessingJobStatus.PROCESSING.value,
            current_stage=ProcessingStage.EMBED.value,
        )
        self.db.add(job)

        # Audit log
        audit = AuditLog(
            organization_id=org.id,
            actor_user_id=owner.id,
            actor_name="Owner User",
            action="document.uploaded",
            resource_type="document",
            resource_id=str(doc_pending.id),
            resource_name="Pending Spec",
            details="Uploaded document 'Pending Spec'.",
        )
        self.db.add(audit)

        # Conversations: 1 for Owner, 2 for Member
        self.db.add_all(
            [
                Conversation(
                    organization_id=org.id,
                    user_id=owner.id,
                    title="Owner Private Chat",
                ),
                Conversation(
                    organization_id=org.id,
                    user_id=member_user.id,
                    title="Member Private Chat 1",
                ),
                Conversation(
                    organization_id=org.id,
                    user_id=member_user.id,
                    title="Member Private Chat 2",
                ),
            ]
        )
        self.db.commit()
        return {
            "org": org,
            "owner": owner,
            "admin": admin_user,
            "member": member_user,
            "viewer": viewer_user,
        }

    def test_dashboard_endpoint_owner_and_admin_full_access(self):
        """Owner and Admin receive authorized org-wide metrics and operational lists, plus own conversation count."""
        fx = self._seed_workspace_fixture()
        org = fx["org"]

        for role_key, expected_conv in (("owner", 1), ("admin", 0)):
            with self.subTest(role=role_key):
                self._authenticate(fx[role_key])
                response = self.client.get(f"/organizations/{org.id}/dashboard")
                self.assertEqual(response.status_code, 200)
                data = response.json()

                metrics_by_id = {m["id"]: m for m in data["metrics"]}
                self.assertEqual(set(metrics_by_id.keys()), {
                    "members",
                    "collections",
                    "documents",
                    "pending_approvals",
                    "processing_jobs",
                    "ai_conversations",
                })
                self.assertEqual(metrics_by_id["members"]["value"], 5)
                self.assertEqual(metrics_by_id["collections"]["value"], 3)
                self.assertEqual(metrics_by_id["documents"]["value"], 4)
                self.assertEqual(metrics_by_id["pending_approvals"]["value"], 1)
                self.assertEqual(metrics_by_id["processing_jobs"]["value"], 1)
                self.assertEqual(metrics_by_id["ai_conversations"]["value"], expected_conv)

                self.assertEqual(len(data["recentActivity"]), 1)
                self.assertEqual(len(data["pendingApprovals"]), 1)
                self.assertEqual(len(data["processingSummary"]), 1)

    def test_dashboard_endpoint_member_is_strictly_scoped(self):
        """Member never receives audit logs, approvals, processing jobs, or inaccessible collections/docs."""
        fx = self._seed_workspace_fixture()
        org = fx["org"]
        self._authenticate(fx["member"])

        response = self.client.get(f"/organizations/{org.id}/dashboard")
        self.assertEqual(response.status_code, 200)
        data = response.json()

        # Sensitive operational collections must be empty
        self.assertEqual(data["recentActivity"], [])
        self.assertEqual(data["pendingApprovals"], [])
        self.assertEqual(data["processingSummary"], [])

        metrics_by_id = {m["id"]: m for m in data["metrics"]}
        # Unauthorized metrics omitted
        self.assertNotIn("pending_approvals", metrics_by_id)
        self.assertNotIn("processing_jobs", metrics_by_id)

        # Visible colleagues: self + Owner + Admin = 3 (excludes outside_mem & viewer in other/no dept)
        self.assertEqual(metrics_by_id["members"]["value"], 3)
        self.assertEqual(metrics_by_id["members"]["label"], "Visible colleagues")

        # Accessible collections: org-wide (Company Handbook) + Eng (Engineering Docs) = 2 (excludes HR)
        self.assertEqual(metrics_by_id["collections"]["value"], 2)
        self.assertEqual(metrics_by_id["collections"]["label"], "Accessible collections")

        # Accessible documents: Employee Guide + Architecture RFC = 2 (excludes Pending Spec & HR Payroll Policy)
        self.assertEqual(metrics_by_id["documents"]["value"], 2)
        self.assertEqual(metrics_by_id["documents"]["label"], "Accessible documents")

        # Conversations: only Member's own 2 conversations
        self.assertEqual(metrics_by_id["ai_conversations"]["value"], 2)

    def test_dashboard_endpoint_viewer_is_strictly_scoped(self):
        """Viewer receives only org-wide published collections/docs and zero unauthorized operational data."""
        fx = self._seed_workspace_fixture()
        org = fx["org"]
        self._authenticate(fx["viewer"])

        response = self.client.get(f"/organizations/{org.id}/dashboard")
        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertEqual(data["recentActivity"], [])
        self.assertEqual(data["pendingApprovals"], [])
        self.assertEqual(data["processingSummary"], [])

        metrics_by_id = {m["id"]: m for m in data["metrics"]}
        self.assertNotIn("pending_approvals", metrics_by_id)
        self.assertNotIn("processing_jobs", metrics_by_id)

        # Viewer has no departments: sees only self + Owner + Admin = 3
        self.assertEqual(metrics_by_id["members"]["value"], 3)
        # Accessible collections: Company Handbook only = 1
        self.assertEqual(metrics_by_id["collections"]["value"], 1)
        # Accessible documents: Employee Guide only = 1
        self.assertEqual(metrics_by_id["documents"]["value"], 1)
        # Conversations: Viewer has 0 own conversations
        self.assertEqual(metrics_by_id["ai_conversations"]["value"], 0)

    def test_dashboard_endpoint_custom_roles_respect_effective_permissions_and_scope(self):
        """Custom roles are composed strictly by effective permissions and do not inherit admin scope."""
        fx = self._seed_workspace_fixture()
        org = fx["org"]

        # Case A: Reviewer-only custom role (documents.review + organization.view)
        reviewer_role = self._create_custom_role(
            org,
            "Governance Reviewer",
            ["organization.view", "documents.review"],
        )
        reviewer_user = self._create_user("reviewer@dashboard.test")
        self.db.add(
            OrganizationMembership(
                user_id=reviewer_user.id,
                organization_id=org.id,
                status=OrganizationMembershipStatus.ACTIVE,
                role=OrganizationMembershipRole.MEMBER,
                organization_role_id=reviewer_role.id,
            )
        )

        # Case B: Knowledge reader custom role (collections.view + documents.view ONLY)
        reader_role = self._create_custom_role(
            org,
            "Knowledge Reader",
            ["collections.view", "documents.view"],
        )
        reader_user = self._create_user("reader@dashboard.test")
        self.db.add(
            OrganizationMembership(
                user_id=reader_user.id,
                organization_id=org.id,
                status=OrganizationMembershipStatus.ACTIVE,
                role=OrganizationMembershipRole.MEMBER,
                organization_role_id=reader_role.id,
            )
        )
        self.db.commit()

        # Verify Case A
        self._authenticate(reviewer_user)
        resp_rev = self.client.get(f"/organizations/{org.id}/dashboard")
        self.assertEqual(resp_rev.status_code, 200)
        rev_data = resp_rev.json()
        self.assertEqual(len(rev_data["pendingApprovals"]), 1)
        self.assertEqual(rev_data["recentActivity"], [])
        self.assertEqual(rev_data["processingSummary"], [])
        rev_metrics = {m["id"]: m for m in rev_data["metrics"]}
        self.assertEqual(set(rev_metrics.keys()), {"pending_approvals"})

        # Verify Case B
        self._authenticate(reader_user)
        resp_read = self.client.get(f"/organizations/{org.id}/dashboard")
        self.assertEqual(resp_read.status_code, 200)
        read_data = resp_read.json()
        self.assertEqual(read_data["pendingApprovals"], [])
        self.assertEqual(read_data["recentActivity"], [])
        self.assertEqual(read_data["processingSummary"], [])
        read_metrics = {m["id"]: m for m in read_data["metrics"]}
        self.assertEqual(set(read_metrics.keys()), {"collections", "documents", "ai_conversations"})
        # Not treated as admin -> scoped to org-wide only (1 collection, 1 doc, 0 own chats)
        self.assertEqual(read_metrics["collections"]["value"], 1)
        self.assertEqual(read_metrics["documents"]["value"], 1)
        self.assertEqual(read_metrics["ai_conversations"]["value"], 0)

    def test_organization_discovery_returns_logo_url_for_all_roles(self):
        """GET /organizations returns logo_url for Owner, Admin, Member, Viewer, and Custom Roles without org.view."""
        fx = self._seed_workspace_fixture()
        org = fx["org"]

        minimal_role = self._create_custom_role(org, "Minimal Custom", ["collections.view"])
        minimal_user = self._create_user("minimal@dashboard.test")
        self.db.add(
            OrganizationMembership(
                user_id=minimal_user.id,
                organization_id=org.id,
                status=OrganizationMembershipStatus.ACTIVE,
                role=OrganizationMembershipRole.MEMBER,
                organization_role_id=minimal_role.id,
            )
        )
        self.db.commit()

        for label, user in (
            ("owner", fx["owner"]),
            ("admin", fx["admin"]),
            ("member", fx["member"]),
            ("viewer", fx["viewer"]),
            ("minimal_custom", minimal_user),
        ):
            with self.subTest(role=label):
                self._authenticate(user)
                resp = self.client.get("/organizations")
                self.assertEqual(resp.status_code, 200)
                orgs = resp.json()["organizations"]
                self.assertEqual(len(orgs), 1)
                self.assertEqual(orgs[0]["logo_url"], "https://cdn.example.com/dashboard-corp.png")

    def test_dashboard_endpoint_rejects_cross_tenant_access(self):
        """A member of Organization A cannot access Organization B's dashboard."""
        fx = self._seed_workspace_fixture()
        other_org = self._create_organization("Other Tenant")
        self.db.commit()

        self._authenticate(fx["owner"])
        resp = self.client.get(f"/organizations/{other_org.id}/dashboard")
        self.assertIn(resp.status_code, (403, 404))


if __name__ == "__main__":
    unittest.main()
