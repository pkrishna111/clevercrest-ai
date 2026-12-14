"""Tests for Notifications API and access-request notification/audit lifecycle.

Verifies:
1. Retrieval of user notifications with 0 notifications (empty list, 200 OK).
2. Strict user notification privacy (User A cannot see User B's notifications).
3. Strict organization isolation (Org 1 notifications never leak into Org 2).
4. Support for all notification types (approval, access, department, processing, system)
   and tones (positive, negative, neutral) with nullable fields.
5. All 4 roles (Owner, Admin, Member, Viewer) can view their own notifications.
6. Mark single notification as read (PATCH .../read) with isolation guard.
7. Mark all notifications as read (POST .../mark-all-read).
8. Full access-request notification and audit log lifecycle:
   - Created: Notification ("Access Request Submitted") + Audit ("access_request.created")
   - Approved: Notification ("Access Request Approved") + Audit ("access_request.approved")
   - Rejected: Notification ("Access Request Rejected") + Audit ("access_request.rejected")
   - Revoked: Notification ("Access Grant Revoked") + Audit ("access_request.revoked")
"""

import unittest
import uuid
from sqlalchemy import select

from app.models.access_request import AccessRequest, AccessRequestStatus
from app.models.audit_log import AuditLog
from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.department import Department, DepartmentMembership
from app.models.notification import Notification, NotificationTone, NotificationType
from app.models.organization_membership import OrganizationMembershipRole
from app.services import access_request_service, notification_service
from tests.members_test_support import OrganizationApiTestCase


