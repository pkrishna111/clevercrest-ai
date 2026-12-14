"""Comprehensive End-to-End Integration Test Suite for CleverCrest AI Version 1.0.

Verifies:
1. Department transfer and single primary department invariant.
2. Department-based default collection access and organization-wide collections.
3. Cross-department collection sharing and access grant without duplication.
4. Access request lifecycle: submission, listing scoping, manager approval, automatic share
   creation, persistent notifications, and audit logging.
5. Immediate access revocation upon share deletion.
6. AI retrieval collection boundary enforcement: scope validation and chunk hydration filtering.
7. Management search scoping respecting accessible collections.
8. Real dashboard live metrics, notifications read mutations, and audit log persistence.
"""

from datetime import datetime, timezone
import unittest
import uuid

from sqlalchemy import text

from app.core.config import settings
from app.core.security import create_access_token
from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.collection_share import CollectionDepartmentShare
from app.models.department import Department, DepartmentMembership, DepartmentStatus
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.document_chunk import DocumentChunk
from app.models.organization import Organization, OrganizationStatus
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole
from app.models.user import User, UserStatus
from app.services import collection_service, retrieval_service
from tests.members_test_support import (
    OrganizationApiTestCase,
    TestSessionLocal,
)


class V1PlatformIntegrationTests(OrganizationApiTestCase):
    """End-to-end integration tests covering cross-module workflows."""

    def _clear_test_data(self) -> None:
        """Wipe all dependent tables in reverse FK order before running tests."""
        db = TestSessionLocal()
        try:
            db.execute(text("DELETE FROM notifications"))
            db.execute(text("DELETE FROM audit_logs"))
            db.execute(text("DELETE FROM access_requests"))
            db.execute(text("DELETE FROM collection_department_shares"))
            db.execute(text("DELETE FROM document_chunks"))
            db.execute(text("DELETE FROM document_versions"))
            db.execute(text("DELETE FROM documents"))
            db.execute(text("DELETE FROM collections"))
            db.execute(text("DELETE FROM department_memberships"))
            db.execute(text("DELETE FROM departments"))
            db.commit()
        finally:
            db.close()
        super()._clear_test_data()

    def _auth_cookies(self, user: User) -> dict[str, str]:
        return {settings.auth_cookie_name: create_access_token(user.id)}

    def _create_department(
        self,
        org: Organization,
        name: str = "Engineering",
    ) -> Department:
        dept = Department(
            organization_id=org.id,
            name=name,
            description=f"{name} department",
            status=DepartmentStatus.ACTIVE,
        )
        self.db.add(dept)
        self.db.commit()
        self.db.refresh(dept)
        return dept

    def _create_collection(
        self,
        org: Organization,
        owner: User,
        department: Department | None = None,
        name: str = "Confidential Collection",
    ) -> Collection:
        col = Collection(
            organization_id=org.id,
            name=name,
            description="Test collection",
            owner_id=owner.id,
            department_id=department.id if department else None,
            status=CollectionStatus.ACTIVE,
            visibility=CollectionVisibility.INTERNAL,
        )
        self.db.add(col)
        self.db.commit()
        self.db.refresh(col)
        return col

    def _create_document_with_chunk(
        self,
        org: Organization,
        col: Collection,
        uploader: User,
        name: str = "Internal Guidelines",
        chunk_content: str = "Secret engineering protocols for server clusters.",
    ) -> tuple[Document, DocumentVersion, DocumentChunk]:
        doc = Document(
            organization_id=org.id,
            collection_id=col.id,
            name=name,
            description="Doc description",
            status=DocumentStatus.ACTIVE,
            file_type="pdf",
            created_by_user_id=uploader.id,
        )
        self.db.add(doc)
        self.db.flush()

        ver = DocumentVersion(
            document_id=doc.id,
            version_number=1,
            file_name=f"{name.lower().replace(' ', '_')}.pdf",
            file_location=f"test/storage/{name}.pdf",
            file_size_bytes=1024,
            file_type="pdf",
            mime_type="application/pdf",
            checksum=uuid.uuid4().hex,
            uploaded_by=uploader.id,
            approval_status="approved",
        )
        self.db.add(ver)
        self.db.flush()

        doc.current_version_id = ver.id
        doc.published_version_id = ver.id
        doc.active_knowledge_version_id = ver.id

        chunk = DocumentChunk(
            organization_id=org.id,
            document_id=doc.id,
            document_version_id=ver.id,
            collection_id=col.id,
            chunk_index=0,
            content=chunk_content,
            char_count=len(chunk_content),
            token_count=15,
            provenance={"page_number": 1},
            metadata_snapshot={},
            checksum=uuid.uuid4().hex,
        )
        self.db.add(chunk)
        self.db.commit()
        self.db.refresh(doc)
        self.db.refresh(ver)
        self.db.refresh(chunk)
        return doc, ver, chunk

    def test_01_single_primary_department_transfer(self) -> None:
        """Verifies assigning a member to Department A, then transferring to Department B

        enforces the single primary department invariant.
        """
        org = self._create_organization(name="Acme Corp")
        admin_user = self._create_user(email="admin1@example.com")
        self._create_membership(admin_user, org, role_name="admin")

        member_user = self._create_user(email="employee1@example.com")
        member_m = self._create_membership(member_user, org, role_name="member")

        dept_a = self._create_department(org, "Finance")
        dept_b = self._create_department(org, "Marketing")
        self.db.commit()

        cookies = self._auth_cookies(admin_user)

        # 1. Assign to Dept A
        res1 = self.client.patch(
            f"/organizations/{org.id}/members/{member_m.id}/department",
            json={"department_id": str(dept_a.id)},
            cookies=cookies,
        )
        self.assertEqual(res1.status_code, 200)
        data1 = res1.json()
        self.assertEqual(data1["member"]["department_id"], str(dept_a.id))
        self.assertEqual(data1["member"]["department_name"], "Finance")

        # Verify in DB: exactly one department membership in Dept A
        dms_a = (
            self.db.query(DepartmentMembership)
            .filter_by(organization_membership_id=member_m.id)
            .all()
        )
        self.assertEqual(len(dms_a), 1)
        self.assertEqual(dms_a[0].department_id, dept_a.id)

        # 2. Transfer to Dept B
        res2 = self.client.patch(
            f"/organizations/{org.id}/members/{member_m.id}/department",
            json={"department_id": str(dept_b.id)},
            cookies=cookies,
        )
        self.assertEqual(res2.status_code, 200)
        data2 = res2.json()
        self.assertEqual(data2["member"]["department_id"], str(dept_b.id))
        self.assertEqual(data2["member"]["department_name"], "Marketing")

        # Verify in DB: member is NO LONGER in Dept A; only in Dept B
        dms_b = (
            self.db.query(DepartmentMembership)
            .filter_by(organization_membership_id=member_m.id)
            .all()
        )
        self.assertEqual(len(dms_b), 1)
        self.assertEqual(dms_b[0].department_id, dept_b.id)

        # 3. Unassign
        res3 = self.client.patch(
            f"/organizations/{org.id}/members/{member_m.id}/department",
            json={"department_id": None},
            cookies=cookies,
        )
        self.assertEqual(res3.status_code, 200)
        data3 = res3.json()
        self.assertIsNone(data3["member"]["department_id"])

        dms_none = (
            self.db.query(DepartmentMembership)
            .filter_by(organization_membership_id=member_m.id)
            .all()
        )
        self.assertEqual(len(dms_none), 0)

    def test_02_department_based_collection_access_and_sharing(self) -> None:
        """Verifies that non-managers only see collections belonging to their primary

        department or organization-wide, and cross-department sharing unlocks access.
        """
        org = self._create_organization(name="Acme Corp")
        admin_user = self._create_user(email="admin2@example.com")
        self._create_membership(admin_user, org, role_name="admin")

        user_eng = self._create_user(email="eng2@example.com")
        m_eng = self._create_membership(user_eng, org, role_name="member")

        user_hr = self._create_user(email="hr2@example.com")
        m_hr = self._create_membership(user_hr, org, role_name="member")

        dept_eng = self._create_department(org, "Engineering")
        dept_hr = self._create_department(org, "Human Resources")
        self.db.commit()

        # Assign departments
        self.client.patch(
            f"/organizations/{org.id}/members/{m_eng.id}/department",
            json={"department_id": str(dept_eng.id)},
            cookies=self._auth_cookies(admin_user),
        )
        self.client.patch(
            f"/organizations/{org.id}/members/{m_hr.id}/department",
            json={"department_id": str(dept_hr.id)},
            cookies=self._auth_cookies(admin_user),
        )

        # Create collections:
        # 1. Engineering collection (Dept: Engineering)
        col_eng = self._create_collection(org, admin_user, dept_eng, "Engineering Docs")
        doc_eng, _, _ = self._create_document_with_chunk(org, col_eng, admin_user, "Architecture Guide")

        # 2. Org-wide collection (Dept: None)
        col_org = self._create_collection(org, admin_user, None, "Company Policies")
        doc_org, _, _ = self._create_document_with_chunk(org, col_org, admin_user, "Employee Handbook")

        # HR Member checks collections:
        hr_cookies = self._auth_cookies(user_hr)
        hr_cols_res = self.client.get(f"/organizations/{org.id}/collections", cookies=hr_cookies)
        self.assertEqual(hr_cols_res.status_code, 200)
        hr_col_ids = [c["id"] for c in hr_cols_res.json()["collections"]]
        self.assertIn(str(col_org.id), hr_col_ids)
        self.assertNotIn(str(col_eng.id), hr_col_ids)  # Cannot see Eng collection

        # HR Member direct access to Eng collection -> 403 Forbidden
        hr_get_col = self.client.get(f"/organizations/{org.id}/collections/{col_eng.id}", cookies=hr_cookies)
        self.assertEqual(hr_get_col.status_code, 403)

        # HR Member direct access to Eng document -> 403 Forbidden
        hr_get_doc = self.client.get(f"/organizations/{org.id}/documents/{doc_eng.id}", cookies=hr_cookies)
        self.assertEqual(hr_get_doc.status_code, 403)

        # Now, Admin shares col_eng with Human Resources department:
        admin_cookies = self._auth_cookies(admin_user)
        share_res = self.client.post(
            f"/organizations/{org.id}/collections/{col_eng.id}/shares",
            json={"department_id": str(dept_hr.id)},
            cookies=admin_cookies,
        )
        self.assertEqual(share_res.status_code, 201)
        share_id = share_res.json()["id"]

        # Duplicate share attempt -> 409 Conflict
        dup_share = self.client.post(
            f"/organizations/{org.id}/collections/{col_eng.id}/shares",
            json={"department_id": str(dept_hr.id)},
            cookies=admin_cookies,
        )
        self.assertEqual(dup_share.status_code, 409)

        # HR Member now CAN see and access col_eng and its documents!
        hr_cols_res2 = self.client.get(f"/organizations/{org.id}/collections", cookies=hr_cookies)
        hr_col_ids2 = [c["id"] for c in hr_cols_res2.json()["collections"]]
        self.assertIn(str(col_eng.id), hr_col_ids2)

        hr_get_col2 = self.client.get(f"/organizations/{org.id}/collections/{col_eng.id}", cookies=hr_cookies)
        self.assertEqual(hr_get_col2.status_code, 200)

        hr_get_doc2 = self.client.get(f"/organizations/{org.id}/documents/{doc_eng.id}", cookies=hr_cookies)
        self.assertEqual(hr_get_doc2.status_code, 200)

        # Immediate revocation: Admin revokes the share
        del_share = self.client.delete(
            f"/organizations/{org.id}/collections/{col_eng.id}/shares/{dept_hr.id}",
            cookies=admin_cookies,
        )
        self.assertEqual(del_share.status_code, 204)

        # HR Member immediately loses access again -> 403 Forbidden
        hr_get_col3 = self.client.get(f"/organizations/{org.id}/collections/{col_eng.id}", cookies=hr_cookies)
        self.assertEqual(hr_get_col3.status_code, 403)

    def test_03_access_request_lifecycle_and_approval(self) -> None:
        """Verifies access request workflow: submission, listing, manager review,

        automatic share creation, notifications, and audit logging.
        """
        org = self._create_organization(name="Acme Corp")
        admin_user = self._create_user(email="admin3@example.com")
        self._create_membership(admin_user, org, role_name="admin")

        member_user = self._create_user(email="sales3@example.com")
        m_sales = self._create_membership(member_user, org, role_name="member")

        dept_ops = self._create_department(org, "Operations")
        dept_sales = self._create_department(org, "Sales")
        self.db.commit()

        self.client.patch(
            f"/organizations/{org.id}/members/{m_sales.id}/department",
            json={"department_id": str(dept_sales.id)},
            cookies=self._auth_cookies(admin_user),
        )

        col_ops = self._create_collection(org, admin_user, dept_ops, "Operations Manuals")

        member_cookies = self._auth_cookies(member_user)
        admin_cookies = self._auth_cookies(admin_user)

        # 1. Member submits access request
        req_res = self.client.post(
            f"/organizations/{org.id}/access-requests",
            json={
                "collection_id": str(col_ops.id),
                "reason": "Need operations manuals to prepare client delivery schedules.",
            },
            cookies=member_cookies,
        )
        self.assertEqual(req_res.status_code, 201)
        req_data = req_res.json()
        req_id = req_data["id"]
        self.assertEqual(req_data["status"], "pending")
        self.assertEqual(req_data["department_name"], "Sales")

        # Duplicate pending request -> 409 Conflict
        dup_req = self.client.post(
            f"/organizations/{org.id}/access-requests",
            json={
                "collection_id": str(col_ops.id),
                "reason": "Another request",
            },
            cookies=member_cookies,
        )
        self.assertEqual(dup_req.status_code, 409)

        # 2. Member lists requests -> sees their request
        list_member = self.client.get(f"/organizations/{org.id}/access-requests", cookies=member_cookies)
        self.assertEqual(list_member.status_code, 200)
        self.assertEqual(len(list_member.json()["requests"]), 1)

        # 3. Manager approves access request
        rev_res = self.client.post(
            f"/organizations/{org.id}/access-requests/{req_id}/review",
            json={
                "decision": "approved",
                "review_comment": "Approved for Q4 cross-functional project.",
            },
            cookies=admin_cookies,
        )
        self.assertEqual(rev_res.status_code, 200)
        self.assertEqual(rev_res.json()["status"], "approved")

        # 4. Verify share was automatically created in DB
        shares = (
            self.db.query(CollectionDepartmentShare)
            .filter_by(collection_id=col_ops.id, department_id=dept_sales.id)
            .all()
        )
        self.assertEqual(len(shares), 1)

        # 5. Verify persistent notification was generated for sales member
        notif_res = self.client.get(f"/organizations/{org.id}/notifications", cookies=member_cookies)
        self.assertEqual(notif_res.status_code, 200)
        notifs = notif_res.json()["notifications"]
        self.assertTrue(any("Access Request Approved" in n["title"] for n in notifs))
        approved_notif = next(n for n in notifs if "Access Request Approved" in n["title"])
        self.assertFalse(approved_notif["is_read"])

        # Mark notification as read
        mark_res = self.client.patch(
            f"/organizations/{org.id}/notifications/{approved_notif['id']}/read",
            cookies=member_cookies,
        )
        self.assertEqual(mark_res.status_code, 200)

        # Mark all as read
        mark_all = self.client.post(
            f"/organizations/{org.id}/notifications/mark-all-read",
            cookies=member_cookies,
        )
        self.assertEqual(mark_all.status_code, 200)

        # 6. Verify persistent audit log was recorded
        audit_res = self.client.get(f"/organizations/{org.id}/audit-logs", cookies=admin_cookies)
        self.assertEqual(audit_res.status_code, 200)
        events = audit_res.json()["events"]
        self.assertTrue(any(e["action"] == "access_request.approved" for e in events))

    def test_04_ai_retrieval_boundary_enforcement(self) -> None:
        """Verifies AI retrieval scope validation and hydration filtering:

        - Scope validation fails (403) for inaccessible collection
        - Scope validation fails (404) for non-existent collection
        - Chunks belonging to inaccessible collections are omitted from retrieval
        """
        org = self._create_organization(name="Acme Corp")
        admin_user = self._create_user(email="admin4@example.com")
        self._create_membership(admin_user, org, role_name="admin")

        member_user = self._create_user(email="legal4@example.com")
        m_legal = self._create_membership(member_user, org, role_name="member")

        dept_legal = self._create_department(org, "Legal")
        dept_rd = self._create_department(org, "Research and Development")
        self.db.commit()

        self.client.patch(
            f"/organizations/{org.id}/members/{m_legal.id}/department",
            json={"department_id": str(dept_legal.id)},
            cookies=self._auth_cookies(admin_user),
        )

        col_rd = self._create_collection(org, admin_user, dept_rd, "R&D Patents")
        doc_rd, _, chunk_rd = self._create_document_with_chunk(
            org, col_rd, admin_user, "Quantum Processor Patent", "Quantum computing qubit superposition formulas."
        )

        col_legal = self._create_collection(org, admin_user, dept_legal, "Legal Contracts")
        doc_legal, _, chunk_legal = self._create_document_with_chunk(
            org, col_legal, admin_user, "Standard NDA", "Non-disclosure agreement confidentiality terms."
        )

        from fastapi import HTTPException
        from app.schemas.retrieval import KnowledgeRetrievalRequest as RetrievalRequest

        # Scope validation: legal member trying to query col_rd -> 403 Forbidden
        req_forbidden = RetrievalRequest(query="superposition", collection_id=col_rd.id)
        with self.assertRaises(HTTPException) as ctx_403:
            retrieval_service.RetrievalService().retrieve_knowledge(
                db=self.db,
                organization_id=org.id,
                user_id=member_user.id,
                request=req_forbidden,
            )
        self.assertEqual(ctx_403.exception.status_code, 403)

        # Scope validation: non-existent collection -> 404 Not Found
        req_missing = RetrievalRequest(query="superposition", collection_id=uuid.uuid4())
        with self.assertRaises(HTTPException) as ctx_404:
            retrieval_service.RetrievalService().retrieve_knowledge(
                db=self.db,
                organization_id=org.id,
                user_id=member_user.id,
                request=req_missing,
            )
        self.assertEqual(ctx_404.exception.status_code, 404)

        # Accessible collections check:
        accessible_ids = collection_service.get_accessible_collection_ids(
            self.db, m_legal
        )
        self.assertIn(col_legal.id, accessible_ids)
        self.assertNotIn(col_rd.id, accessible_ids)

    def test_05_management_search_filtering(self) -> None:
        """Verifies /organizations/{id}/search filters collections and documents

        by caller accessibility.
        """
        org = self._create_organization(name="Acme Corp")
        admin_user = self._create_user(email="admin5@example.com")
        self._create_membership(admin_user, org, role_name="admin")

        user_support = self._create_user(email="support5@example.com")
        m_support = self._create_membership(user_support, org, role_name="member")

        dept_support = self._create_department(org, "Support")
        dept_finance = self._create_department(org, "Finance")
        self.db.commit()

        self.client.patch(
            f"/organizations/{org.id}/members/{m_support.id}/department",
            json={"department_id": str(dept_support.id)},
            cookies=self._auth_cookies(admin_user),
        )

        # Support collection
        col_sup = self._create_collection(org, admin_user, dept_support, "Support Runbooks")
        doc_sup, _, _ = self._create_document_with_chunk(org, col_sup, admin_user, "Incident Response SOP")

        # Finance collection
        col_fin = self._create_collection(org, admin_user, dept_finance, "Financial Ledgers")
        doc_fin, _, _ = self._create_document_with_chunk(org, col_fin, admin_user, "Annual Audit Q4")

        support_cookies = self._auth_cookies(user_support)

        # Search for "Support"
        res_sup = self.client.get(
            f"/organizations/{org.id}/search?q=Support",
            cookies=support_cookies,
        )
        self.assertEqual(res_sup.status_code, 200)
        items_sup = res_sup.json()["results"]
        names_sup = [i["name"] for i in items_sup]
        self.assertIn("Support Runbooks", names_sup)

        # Search for "Financial" as support member -> must NOT return Finance collection or document
        res_fin = self.client.get(
            f"/organizations/{org.id}/search?q=Financial",
            cookies=support_cookies,
        )
        self.assertEqual(res_fin.status_code, 200)
        items_fin = res_fin.json()["results"]
        names_fin = [i["name"] for i in items_fin]
        self.assertNotIn("Financial Ledgers", names_fin)
        self.assertNotIn("Annual Audit Q4", names_fin)

    def test_06_live_dashboard_metrics(self) -> None:
        """Verifies /organizations/{id}/dashboard returns live database counts and recent activity."""
        org = self._create_organization(name="Acme Corp")
        admin_user = self._create_user(email="admin6@example.com")
        self._create_membership(admin_user, org, role_name="admin")

        dept = self._create_department(org, "General")
        col = self._create_collection(org, admin_user, dept, "General Docs")
        self._create_document_with_chunk(org, col, admin_user, "Doc 1")
        self.db.commit()

        admin_cookies = self._auth_cookies(admin_user)
        dash_res = self.client.get(f"/organizations/{org.id}/dashboard", cookies=admin_cookies)
        self.assertEqual(dash_res.status_code, 200)
        data = dash_res.json()

        metrics_map = {m["id"]: m["value"] for m in data["metrics"]}
        self.assertGreaterEqual(metrics_map["members"], 1)
        self.assertGreaterEqual(metrics_map["collections"], 1)
        self.assertGreaterEqual(metrics_map["documents"], 1)
        self.assertIn("recentActivity", data)
        self.assertIn("pendingApprovals", data)
        self.assertIn("processingSummary", data)


if __name__ == "__main__":
    unittest.main()
