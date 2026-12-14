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

from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import MagicMock, patch
import uuid

from app.api.dependencies import check_user_permission
from app.models.access_request import AccessRequest, AccessRequestStatus
from app.models.audit_log import AuditLog
from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.conversation import Conversation
from app.models.department import Department, DepartmentMembership, DepartmentStatus
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.document_review import DocumentReview, ReviewStatus
from app.models.organization import Organization, OrganizationStatus
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.processing_job import ProcessingJob, ProcessingJobStatus, ProcessingStage
from app.models.role_permission import RolePermission
from app.models.user import User, UserStatus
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
    @patch(
        "app.services.dashboard_service.get_membership_permission_names",
        return_value={
            "members.view",
            "collections.view",
            "collections.manage",
            "documents.view",
            "documents.manage",
            "documents.review",
            "documents.approve",
            "processing.view",
            "processing.manage",
            "audit_logs.view",
        },
    )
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
    @patch(
        "app.services.dashboard_service.get_membership_permission_names",
        return_value={
            "members.view",
            "collections.view",
            "collections.manage",
            "documents.view",
            "documents.manage",
            "documents.review",
            "documents.approve",
            "processing.view",
            "processing.manage",
            "audit_logs.view",
        },
    )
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
            "member_mem": member_mem,
            "viewer": viewer_user,
            "viewer_mem": viewer_mem,
            "dept_eng": dept_eng,
            "dept_hr": dept_hr,
            "col_eng": col_eng,
            "col_hr": col_hr,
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

    def test_custom_role_department_scope_and_assigned_only_endpoint(self):
        """Custom role department visibility distinguishes members.manage/organization.manage vs departments.manage."""
        fx = self._seed_workspace_fixture()
        org = fx["org"]
        dept_eng = fx["dept_eng"]

        # Inactive department must NOT inflate assigned active departments or member counts
        dept_old = Department(
            organization_id=org.id,
            name="Legacy Ops",
            status=DepartmentStatus.INACTIVE,
        )
        self.db.add(dept_old)
        self.db.flush()

        # 1. Custom role with members.manage + departments.view (org-wide department visibility per backend policy)
        hr_mgr_role = self._create_custom_role(org, "People Ops", ["members.manage", "departments.view"])
        hr_mgr = self._create_user("people_ops@dashboard.test")
        hr_mgr_mem = self._create_membership(
            hr_mgr,
            org,
            role_name="People Ops",
            legacy_role=OrganizationMembershipRole.MEMBER,
        )
        hr_mgr_mem.organization_role_id = hr_mgr_role.id

        # 2. Custom role with departments.manage + departments.view ONLY (assigned-department visibility only)
        dept_lead_role = self._create_custom_role(org, "Dept Lead", ["departments.manage", "departments.view"])
        dept_lead = self._create_user("dept_lead@dashboard.test")
        dept_lead_mem = self._create_membership(
            dept_lead,
            org,
            role_name="Dept Lead",
            legacy_role=OrganizationMembershipRole.MEMBER,
        )
        dept_lead_mem.organization_role_id = dept_lead_role.id

        # 3. Custom role with organization.manage + departments.view (org-wide visibility)
        org_ops_role = self._create_custom_role(org, "Org Ops", ["organization.manage", "departments.view"])
        org_ops = self._create_user("org_ops@dashboard.test")
        org_ops_mem = self._create_membership(
            org_ops,
            org,
            role_name="Org Ops",
            legacy_role=OrganizationMembershipRole.MEMBER,
        )
        org_ops_mem.organization_role_id = org_ops_role.id

        self.db.add_all(
            [
                DepartmentMembership(
                    department_id=dept_eng.id,
                    organization_membership_id=hr_mgr_mem.id,
                    is_primary=True,
                ),
                DepartmentMembership(
                    department_id=dept_eng.id,
                    organization_membership_id=dept_lead_mem.id,
                    is_primary=True,
                ),
                DepartmentMembership(
                    department_id=dept_old.id,
                    organization_membership_id=dept_lead_mem.id,
                    is_primary=False,
                ),
                DepartmentMembership(
                    department_id=dept_eng.id,
                    organization_membership_id=org_ops_mem.id,
                    is_primary=True,
                ),
            ]
        )
        self.db.commit()

        # Case 1: members.manage + departments.view gets all org departments unless assigned_only=true
        self._authenticate(hr_mgr)
        all_depts_resp = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(all_depts_resp.status_code, 200)
        all_dept_names = {d["name"] for d in all_depts_resp.json()["departments"]}
        self.assertEqual(all_dept_names, {"Engineering", "HR", "Legacy Ops"})

        assigned_resp = self.client.get(f"/organizations/{org.id}/departments?assigned_only=true")
        self.assertEqual(assigned_resp.status_code, 200)
        assigned_names = [d["name"] for d in assigned_resp.json()["departments"]]
        self.assertEqual(assigned_names, ["Engineering"])

        # Case 2: departments.manage + departments.view does NOT gain org-wide department list
        self._authenticate(dept_lead)
        lead_depts_resp = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(lead_depts_resp.status_code, 200)
        lead_dept_names = [d["name"] for d in lead_depts_resp.json()["departments"]]
        self.assertEqual(lead_dept_names, ["Engineering"])

        # Case 3: organization.manage + departments.view gets org-wide department list
        self._authenticate(org_ops)
        org_ops_resp = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(org_ops_resp.status_code, 200)
        org_ops_names = {d["name"] for d in org_ops_resp.json()["departments"]}
        self.assertEqual(org_ops_names, {"Engineering", "HR", "Legacy Ops"})

    def test_multi_department_colleague_deduplication_and_status_filtering(self):
        """Visible colleague counts deduplicate multi-department peers and exclude suspended/removed/inactive accounts."""
        fx = self._seed_workspace_fixture()
        org = fx["org"]
        dept_eng = fx["dept_eng"]
        dept_hr = fx["dept_hr"]
        member_mem = fx["member_mem"]

        # Assign member also to HR so member belongs to both Engineering and HR
        self.db.add(
            DepartmentMembership(
                department_id=dept_hr.id,
                organization_membership_id=member_mem.id,
                is_primary=False,
            )
        )

        # Peer shared across BOTH Engineering and HR -> must count ONCE
        shared_peer = self._create_user("shared_peer@dashboard.test")
        shared_peer_mem = self._create_membership(shared_peer, org, role_name="member")
        self.db.add_all(
            [
                DepartmentMembership(
                    department_id=dept_eng.id,
                    organization_membership_id=shared_peer_mem.id,
                    is_primary=True,
                ),
                DepartmentMembership(
                    department_id=dept_hr.id,
                    organization_membership_id=shared_peer_mem.id,
                    is_primary=False,
                ),
            ]
        )

        # Suspended membership in Engineering -> must NOT count
        susp_user = self._create_user("suspended_peer@dashboard.test")
        susp_mem = self._create_membership(
            susp_user,
            org,
            role_name="member",
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        self.db.add(
            DepartmentMembership(
                department_id=dept_eng.id,
                organization_membership_id=susp_mem.id,
                is_primary=True,
            )
        )

        # Removed membership in Engineering -> must NOT count
        rem_user = self._create_user("removed_peer@dashboard.test")
        rem_mem = self._create_membership(
            rem_user,
            org,
            role_name="member",
            membership_status=OrganizationMembershipStatus.REMOVED,
        )
        self.db.add(
            DepartmentMembership(
                department_id=dept_eng.id,
                organization_membership_id=rem_mem.id,
                is_primary=True,
            )
        )

        # Inactive user account in Engineering -> must NOT count
        inactive_user = self._create_user("inactive_peer@dashboard.test", user_status=UserStatus.INACTIVE)
        inactive_mem = self._create_membership(inactive_user, org, role_name="member")
        self.db.add(
            DepartmentMembership(
                department_id=dept_eng.id,
                organization_membership_id=inactive_mem.id,
                is_primary=True,
            )
        )
        self.db.commit()

        # Visible active colleagues for member: owner, admin, outside_colleague (HR), shared_peer (Eng+HR once), member (self excluded -> 4 visible peers, matching directory count? No, let's check /members count matches dashboard)
        self._authenticate(fx["member"])
        members_resp = self.client.get(f"/organizations/{org.id}/members")
        self.assertEqual(members_resp.status_code, 200)
        dash_resp = self.client.get(f"/organizations/{org.id}/dashboard")
        self.assertEqual(dash_resp.status_code, 200)
        metrics = {m["id"]: m for m in dash_resp.json()["metrics"]}
        # Expect exact parity with /members endpoint total (includes self + active admins/owners + active shared peers, deduplicated, no suspended/removed/inactive)
        self.assertEqual(metrics["members"]["value"], len(members_resp.json()["members"]))
        self.assertEqual(metrics["members"]["value"], 5)

        # Owner active count excludes suspended, removed, and inactive user account
        self._authenticate(fx["owner"])
        owner_dash = self.client.get(f"/organizations/{org.id}/dashboard").json()
        owner_metrics = {m["id"]: m for m in owner_dash["metrics"]}
        # Active users with active memberships: owner, admin, member, viewer, outside_colleague, shared_peer = 6
        self.assertEqual(owner_metrics["members"]["value"], 6)

    def test_documents_count_scoping_archived_collections_and_grants(self):
        """Documents list total respects collection grants and excludes archived/inaccessible docs; works without collections.view."""
        fx = self._seed_workspace_fixture()
        org = fx["org"]
        owner = fx["owner"]
        member = fx["member"]
        col_hr = fx["col_hr"]

        # Create an archived collection with an active published doc (must be excluded from member and active collection metrics)
        col_archived = Collection(
            organization_id=org.id,
            name="Archived Shelf",
            owner_id=owner.id,
            department_id=None,
            status=CollectionStatus.ARCHIVED,
            visibility=CollectionVisibility.INTERNAL,
        )
        self.db.add(col_archived)
        self.db.flush()
        arch_doc = Document(
            organization_id=org.id,
            collection_id=col_archived.id,
            created_by_user_id=owner.id,
            name="Archived Policy",
            file_type="pdf",
            status=DocumentStatus.ACTIVE,
            approval_status="published",
        )
        self.db.add(arch_doc)
        self.db.flush()
        arch_ver = DocumentVersion(
            document_id=arch_doc.id,
            version_number=1,
            file_location=f"local/{arch_doc.id}.pdf",
            file_name="Archived Policy.pdf",
            file_size_bytes=512,
            file_type="pdf",
            mime_type="application/pdf",
            checksum=uuid.uuid4().hex,
            uploaded_by=owner.id,
            approval_status="published",
        )
        self.db.add(arch_ver)
        self.db.flush()
        arch_doc.current_version_id = arch_ver.id
        arch_doc.published_version_id = arch_ver.id
        arch_doc.active_knowledge_version_id = arch_ver.id

        # Grant member approved individual access to HR collection
        grant = AccessRequest(
            organization_id=org.id,
            collection_id=col_hr.id,
            requester_user_id=member.id,
            reason="Audit review",
            status=AccessRequestStatus.APPROVED,
            reviewed_by_user_id=owner.id,
        )
        self.db.add(grant)

        # Custom role with ONLY documents.view (no collections.view) assigned to no dept
        docs_only_role = self._create_custom_role(org, "Docs Reader Only", ["documents.view"])
        docs_only_user = self._create_user("docsonly@dashboard.test")
        docs_only_mem = self._create_membership(
            docs_only_user,
            org,
            role_name="Docs Reader Only",
            legacy_role=OrganizationMembershipRole.MEMBER,
        )
        docs_only_mem.organization_role_id = docs_only_role.id
        self.db.commit()

        # Member now has org-wide (1 doc) + Eng (1 published doc) + HR via approved grant (1 doc) = 3 published docs
        self._authenticate(member)
        mem_docs = self.client.get(f"/organizations/{org.id}/documents?status=active&limit=1")
        self.assertEqual(mem_docs.status_code, 200)
        self.assertEqual(mem_docs.json()["total"], 3)

        # Docs Reader Only (without collections.view, no dept) sees only org-wide published doc = 1
        self._authenticate(docs_only_user)
        only_docs = self.client.get(f"/organizations/{org.id}/documents?status=active&limit=1")
        self.assertEqual(only_docs.status_code, 200)
        self.assertEqual(only_docs.json()["total"], 1)
        dash_only = self.client.get(f"/organizations/{org.id}/dashboard")
        self.assertEqual(dash_only.status_code, 200)
        dash_metrics = {m["id"]: m for m in dash_only.json()["metrics"]}
        self.assertIn("documents", dash_metrics)
        self.assertNotIn("collections", dash_metrics)
        self.assertEqual(dash_metrics["documents"]["value"], 1)

        only_active_cols_docs = self.client.get(
            f"/organizations/{org.id}/documents?status=active&active_collections_only=true&limit=1"
        )
        self.assertEqual(only_active_cols_docs.status_code, 200)
        self.assertEqual(only_active_cols_docs.json()["total"], 1)

        # Custom manager role with documents.manage + documents.view (no collections.view)
        doc_mgr_role = self._create_custom_role(
            org,
            "Doc Manager Only",
            ["documents.view", "documents.manage"],
        )
        doc_mgr_user = self._create_user("docmgr@dashboard.test")
        doc_mgr_mem = self._create_membership(
            doc_mgr_user,
            org,
            role_name="Doc Manager Only",
            legacy_role=OrganizationMembershipRole.MEMBER,
        )
        doc_mgr_mem.organization_role_id = doc_mgr_role.id
        self.db.commit()

        # General document-directory default preserves all 5 active docs (4 active-collection + 1 archived-collection)
        self._authenticate(doc_mgr_user)
        dir_default = self.client.get(f"/organizations/{org.id}/documents?status=active&limit=1")
        self.assertEqual(dir_default.status_code, 200)
        self.assertEqual(dir_default.json()["total"], 5)

        # Dashboard count (both fallback active_collections_only=true and /dashboard) excludes archived-collection doc -> 4
        dash_fallback = self.client.get(
            f"/organizations/{org.id}/documents?status=active&active_collections_only=true&limit=1"
        )
        self.assertEqual(dash_fallback.status_code, 200)
        self.assertEqual(dash_fallback.json()["total"], 4)

        mgr_dash = self.client.get(f"/organizations/{org.id}/dashboard")
        self.assertEqual(mgr_dash.status_code, 200)
        mgr_metrics = {m["id"]: m for m in mgr_dash.json()["metrics"]}
        self.assertEqual(mgr_metrics["documents"]["value"], 4)

        # Owner /dashboard also excludes archived-collection doc -> 4
        self._authenticate(owner)
        owner_dash = self.client.get(f"/organizations/{org.id}/dashboard")
        self.assertEqual(owner_dash.status_code, 200)
        owner_metrics = {m["id"]: m for m in owner_dash.json()["metrics"]}
        self.assertEqual(owner_metrics["documents"]["value"], 4)

    def test_check_user_permission_system_fallback_and_auth_boundaries(self):
        """check_user_permission honors system-role fallback when RolePermission rows are absent; suspended entities return 401/403."""
        fx = self._seed_workspace_fixture()
        org = fx["org"]
        viewer_mem = fx["viewer_mem"]

        # Remove persisted RolePermission rows for the system viewer role to test fallback parity
        self.db.query(RolePermission).filter(
            RolePermission.role_id == viewer_mem.organization_role_id
        ).delete()
        self.db.flush()

        self.assertTrue(check_user_permission(self.db, viewer_mem, "collections.view"))
        self.assertFalse(check_user_permission(self.db, viewer_mem, "collections.manage"))

        # Unauthenticated request returns 401
        self.client.cookies.clear()
        unauth_resp = self.client.get(f"/organizations/{org.id}/dashboard")
        self.assertEqual(unauth_resp.status_code, 401)

        # Suspended membership returns 403
        susp_user = self._create_user("susp_dash@dashboard.test")
        self._create_membership(
            susp_user,
            org,
            role_name="member",
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        self.db.commit()
        self._authenticate(susp_user)
        susp_resp = self.client.get(f"/organizations/{org.id}/dashboard")
        self.assertEqual(susp_resp.status_code, 403)

        # Suspended organization returns 403
        susp_org = self._create_organization(
            "Suspended Dash Corp",
            organization_status=OrganizationStatus.SUSPENDED,
        )
        susp_owner, _ = self._create_owner(susp_org, "susp_owner@dashboard.test")
        self.db.commit()
        self._authenticate(susp_owner)
        org_resp = self.client.get(f"/organizations/{susp_org.id}/dashboard")
        self.assertEqual(org_resp.status_code, 403)

    def test_access_requests_pagination_and_processing_sql_aggregation_and_approval_sort(self):
        """Access requests limit returns true DB total & pending_count; processing SQL metrics and approval sort match endpoints."""
        fx = self._seed_workspace_fixture()
        org = fx["org"]
        owner = fx["owner"]
        member = fx["member"]
        viewer = fx["viewer"]
        col_eng = fx["col_eng"]
        col_hr = fx["col_hr"]

        # Access requests: 2 pending (1 member, 1 viewer), 1 rejected (viewer)
        self.db.add_all(
            [
                AccessRequest(
                    organization_id=org.id,
                    collection_id=col_hr.id,
                    requester_user_id=member.id,
                    reason="Member HR pending",
                    status=AccessRequestStatus.PENDING,
                ),
                AccessRequest(
                    organization_id=org.id,
                    collection_id=col_hr.id,
                    requester_user_id=viewer.id,
                    reason="Viewer HR pending",
                    status=AccessRequestStatus.PENDING,
                ),
                AccessRequest(
                    organization_id=org.id,
                    collection_id=col_eng.id,
                    requester_user_id=viewer.id,
                    reason="Viewer Eng rejected",
                    status=AccessRequestStatus.REJECTED,
                    reviewed_by_user_id=owner.id,
                ),
            ]
        )

        # Processing jobs across all statuses (note fixture already has 1 PROCESSING job)
        doc_extra = Document(
            organization_id=org.id,
            collection_id=col_eng.id,
            created_by_user_id=owner.id,
            name="Extra Pipeline Doc",
            file_type="pdf",
            status=DocumentStatus.ACTIVE,
            approval_status="submitted",
        )
        self.db.add(doc_extra)
        self.db.flush()
        versions = []
        for idx in range(1, 6):
            ver = DocumentVersion(
                document_id=doc_extra.id,
                version_number=idx,
                file_location=f"local/{doc_extra.id}_v{idx}.pdf",
                file_name=f"Extra Pipeline Doc v{idx}.pdf",
                file_size_bytes=512,
                file_type="pdf",
                mime_type="application/pdf",
                checksum=uuid.uuid4().hex,
                uploaded_by=owner.id,
                approval_status="submitted",
            )
            self.db.add(ver)
            versions.append(ver)
        self.db.flush()
        ver_extra = versions[0]
        self.db.add_all(
            [
                ProcessingJob(
                    organization_id=org.id,
                    document_id=doc_extra.id,
                    document_version_id=versions[0].id,
                    status=ProcessingJobStatus.PENDING.value,
                    current_stage=ProcessingStage.EXTRACT.value,
                ),
                ProcessingJob(
                    organization_id=org.id,
                    document_id=doc_extra.id,
                    document_version_id=versions[1].id,
                    status=ProcessingJobStatus.RETRY.value,
                    current_stage=ProcessingStage.EXTRACT.value,
                ),
                ProcessingJob(
                    organization_id=org.id,
                    document_id=doc_extra.id,
                    document_version_id=versions[2].id,
                    status=ProcessingJobStatus.CHUNKING.value,
                    current_stage=ProcessingStage.CHUNK.value,
                ),
                ProcessingJob(
                    organization_id=org.id,
                    document_id=doc_extra.id,
                    document_version_id=versions[3].id,
                    status=ProcessingJobStatus.COMPLETED.value,
                    current_stage=ProcessingStage.INDEX.value,
                ),
                ProcessingJob(
                    organization_id=org.id,
                    document_id=doc_extra.id,
                    document_version_id=versions[4].id,
                    status=ProcessingJobStatus.FAILED.value,
                    current_stage=ProcessingStage.EMBED.value,
                ),
            ]
        )

        # Second pending review with a newer submitted_at to verify approval sort order matches queue
        newer_review = DocumentReview(
            organization_id=org.id,
            document_id=doc_extra.id,
            version_id=ver_extra.id,
            requester_id=owner.id,
            status=ReviewStatus.SUBMITTED.value,
            submitted_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        self.db.add(newer_review)
        self.db.commit()

        # Owner checks paginated access requests
        self._authenticate(owner)
        ar_page = self.client.get(f"/organizations/{org.id}/access-requests?limit=1")
        self.assertEqual(ar_page.status_code, 200)
        ar_data = ar_page.json()
        self.assertEqual(len(ar_data["requests"]), 1)
        self.assertEqual(ar_data["total"], 3)
        self.assertEqual(ar_data["pending_count"], 2)

        ar_rej = self.client.get(f"/organizations/{org.id}/access-requests?status=rejected&limit=1")
        self.assertEqual(ar_rej.status_code, 200)
        self.assertEqual(ar_rej.json()["total"], 1)
        self.assertEqual(ar_rej.json()["pending_count"], 2)

        # Viewer only sees own access requests (1 pending, 1 rejected)
        self._authenticate(viewer)
        viewer_ar = self.client.get(f"/organizations/{org.id}/access-requests?limit=1")
        self.assertEqual(viewer_ar.status_code, 200)
        self.assertEqual(len(viewer_ar.json()["requests"]), 1)
        self.assertEqual(viewer_ar.json()["total"], 2)
        self.assertEqual(viewer_ar.json()["pending_count"], 1)

        # Owner checks processing SQL counts with limit=2
        self._authenticate(owner)
        jobs_resp = self.client.get(f"/organizations/{org.id}/processing-jobs?limit=2")
        self.assertEqual(jobs_resp.status_code, 200)
        jobs_data = jobs_resp.json()
        self.assertEqual(len(jobs_data["jobs"]), 2)
        self.assertEqual(jobs_data["total"], 6)
        self.assertEqual(jobs_data["queuedCount"], 2)     # pending + retry
        self.assertEqual(jobs_data["runningCount"], 2)    # fixture processing + chunking
        self.assertEqual(jobs_data["completedCount"], 1)
        self.assertEqual(jobs_data["failedCount"], 1)

        # Verify dashboard pendingApprovals puts newest submitted_at first
        dash_resp = self.client.get(f"/organizations/{org.id}/dashboard")
        self.assertEqual(dash_resp.status_code, 200)
        pending_approvals = dash_resp.json()["pendingApprovals"]
        self.assertEqual(len(pending_approvals), 2)
        self.assertEqual(pending_approvals[0]["title"], "Extra Pipeline Doc")


if __name__ == "__main__":
    unittest.main()