class NotificationsApiTests(OrganizationApiTestCase):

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

    def test_empty_notifications_returns_200_and_empty_list(self) -> None:
        """A user with 0 notifications receives 200 OK with empty array and 0 unread."""
        owner = self._create_user(email="owner_empty@example.com")
        org = self._create_organization(name="Empty Notifs Org")
        self._create_membership(user=owner, organization=org, role_name="owner")
        self.db.commit()

        self._authenticate(owner)
        res = self.client.get(f"/organizations/{org.id}/notifications?limit=50")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["notifications"], [])
        self.assertEqual(data["unread_count"], 0)

    def test_user_notification_privacy(self) -> None:
        """User A and User B in the same organization cannot see each other's notifications."""
        owner = self._create_user(email="owner_priv@example.com")
        user_a = self._create_user(email="aarav_priv@example.com")
        user_b = self._create_user(email="meera_priv@example.com")

        org = self._create_organization(name="Privacy Org")
        self._create_membership(user=owner, organization=org, role_name="owner")
        self._create_membership(user=user_a, organization=org, role_name="member")
        self._create_membership(user=user_b, organization=org, role_name="member")

        # Notification for User A
        notification_service.create_notification(
            db=self.db,
            organization_id=org.id,
            user_id=user_a.id,
            type="department",
            tone="neutral",
            title="Aarav Notif",
            message="Message for Aarav",
        )
        # Notification for User B
        notification_service.create_notification(
            db=self.db,
            organization_id=org.id,
            user_id=user_b.id,
            type="access",
            tone="positive",
            title="Meera Notif",
            message="Message for Meera",
        )
        self.db.commit()

        # Check as User A
        self._authenticate(user_a)
        res_a = self.client.get(f"/organizations/{org.id}/notifications?limit=50")
        self.assertEqual(res_a.status_code, 200)
        data_a = res_a.json()
        self.assertEqual(len(data_a["notifications"]), 1)
        self.assertEqual(data_a["notifications"][0]["title"], "Aarav Notif")

        # Check as User B
        self._authenticate(user_b)
        res_b = self.client.get(f"/organizations/{org.id}/notifications?limit=50")
        self.assertEqual(res_b.status_code, 200)
        data_b = res_b.json()
        self.assertEqual(len(data_b["notifications"]), 1)
        self.assertEqual(data_b["notifications"][0]["title"], "Meera Notif")

    def test_organization_isolation(self) -> None:
        """Notifications in Org 1 do not appear when querying Org 2 for the same user."""
        user = self._create_user(email="cross_org_user@example.com")
        org1 = self._create_organization(name="Notif Org 1")
        org2 = self._create_organization(name="Notif Org 2")

        self._create_membership(user=user, organization=org1, role_name="member")
        self._create_membership(user=user, organization=org2, role_name="member")

        notification_service.create_notification(
            db=self.db,
            organization_id=org1.id,
            user_id=user.id,
            type="system",
            title="Org 1 Alert",
            message="Welcome to Org 1",
        )
        self.db.commit()

        self._authenticate(user)
        # Org 1 has 1 notification
        res1 = self.client.get(f"/organizations/{org1.id}/notifications")
        self.assertEqual(res1.status_code, 200)
        self.assertEqual(len(res1.json()["notifications"]), 1)

        # Org 2 has 0 notifications
        res2 = self.client.get(f"/organizations/{org2.id}/notifications")
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(len(res2.json()["notifications"]), 0)

    def test_all_notification_types_and_tones_and_nullable_link(self) -> None:
        """Verifies approval, access, department, processing, system types with various tones and link=None."""
        user = self._create_user(email="all_types@example.com")
        org = self._create_organization(name="Types Org")
        self._create_membership(user=user, organization=org, role_name="member")

        types_tones = [
            ("approval", "positive", "Doc Approved", None),
            ("access", "negative", "Access Denied", "/access-requests"),
            ("department", "neutral", "Department Assignment", None),
            ("processing", "neutral", "Document Ingested", None),
            ("system", "positive", "System Maintenance Over", None),
        ]

        for ntype, ntone, title, link in types_tones:
            notification_service.create_notification(
                db=self.db,
                organization_id=org.id,
                user_id=user.id,
                type=ntype,
                tone=ntone,
                title=title,
                message=f"Details for {title}",
                link=link,
            )
        self.db.commit()

        self._authenticate(user)
        res = self.client.get(f"/organizations/{org.id}/notifications?limit=50")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(len(data["notifications"]), 5)
        self.assertEqual(data["unread_count"], 5)

        received_types = {n["type"] for n in data["notifications"]}
        self.assertEqual(received_types, {"approval", "access", "department", "processing", "system"})

        # Verify link serialization
        with_link = [n for n in data["notifications"] if n["link"] is not None]
        without_link = [n for n in data["notifications"] if n["link"] is None]
        self.assertEqual(len(with_link), 1)
        self.assertEqual(with_link[0]["link"], "/access-requests")
        self.assertEqual(len(without_link), 4)

    def test_all_four_system_roles_can_view_own_notifications(self) -> None:
        """Owner, Admin, Member, and Viewer can all access GET /organizations/{id}/notifications."""
        org = self._create_organization(name="Roles Org")
        roles = ["owner", "admin", "member", "viewer"]

        for role_name in roles:
            u = self._create_user(email=f"user_{role_name}@example.com")
            self._create_membership(user=u, organization=org, role_name=role_name)
            notification_service.create_notification(
                db=self.db,
                organization_id=org.id,
                user_id=u.id,
                type="system",
                title=f"Hello {role_name}",
                message=f"Notification for {role_name}",
            )
            self.db.commit()

            self._authenticate(u)
            res = self.client.get(f"/organizations/{org.id}/notifications")
            self.assertEqual(
                res.status_code,
                200,
                f"Role {role_name} failed to fetch notifications: {res.text}",
            )
            self.assertEqual(len(res.json()["notifications"]), 1)
            self.assertEqual(res.json()["notifications"][0]["title"], f"Hello {role_name}")

    def test_mark_single_notification_read_and_unauthorized_tampering(self) -> None:
        """PATCH /read marks notification as read; another user cannot mark it read."""
        user_a = self._create_user(email="user_mark_a@example.com")
        user_b = self._create_user(email="user_mark_b@example.com")
        org = self._create_organization(name="Read Org")
        self._create_membership(user=user_a, organization=org, role_name="member")
        self._create_membership(user=user_b, organization=org, role_name="member")

        notif_a = notification_service.create_notification(
            db=self.db,
            organization_id=org.id,
            user_id=user_a.id,
            type="department",
            title="Mark Me Read",
            message="Read me",
        )
        self.db.commit()

        # User B attempts to mark User A's notification read -> 404
        self._authenticate(user_b)
        res_tamper = self.client.patch(
            f"/organizations/{org.id}/notifications/{notif_a.id}/read"
        )
        self.assertEqual(res_tamper.status_code, 404)

        # User A marks their own notification read -> 200
        self._authenticate(user_a)
        res_read = self.client.patch(
            f"/organizations/{org.id}/notifications/{notif_a.id}/read"
        )
        self.assertEqual(res_read.status_code, 200)

        # Check that unread count is now 0 and is_read is True
        res_list = self.client.get(f"/organizations/{org.id}/notifications")
        self.assertEqual(res_list.json()["unread_count"], 0)
        self.assertTrue(res_list.json()["notifications"][0]["is_read"])

    def test_mark_all_notifications_read(self) -> None:
        """POST /mark-all-read marks all user notifications as read."""
        user = self._create_user(email="mark_all@example.com")
        org = self._create_organization(name="Mark All Org")
        self._create_membership(user=user, organization=org, role_name="member")

        for i in range(3):
            notification_service.create_notification(
                db=self.db,
                organization_id=org.id,
                user_id=user.id,
                type="access",
                title=f"Notif {i}",
                message=f"Msg {i}",
            )
        self.db.commit()

        self._authenticate(user)
        res_before = self.client.get(f"/organizations/{org.id}/notifications")
        self.assertEqual(res_before.json()["unread_count"], 3)

        res_mark = self.client.post(f"/organizations/{org.id}/notifications/mark-all-read")
        self.assertEqual(res_mark.status_code, 200)
        self.assertEqual(res_mark.json()["marked_count"], 3)

        res_after = self.client.get(f"/organizations/{org.id}/notifications")
        self.assertEqual(res_after.json()["unread_count"], 0)
        for n in res_after.json()["notifications"]:
            self.assertTrue(n["is_read"])

    def test_access_request_notification_and_audit_lifecycle(self) -> None:
        """Verifies created, approved, rejected, and revoked access-request events generate notifications and audit logs."""
        admin = self._create_user(email="admin_cycle@example.com")
        requester1 = self._create_user(email="req1_cycle@example.com")
        requester2 = self._create_user(email="req2_cycle@example.com")

        org = self._create_organization(name="Lifecycle Org")
        admin_mem = self._create_membership(user=admin, organization=org, role_name="admin")
        req1_mem = self._create_membership(user=requester1, organization=org, role_name="member")
        req2_mem = self._create_membership(user=requester2, organization=org, role_name="member")

        dept_ops = self._create_dept(org, "Operations")
        dept_eng = self._create_dept(org, "Engineering")

        dm1 = DepartmentMembership(
            department_id=dept_ops.id,
            organization_membership_id=req1_mem.id,
            is_primary=True,
        )
        dm2 = DepartmentMembership(
            department_id=dept_ops.id,
            organization_membership_id=req2_mem.id,
            is_primary=True,
        )
        self.db.add_all([dm1, dm2])
        self.db.commit()

        coll_eng1 = self._create_coll(org, admin.id, "Eng Secrets 1", dept=dept_eng)
        coll_eng2 = self._create_coll(org, admin.id, "Eng Secrets 2", dept=dept_eng)
        self.db.commit()

        # 1. Requester 1 creates access request
        self._authenticate(requester1)
        res_create = self.client.post(
            f"/organizations/{org.id}/access-requests",
            json={
                "collection_id": str(coll_eng1.id),
                "reason": "Need engineering docs for cross-functional review",
            },
        )
        self.assertEqual(res_create.status_code, 201)
        req1_id = uuid.UUID(res_create.json()["id"])

        # Verify Requester 1 got notification: "Access Request Submitted"
        res_notif1 = self.client.get(f"/organizations/{org.id}/notifications")
        self.assertEqual(res_notif1.status_code, 200)
        notifs1 = res_notif1.json()["notifications"]
        self.assertTrue(any(n["title"] == "Access Request Submitted" for n in notifs1))

        # Verify Audit Log: "access_request.created"
        self._authenticate(admin)
        res_audit = self.client.get(f"/organizations/{org.id}/audit-logs")
        self.assertEqual(res_audit.status_code, 200)
        actions = [log["action"] for log in res_audit.json()["events"]]
        self.assertIn("access_request.created", actions)

        # 2. Admin approves Requester 1 request
        res_approve = self.client.post(
            f"/organizations/{org.id}/access-requests/{req1_id}/review",
            json={"decision": "approved", "review_comment": "Approved for sprint"},
        )
        self.assertEqual(res_approve.status_code, 200)

        # Verify Requester 1 got notification: "Access Request Approved"
        self._authenticate(requester1)
        res_notif_app = self.client.get(f"/organizations/{org.id}/notifications")
        notifs_app = res_notif_app.json()["notifications"]
        self.assertTrue(any(n["title"] == "Access Request Approved" for n in notifs_app))

        # Verify Audit Log: "access_request.approved"
        self._authenticate(admin)
        res_audit2 = self.client.get(f"/organizations/{org.id}/audit-logs")
        actions2 = [log["action"] for log in res_audit2.json()["events"]]
        self.assertIn("access_request.approved", actions2)

        # 3. Requester 2 creates access request for collection 2, Admin rejects
        self._authenticate(requester2)
        res_create2 = self.client.post(
            f"/organizations/{org.id}/access-requests",
            json={
                "collection_id": str(coll_eng2.id),
                "reason": "Checking engineering docs",
            },
        )
        self.assertEqual(res_create2.status_code, 201)
        req2_id = uuid.UUID(res_create2.json()["id"])

        self._authenticate(admin)
        res_reject = self.client.post(
            f"/organizations/{org.id}/access-requests/{req2_id}/review",
            json={"decision": "rejected", "review_comment": "Not relevant to role"},
        )
        self.assertEqual(res_reject.status_code, 200)

        # Verify Requester 2 got notification: "Access Request Rejected"
        self._authenticate(requester2)
        res_notif_rej = self.client.get(f"/organizations/{org.id}/notifications")
        notifs_rej = res_notif_rej.json()["notifications"]
        self.assertTrue(any(n["title"] == "Access Request Rejected" for n in notifs_rej))

        # Verify Audit Log: "access_request.rejected"
        self._authenticate(admin)
        res_audit3 = self.client.get(f"/organizations/{org.id}/audit-logs")
        actions3 = [log["action"] for log in res_audit3.json()["events"]]
        self.assertIn("access_request.rejected", actions3)

        # 4. Admin revokes Requester 1 approval
        res_revoke = self.client.post(
            f"/organizations/{org.id}/access-requests/{req1_id}/revoke",
            json={"review_comment": "Project phase completed"},
        )
        self.assertEqual(res_revoke.status_code, 200)

        # Verify Requester 1 got notification: "Access Grant Revoked"
        self._authenticate(requester1)
        res_notif_rev = self.client.get(f"/organizations/{org.id}/notifications")
        notifs_rev = res_notif_rev.json()["notifications"]
        self.assertTrue(any(n["title"] == "Access Grant Revoked" for n in notifs_rev))

        # Verify Audit Log: "access_request.revoked"
        self._authenticate(admin)
        res_audit4 = self.client.get(f"/organizations/{org.id}/audit-logs")
        actions4 = [log["action"] for log in res_audit4.json()["events"]]
        self.assertIn("access_request.revoked", actions4)


if __name__ == "__main__":
    unittest.main()
