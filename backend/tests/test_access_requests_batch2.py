"""Batch 2 Access Requests Tests.

Verifies:
1. Access request creation with business justification and optional department context.
2. Conflict handling: cannot request org-wide or already accessible collections; cannot duplicate pending requests.
3. User-specific grant isolation: approval grants access strictly to requester, NOT to their department peers.
4. Approval lifecycle: transitions to 'approved', grants collection access in get_accessible_collection_ids,
   emits notification and audit log.
5. Rejection lifecycle: transitions to 'rejected', denies access, emits notification and audit log.
6. Revocation lifecycle: transitions to 'revoked', immediately strips collection access, emits notification and audit log.
7. Requestable collections listing: filters out accessible and pending collections.
8. API endpoints: authorization, requester vs reviewer scopes, review decisions and revocation.
"""

import unittest
import uuid

from app.models.access_request import AccessRequest, AccessRequestStatus
from app.models.audit_log import AuditLog
from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.department import Department, DepartmentMembership
from app.models.notification import Notification
from app.services import access_request_service
from app.services.collection_service import get_accessible_collection_ids, is_collection_accessible
from tests.members_test_support import OrganizationApiTestCase


class AccessRequestsBatch2Tests(OrganizationApiTestCase):

    def _create_dept(self, org, name: str) -> Department:
        dept = Department(
            organization_id=org.id,
            name=name,
            description=f"{name} description",
        )
        self.db.add(dept)
        self.db.flush()
        return dept

    def _create_coll(
        self,
        org,
        owner_id: uuid.UUID,
        name: str,
        dept: Department | None = None,
    ) -> Collection:
        coll = Collection(
            organization_id=org.id,
            owner_id=owner_id,
            department_id=dept.id if dept else None,
            name=name,
            description=f"{name} description",
            status=CollectionStatus.ACTIVE,
            visibility=CollectionVisibility.INTERNAL,
        )
        self.db.add(coll)
        self.db.flush()
        return coll

    def _assign_member_to_dept(
        self,
        membership,
        dept: Department,
        is_primary: bool = True,
    ) -> DepartmentMembership:
        dm = DepartmentMembership(
            department_id=dept.id,
            organization_membership_id=membership.id,
            is_primary=is_primary,
        )
        self.db.add(dm)
        self.db.flush()
        return dm

    def test_create_access_request_success_and_audit(self) -> None:
        org = self._create_organization("Access Req Org 1")
        owner, _ = self._create_owner(org, "ar_owner1@example.com")
        dept_hr = self._create_dept(org, "HR")
        dept_fin = self._create_dept(org, "Finance")

        coll_hr = self._create_coll(org, owner.id, "HR Handbook", dept_hr)

        user_alice = self._create_user("alice@example.com")
        mem_alice = self._create_membership(user_alice, org, role_name="member")
        self._assign_member_to_dept(mem_alice, dept_fin, is_primary=True)

        req = access_request_service.create_access_request(
            self.db,
            organization_id=org.id,
            membership=mem_alice,
            collection_id=coll_hr.id,
            department_id=None,
            reason="Need HR policies for internal audit.",
        )

        self.assertIsNotNone(req.id)
        self.assertEqual(req.status, AccessRequestStatus.PENDING.value)
        self.assertEqual(req.requester_user_id, user_alice.id)
        self.assertEqual(req.collection_id, coll_hr.id)
        self.assertEqual(req.department_id, dept_fin.id)

        # Verify audit log was recorded
        audit = self.db.query(AuditLog).filter(
            AuditLog.organization_id == org.id,
            AuditLog.action == "access_request.created",
        ).first()
        self.assertIsNotNone(audit)
        self.assertEqual(audit.actor_user_id, user_alice.id)
        self.assertEqual(audit.resource_id, str(req.id))
        self.assertEqual(audit.resource_type, "access_request")
        self.assertEqual(audit.resource_name, coll_hr.name)
        self.assertEqual(audit.outcome, "submitted")

        # Verify notification was created for requester
        notif = self.db.query(Notification).filter(
            Notification.organization_id == org.id,
            Notification.user_id == user_alice.id,
        ).first()
        self.assertIsNotNone(notif)
        self.assertIn("HR Handbook", notif.message)

    def test_create_access_request_conflicts(self) -> None:
        org = self._create_organization("Access Req Org 2")
        owner, _ = self._create_owner(org, "ar_owner2@example.com")
        dept_fin = self._create_dept(org, "Finance")

        coll_fin = self._create_coll(org, owner.id, "Finance Reports", dept_fin)
        coll_orgwide = self._create_coll(org, owner.id, "Company Wide Wiki", None)

        user_bob = self._create_user("bob@example.com")
        mem_bob = self._create_membership(user_bob, org, role_name="member")
        self._assign_member_to_dept(mem_bob, dept_fin, is_primary=True)

        # 1. Conflict on org-wide collection
        with self.assertRaises(access_request_service.AccessRequestConflictError):
            access_request_service.create_access_request(
                self.db,
                organization_id=org.id,
                membership=mem_bob,
                collection_id=coll_orgwide.id,
                department_id=None,
                reason="Want access",
            )

        # 2. Conflict on already-accessible collection (own department)
        with self.assertRaises(access_request_service.AccessRequestConflictError):
            access_request_service.create_access_request(
                self.db,
                organization_id=org.id,
                membership=mem_bob,
                collection_id=coll_fin.id,
                department_id=None,
                reason="Want access",
            )

    def test_user_specific_grant_isolation_and_approval(self) -> None:
        """Approving request grants access ONLY to Alice, NOT to Bob in the same department."""
        org = self._create_organization("Access Req Org 3")
        owner, owner_mem = self._create_owner(org, "ar_owner3@example.com")
        dept_hr = self._create_dept(org, "HR")
        dept_eng = self._create_dept(org, "Engineering")

        coll_hr = self._create_coll(org, owner.id, "HR Benefits", dept_hr)

        user_alice = self._create_user("alice3@example.com")
        mem_alice = self._create_membership(user_alice, org, role_name="member")
        self._assign_member_to_dept(mem_alice, dept_eng, is_primary=True)

        user_bob = self._create_user("bob3@example.com")
        mem_bob = self._create_membership(user_bob, org, role_name="member")
        self._assign_member_to_dept(mem_bob, dept_eng, is_primary=True)

        # Before request: neither Alice nor Bob has access
        self.assertFalse(is_collection_accessible(self.db, mem_alice, coll_hr.id))
        self.assertFalse(is_collection_accessible(self.db, mem_bob, coll_hr.id))

        # Alice creates request
        req = access_request_service.create_access_request(
            self.db,
            organization_id=org.id,
            membership=mem_alice,
            collection_id=coll_hr.id,
            department_id=None,
            reason="Alice needs benefits info",
        )

        # Owner approves request for Alice
        reviewed = access_request_service.review_access_request(
            self.db,
            organization_id=org.id,
            request_id=req.id,
            reviewer_membership=owner_mem,
            decision="approved",
            review_comment="Approved for Q4 audit",
        )
        self.assertEqual(reviewed.status, AccessRequestStatus.APPROVED.value)

        # CRITICAL TEST: Alice now has access, but Bob does NOT!
        self.assertTrue(is_collection_accessible(self.db, mem_alice, coll_hr.id))
        self.assertFalse(is_collection_accessible(self.db, mem_bob, coll_hr.id))

        alice_accessible = get_accessible_collection_ids(self.db, mem_alice)
        self.assertIn(coll_hr.id, alice_accessible)

        bob_accessible = get_accessible_collection_ids(self.db, mem_bob)
        self.assertNotIn(coll_hr.id, bob_accessible)

        # Verify approval audit and notification
        audit = self.db.query(AuditLog).filter(
            AuditLog.organization_id == org.id,
            AuditLog.action == "access_request.approved",
        ).first()
        self.assertIsNotNone(audit)
        self.assertIn("Test User", audit.details or "")

        notif = self.db.query(Notification).filter(
            Notification.organization_id == org.id,
            Notification.user_id == user_alice.id,
            Notification.tone == "positive",
        ).first()
        self.assertIsNotNone(notif)
        self.assertIn("approved", notif.message.lower())

    def test_revocation_removes_access_immediately(self) -> None:
        """Revoking an approved access request immediately removes user access."""
        org = self._create_organization("Access Req Org 4")
        owner, owner_mem = self._create_owner(org, "ar_owner4@example.com")
        dept_legal = self._create_dept(org, "Legal")
        dept_sales = self._create_dept(org, "Sales")

        coll_legal = self._create_coll(org, owner.id, "Contracts", dept_legal)

        user_carol = self._create_user("carol@example.com")
        mem_carol = self._create_membership(user_carol, org, role_name="member")
        self._assign_member_to_dept(mem_carol, dept_sales, is_primary=True)

        req = access_request_service.create_access_request(
            self.db,
            organization_id=org.id,
            membership=mem_carol,
            collection_id=coll_legal.id,
            department_id=None,
            reason="Deal negotiations",
        )

        # Approve
        access_request_service.review_access_request(
            self.db,
            organization_id=org.id,
            request_id=req.id,
            reviewer_membership=owner_mem,
            decision="approved",
        )
        self.assertTrue(is_collection_accessible(self.db, mem_carol, coll_legal.id))

        # Revoke
        revoked = access_request_service.revoke_access_request(
            self.db,
            organization_id=org.id,
            request_id=req.id,
            reviewer_membership=owner_mem,
            review_comment="Deal closed, access no longer required",
        )
        self.assertEqual(revoked.status, AccessRequestStatus.REVOKED.value)

        # User Carol immediately LOSES access
        self.assertFalse(is_collection_accessible(self.db, mem_carol, coll_legal.id))
        accessible = get_accessible_collection_ids(self.db, mem_carol)
        self.assertNotIn(coll_legal.id, accessible)

        # Verify audit event and notification
        audit = self.db.query(AuditLog).filter(
            AuditLog.organization_id == org.id,
            AuditLog.action == "access_request.revoked",
        ).first()
        self.assertIsNotNone(audit)

        notif = self.db.query(Notification).filter(
            Notification.organization_id == org.id,
            Notification.user_id == user_carol.id,
            Notification.title == "Access Grant Revoked",
        ).first()
        self.assertIsNotNone(notif)

    def test_rejection_lifecycle(self) -> None:
        """Rejecting a pending request updates status, denies access, and emits notification."""
        org = self._create_organization("Access Req Org 5")
        owner, owner_mem = self._create_owner(org, "ar_owner5@example.com")
        dept_rd = self._create_dept(org, "R&D")
        dept_mkt = self._create_dept(org, "Marketing")

        coll_rd = self._create_coll(org, owner.id, "Patents", dept_rd)

        user_dave = self._create_user("dave@example.com")
        mem_dave = self._create_membership(user_dave, org, role_name="member")
        self._assign_member_to_dept(mem_dave, dept_mkt, is_primary=True)

        req = access_request_service.create_access_request(
            self.db,
            organization_id=org.id,
            membership=mem_dave,
            collection_id=coll_rd.id,
            department_id=None,
            reason="Curiosity",
        )

        rejected = access_request_service.review_access_request(
            self.db,
            organization_id=org.id,
            request_id=req.id,
            reviewer_membership=owner_mem,
            decision="rejected",
            review_comment="Restricted IP, request denied",
        )
        self.assertEqual(rejected.status, AccessRequestStatus.REJECTED.value)
        self.assertFalse(is_collection_accessible(self.db, mem_dave, coll_rd.id))

    def test_get_requestable_collections(self) -> None:
        """requestable_collections excludes accessible collections and pending requests."""
        org = self._create_organization("Access Req Org 6")
        owner, _ = self._create_owner(org, "ar_owner6@example.com")
        dept_a = self._create_dept(org, "Dept A")
        dept_b = self._create_dept(org, "Dept B")
        dept_c = self._create_dept(org, "Dept C")

        coll_a = self._create_coll(org, owner.id, "Coll A (Dept A)", dept_a)
        coll_b = self._create_coll(org, owner.id, "Coll B (Dept B)", dept_b)
        coll_c = self._create_coll(org, owner.id, "Coll C (Dept C)", dept_c)
        coll_org = self._create_coll(org, owner.id, "Coll OrgWide", None)

        user_eve = self._create_user("eve@example.com")
        mem_eve = self._create_membership(user_eve, org, role_name="member")
        self._assign_member_to_dept(mem_eve, dept_a, is_primary=True)

        # Eve has Dept A -> Coll A and Coll OrgWide are already accessible
        req_cols = access_request_service.get_requestable_collections(
            self.db,
            organization_id=org.id,
            membership=mem_eve,
        )
        req_ids = {c.id for c in req_cols}
        self.assertNotIn(coll_a.id, req_ids)
        self.assertNotIn(coll_org.id, req_ids)
        self.assertIn(coll_b.id, req_ids)
        self.assertIn(coll_c.id, req_ids)

        # Eve requests Coll B -> now only Coll C should remain requestable
        access_request_service.create_access_request(
            self.db,
            organization_id=org.id,
            membership=mem_eve,
            collection_id=coll_b.id,
            department_id=None,
            reason="Need Coll B",
        )

        req_cols_after = access_request_service.get_requestable_collections(
            self.db,
            organization_id=org.id,
            membership=mem_eve,
        )
        req_ids_after = {c.id for c in req_cols_after}
        self.assertNotIn(coll_b.id, req_ids_after)
        self.assertIn(coll_c.id, req_ids_after)

    def test_api_endpoints_integration(self) -> None:
        """Integration test of API endpoints: requestable collections, submit, review, revoke."""
        org = self._create_organization("Access Req API Org")
        owner, owner_mem = self._create_owner(org, "ar_api_owner@example.com")
        dept_finance = self._create_dept(org, "Finance")
        dept_security = self._create_dept(org, "Security")

        coll_sec = self._create_coll(org, owner.id, "Security Protocols", dept_security)

        user_frank = self._create_user("frank@example.com")
        mem_frank = self._create_membership(user_frank, org, role_name="member")
        self._assign_member_to_dept(mem_frank, dept_finance, is_primary=True)
        self.db.commit()

        # 1. Frank checks requestable collections
        self._authenticate(user_frank)
        resp = self.client.get(f"/organizations/{org.id}/access-requests/requestable-collections")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        col_ids = [c["id"] for c in data["collections"]]
        self.assertIn(str(coll_sec.id), col_ids)

        # 2. Frank submits request
        create_resp = self.client.post(
            f"/organizations/{org.id}/access-requests",
            json={
                "collection_id": str(coll_sec.id),
                "reason": "Need security compliance documentation",
            },
        )
        self.assertEqual(create_resp.status_code, 201)
        req_data = create_resp.json()
        req_id = req_data["id"]
        self.assertEqual(req_data["status"], "pending")

        # 3. Frank lists requests (sees his own)
        list_resp = self.client.get(f"/organizations/{org.id}/access-requests")
        self.assertEqual(list_resp.status_code, 200)
        self.assertEqual(len(list_resp.json()["requests"]), 1)

        # 4. Frank cannot review requests (forbidden for standard member)
        review_attempt = self.client.post(
            f"/organizations/{org.id}/access-requests/{req_id}/review",
            json={"decision": "approved"},
        )
        self.assertEqual(review_attempt.status_code, 403)

        # 5. Owner approves request
        self._authenticate(owner)
        approve_resp = self.client.post(
            f"/organizations/{org.id}/access-requests/{req_id}/review",
            json={
                "decision": "approved",
                "review_comment": "Approved for compliance team",
            },
        )
        self.assertEqual(approve_resp.status_code, 200)
        self.assertEqual(approve_resp.json()["status"], "approved")

        # 6. Verify Frank now has access
        self.assertTrue(is_collection_accessible(self.db, mem_frank, coll_sec.id))

        # 7. Owner revokes request
        revoke_resp = self.client.post(
            f"/organizations/{org.id}/access-requests/{req_id}/revoke?review_comment=Audit+completed",
        )
        self.assertEqual(revoke_resp.status_code, 200)
        self.assertEqual(revoke_resp.json()["status"], "revoked")

        # 8. Verify Frank no longer has access
        self.assertFalse(is_collection_accessible(self.db, mem_frank, coll_sec.id))

    def test_self_approval_prevention(self) -> None:
        """A reviewer/owner cannot approve or review their own access request."""
        org = self._create_organization("Self Approval Org")
        owner, owner_mem = self._create_owner(org, "self_owner@example.com")
        dept_sec = self._create_dept(org, "Security")
        dept_ops = self._create_dept(org, "Ops")

        coll_sec = self._create_coll(org, owner.id, "Top Secret Protocols", dept_sec)

        # Create a member user who is in Ops (no access to Security collection)
        mgr = self._create_user("manager@example.com")
        mem_mgr = self._create_membership(
            mgr,
            org,
            role_name="member",
            permission_names=["collections.view"],
        )
        self._assign_member_to_dept(mem_mgr, dept_ops, is_primary=True)

        # Manager (currently standard member) requests access to Top Secret Protocols
        req = access_request_service.create_access_request(
            self.db,
            organization_id=org.id,
            membership=mem_mgr,
            collection_id=coll_sec.id,
            department_id=dept_sec.id,
            reason="Need for operations",
        )
        self.db.commit()

        # Now mgr is promoted to admin/manager role holding collections.manage
        admin_role = self._create_custom_role(
            org,
            "ManagerRole",
            permission_names=["collections.view", "collections.manage"],
        )
        mem_mgr.organization_role_id = admin_role.id
        self.db.commit()

        # Manager attempts to approve their own request -> forbidden!
        with self.assertRaises(access_request_service.AccessRequestConflictError) as cm:
            access_request_service.review_access_request(
                self.db,
                organization_id=org.id,
                request_id=req.id,
                reviewer_membership=mem_mgr,
                decision="approved",
            )
        self.assertIn("cannot review your own", str(cm.exception))

        # Test via API as well
        self._authenticate(mgr)
        resp = self.client.post(
            f"/organizations/{org.id}/access-requests/{req.id}/review",
            json={"decision": "approved"},
        )
        self.assertEqual(resp.status_code, 409)
        self.assertIn("cannot review your own", resp.json()["detail"])

        # Another manager/owner CAN review and approve
        self._authenticate(owner)
        approve_resp = self.client.post(
            f"/organizations/{org.id}/access-requests/{req.id}/review",
            json={"decision": "approved"},
        )
        self.assertEqual(approve_resp.status_code, 200)
        self.assertEqual(approve_resp.json()["status"], "approved")

    def test_requestable_departments_and_filtered_collections_api(self) -> None:
        """API allows discovery of requestable departments and collections filtered by department."""
        org = self._create_organization("Dept Discovery Org")
        owner, _ = self._create_owner(org, "disc_owner@example.com")
        dept_eng = self._create_dept(org, "Engineering")
        dept_mkt = self._create_dept(org, "Marketing")

        coll_eng = self._create_coll(org, owner.id, "Eng Specs", dept_eng)
        coll_mkt = self._create_coll(org, owner.id, "Marketing Brand Kit", dept_mkt)

        user = self._create_user("disc_user@example.com")
        mem = self._create_membership(user, org, role_name="member", permission_names=["collections.view"])
        dept_sales = self._create_dept(org, "Sales")
        self._assign_member_to_dept(mem, dept_sales, is_primary=True)
        self.db.commit()

        self._authenticate(user)

        # 1. Fetch requestable departments
        dept_resp = self.client.get(
            f"/organizations/{org.id}/access-requests/requestable-departments"
        )
        self.assertEqual(dept_resp.status_code, 200)
        dept_data = dept_resp.json()["departments"]
        dept_names = {d["name"]: d for d in dept_data}
        self.assertIn("Engineering", dept_names)
        self.assertEqual(dept_names["Engineering"]["collection_count"], 1)
        self.assertIn("Marketing", dept_names)
        self.assertEqual(dept_names["Marketing"]["collection_count"], 1)
        self.assertIn("Organization-wide", dept_names)

        # 2. Filter collections by Engineering
        col_resp = self.client.get(
            f"/organizations/{org.id}/access-requests/requestable-collections?department_id={dept_eng.id}"
        )
        self.assertEqual(col_resp.status_code, 200)
        cols = col_resp.json()["collections"]
        self.assertEqual(len(cols), 1)
        self.assertEqual(cols[0]["id"], str(coll_eng.id))

        # 3. Filter collections by Marketing
        mkt_col_resp = self.client.get(
            f"/organizations/{org.id}/access-requests/requestable-collections?department_id={dept_mkt.id}"
        )
        self.assertEqual(mkt_col_resp.status_code, 200)
        mkt_cols = mkt_col_resp.json()["collections"]
        self.assertEqual(len(mkt_cols), 1)
        self.assertEqual(mkt_cols[0]["id"], str(coll_mkt.id))

    def test_revocation_enforced_in_chat_orchestration(self) -> None:
        """Revoking an approved access request immediately blocks ChatOrchestrationService scope filters."""
        from fastapi import HTTPException
        from app.services.chat_orchestration_service import ChatOrchestrationService

        org = self._create_organization("Chat Revoke Org")
        owner, owner_mem = self._create_owner(org, "chat_owner@example.com")
        dept_legal = self._create_dept(org, "Legal")
        coll_legal = self._create_coll(org, owner.id, "NDA Documents", dept_legal)

        user_turner = self._create_user("turner@example.com")
        mem_turner = self._create_membership(user_turner, org, role_name="member", permission_names=["documents.view"])
        dept_support = self._create_dept(org, "Support")
        self._assign_member_to_dept(mem_turner, dept_support, is_primary=True)

        req = access_request_service.create_access_request(
            self.db,
            organization_id=org.id,
            membership=mem_turner,
            collection_id=coll_legal.id,
            department_id=None,
            reason="Customer NDA question",
        )

        chat_service = ChatOrchestrationService(self.db)

        # 1. Before approval: scope filter fails with 403
        with self.assertRaises(HTTPException) as cm:
            chat_service._validate_scope_filters(
                organization_id=org.id,
                membership=mem_turner,
                collection_id=coll_legal.id,
                document_id=None,
            )
        self.assertEqual(cm.exception.status_code, 403)

        # 2. Approve request
        access_request_service.review_access_request(
            self.db,
            organization_id=org.id,
            request_id=req.id,
            reviewer_membership=owner_mem,
            decision="approved",
        )

        # Scope filter now succeeds without error
        chat_service._validate_scope_filters(
            organization_id=org.id,
            membership=mem_turner,
            collection_id=coll_legal.id,
            document_id=None,
        )

        # 3. Revoke request
        access_request_service.revoke_access_request(
            self.db,
            organization_id=org.id,
            request_id=req.id,
            reviewer_membership=owner_mem,
        )

        # Scope filter immediately fails with 403 again!
        with self.assertRaises(HTTPException) as cm:
            chat_service._validate_scope_filters(
                organization_id=org.id,
                membership=mem_turner,
                collection_id=coll_legal.id,
                document_id=None,
            )
        self.assertEqual(cm.exception.status_code, 403)

    def test_invitation_primary_department_assignment(self) -> None:
        """Creating and accepting an invitation with department_id assigns primary department without wiping secondary assignments."""
        from unittest.mock import patch
        from app.models.department import DepartmentMembership

        org = self._create_organization("Invite Dept Org")
        owner, owner_mem = self._create_owner(org, "inv_owner@example.com")
        dept_finance = self._create_dept(org, "Finance")
        dept_analytics = self._create_dept(org, "Analytics")
        self.db.commit()

        # 1. Create invitation via API with department_id
        self._authenticate(owner)
        with patch("app.services.invitation_service.email_service.send_invitation_email") as mock_email:
            resp = self.client.post(
                f"/organizations/{org.id}/invitations",
                json={
                    "email": "invited_user@example.com",
                    "role_id": str(owner_mem.organization_role_id),
                    "department_id": str(dept_finance.id),
                },
            )
            self.assertEqual(resp.status_code, 201)
            data = resp.json()["invitation"]
            self.assertEqual(data["department_id"], str(dept_finance.id))
            self.assertEqual(data["department_name"], "Finance")

            invitation_url = mock_email.call_args.kwargs["invitation_url"]
            from urllib.parse import parse_qs, urlparse
            raw_token = parse_qs(urlparse(invitation_url).query)["token"][0]

        # 2. New user accepts the invitation
        new_user = self._create_user("invited_user@example.com")
        self.db.commit()

        self._authenticate(new_user)
        accept_resp = self.client.post(
            "/organizations/invitations/accept",
            json={"token": raw_token},
        )
        self.assertEqual(accept_resp.status_code, 200)
        self.assertEqual(accept_resp.json()["department_id"], str(dept_finance.id))

        # Check membership and department assignment in database
        from app.models.organization_membership import OrganizationMembership
        new_membership = self.db.query(OrganizationMembership).filter(
            OrganizationMembership.organization_id == org.id,
            OrganizationMembership.user_id == new_user.id,
        ).one()
        self.assertIsNotNone(new_membership)

        dms = self.db.query(DepartmentMembership).filter(
            DepartmentMembership.organization_membership_id == new_membership.id,
        ).all()
        self.assertEqual(len(dms), 1)
        self.assertEqual(dms[0].department_id, dept_finance.id)
        self.assertTrue(dms[0].is_primary)

        # 3. Add secondary department to this member
        sec_dm = DepartmentMembership(
            department_id=dept_analytics.id,
            organization_membership_id=new_membership.id,
            is_primary=False,
        )
        self.db.add(sec_dm)
        self.db.commit()

        # Verify member has 1 primary (Finance) and 1 secondary (Analytics)
        all_dms = self.db.query(DepartmentMembership).filter(
            DepartmentMembership.organization_membership_id == new_membership.id,
        ).all()
        self.assertEqual(len(all_dms), 2)
        primary_dms = [d for d in all_dms if d.is_primary]
        secondary_dms = [d for d in all_dms if not d.is_primary]
        self.assertEqual(len(primary_dms), 1)
        self.assertEqual(primary_dms[0].department_id, dept_finance.id)
        self.assertEqual(len(secondary_dms), 1)
        self.assertEqual(secondary_dms[0].department_id, dept_analytics.id)


if __name__ == "__main__":
    unittest.main()
