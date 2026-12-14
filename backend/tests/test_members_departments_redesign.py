"""Comprehensive tests for Members & Departments redesign:
- Role-aware directory visibility & colleague masking
- Viewer role members.view permission & listing
- Multi-department serialization with primary flag
- Creator automatic assignment on department creation
- Controlled self-leave for secondary departments (409 on primary)
- Department member listing restriction (403 for non-members)
- Department pre-aggregated member counts in listing
"""

import unittest
from uuid import UUID
from sqlalchemy import select

from tests.members_test_support import OrganizationApiTestCase, TestSessionLocal
from app.models.department import Department, DepartmentMembership, DepartmentStatus
from app.models.organization import Organization
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.user import User, UserStatus


class MembersDepartmentsRedesignTests(OrganizationApiTestCase):
    def _create_department(
        self,
        organization: Organization,
        name: str = "Engineering",
        description: str | None = "Engineering department",
        status: DepartmentStatus = DepartmentStatus.ACTIVE,
    ) -> Department:
        dept = Department(
            organization_id=organization.id,
            name=name,
            description=description,
            status=status,
        )
        self.db.add(dept)
        self.db.flush()
        return dept

    def _create_department_membership(
        self,
        department: Department,
        membership: OrganizationMembership,
        is_primary: bool = False,
    ) -> DepartmentMembership:
        dm = DepartmentMembership(
            department_id=department.id,
            organization_membership_id=membership.id,
            is_primary=is_primary,
        )
        self.db.add(dm)
        self.db.flush()
        return dm

    def _reload_department_membership(
        self,
        department_id: UUID,
        membership_id: UUID,
    ) -> DepartmentMembership | None:
        db = TestSessionLocal()
        try:
            return db.scalar(
                select(DepartmentMembership).where(
                    DepartmentMembership.department_id == department_id,
                    DepartmentMembership.organization_membership_id == membership_id,
                )
            )
        finally:
            db.close()

    def test_owner_sees_all_members_including_suspended_and_removed(self) -> None:
        org = self._create_organization("Full Directory Org")
        owner, _ = self._create_owner(org, "owner@example.com")
        active_u = self._create_user("active@example.com")
        self._create_membership(active_u, org, role_name="member", membership_status=OrganizationMembershipStatus.ACTIVE)
        susp_u = self._create_user("suspended@example.com")
        self._create_membership(susp_u, org, role_name="member", membership_status=OrganizationMembershipStatus.SUSPENDED)
        rem_u = self._create_user("removed@example.com")
        self._create_membership(rem_u, org, role_name="member", membership_status=OrganizationMembershipStatus.REMOVED)
        self.db.commit()

        self._authenticate(owner)
        resp = self.client.get(f"/organizations/{org.id}/members")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["members"]
        self.assertEqual(len(data), 4)
        statuses = {m["membership_status"] for m in data}
        self.assertEqual(statuses, {"active", "suspended", "removed"})
        # Owner sees emails for all
        for m in data:
            self.assertIsNotNone(m["email"])

    def test_regular_member_sees_only_colleagues_leadership_and_self(self) -> None:
        org = self._create_organization("Scoped Org")
        owner, _ = self._create_owner(org, "leader@example.com")

        # Dept 1: Alpha
        dept_alpha = self._create_department(org, "Alpha")
        # Dept 2: Beta
        dept_beta = self._create_department(org, "Beta")

        # Member 1 (caller) in Alpha
        u1 = self._create_user("m1@example.com")
        u1.first_name = "Alice"
        u1.last_name = "Smith"
        m1 = self._create_membership(u1, org, role_name="member")
        self._create_department_membership(dept_alpha, m1, is_primary=True)

        # Member 2 in Alpha (colleague)
        u2 = self._create_user("m2@example.com")
        u2.first_name = "Bob"
        u2.last_name = "Jones"
        m2 = self._create_membership(u2, org, role_name="member")
        self._create_department_membership(dept_alpha, m2, is_primary=True)

        # Member 3 in Beta only (different department - should NOT be visible)
        u3 = self._create_user("m3@example.com")
        u3.first_name = "Charlie"
        u3.last_name = "Brown"
        m3 = self._create_membership(u3, org, role_name="member")
        self._create_department_membership(dept_beta, m3, is_primary=True)

        self.db.commit()

        self._authenticate(u1)
        resp = self.client.get(f"/organizations/{org.id}/members")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["members"]
        user_ids = {m["user_id"] for m in data}

        # Must see self (u1), colleague (u2), and owner
        self.assertIn(str(u1.id), user_ids)
        self.assertIn(str(u2.id), user_ids)
        self.assertIn(str(owner.id), user_ids)
        # Must NOT see Charlie (u3)
        self.assertNotIn(str(u3.id), user_ids)

        # Colleague details masking check
        for m in data:
            if m["user_id"] == str(u1.id):
                # Self sees own email
                self.assertEqual(m["email"], "m1@example.com")
            else:
                # Colleague and leadership email masked for regular user
                self.assertIsNone(m["email"])
                self.assertIsNone(m["is_email_verified"])

    def test_non_department_member_sees_only_self_and_leadership(self) -> None:
        org = self._create_organization("No Dept Org")
        owner, _ = self._create_owner(org, "ceo@example.com")

        dept = self._create_department(org, "Engineering")
        eng_u = self._create_user("eng@example.com")
        eng_m = self._create_membership(eng_u, org, role_name="member")
        self._create_department_membership(dept, eng_m, is_primary=True)

        # Lonely user with NO department
        lonely_u = self._create_user("lonely@example.com")
        lonely_m = self._create_membership(lonely_u, org, role_name="member")
        self.db.commit()

        self._authenticate(lonely_u)
        resp = self.client.get(f"/organizations/{org.id}/members")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["members"]
        user_ids = {m["user_id"] for m in data}

        # Sees self and owner, but NOT eng_u
        self.assertEqual(len(data), 2)
        self.assertIn(str(lonely_u.id), user_ids)
        self.assertIn(str(owner.id), user_ids)
        self.assertNotIn(str(eng_u.id), user_ids)

    def test_viewer_system_role_can_list_colleagues(self) -> None:
        org = self._create_organization("Viewer Org")
        owner, _ = self._create_owner(org, "owner@example.com")

        dept = self._create_department(org, "Design")
        viewer_u = self._create_user("viewer@example.com")
        viewer_m = self._create_membership(viewer_u, org, role_name="viewer")
        self._create_department_membership(dept, viewer_m, is_primary=True)

        colleague_u = self._create_user("colleague@example.com")
        colleague_m = self._create_membership(colleague_u, org, role_name="member")
        self._create_department_membership(dept, colleague_m, is_primary=True)
        self.db.commit()

        self._authenticate(viewer_u)
        resp = self.client.get(f"/organizations/{org.id}/members")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()["members"]
        user_ids = {m["user_id"] for m in data}
        self.assertIn(str(viewer_u.id), user_ids)
        self.assertIn(str(colleague_u.id), user_ids)

    def test_multi_department_serialization_with_primary_flag(self) -> None:
        org = self._create_organization("Multi Dept Org")
        owner, _ = self._create_owner(org, "owner@example.com")

        dept1 = self._create_department(org, "Alpha")
        dept2 = self._create_department(org, "Beta")

        user = self._create_user("multi@example.com")
        mem = self._create_membership(user, org, role_name="member")
        self._create_department_membership(dept1, mem, is_primary=True)
        self._create_department_membership(dept2, mem, is_primary=False)
        self.db.commit()

        self._authenticate(owner)
        resp = self.client.get(f"/organizations/{org.id}/members")
        self.assertEqual(resp.status_code, 200)
        multi_m = next(m for m in resp.json()["members"] if m["id"] == str(mem.id))

        self.assertEqual(multi_m["department_id"], str(dept1.id))
        self.assertEqual(multi_m["department_name"], "Alpha")
        self.assertEqual(len(multi_m["departments"]), 2)
        primary_dept = next(d for d in multi_m["departments"] if d["is_primary"])
        secondary_dept = next(d for d in multi_m["departments"] if not d["is_primary"])
        self.assertEqual(primary_dept["id"], str(dept1.id))
        self.assertEqual(secondary_dept["id"], str(dept2.id))

    def test_creator_automatic_assignment_on_department_creation(self) -> None:
        org = self._create_organization("Creator Assign Org")
        user = self._create_user("creator@example.com")
        mem = self._create_membership(user, org, role_name="owner")
        self.db.commit()

        self._authenticate(user)

        # 1. First department: creator has no primary, so this becomes primary
        resp1 = self.client.post(
            f"/organizations/{org.id}/departments",
            json={"name": "Dept One"},
        )
        self.assertEqual(resp1.status_code, 201)
        dept1_id = resp1.json()["department"]["id"]

        dm1 = self._reload_department_membership(UUID(dept1_id), mem.id)
        self.assertIsNotNone(dm1)
        self.assertTrue(dm1.is_primary)
        self.assertEqual(resp1.json()["department"]["member_count"], 1)

        # 2. Second department: creator already has primary (Dept One), so Dept Two is secondary
        resp2 = self.client.post(
            f"/organizations/{org.id}/departments",
            json={"name": "Dept Two"},
        )
        self.assertEqual(resp2.status_code, 201)
        dept2_id = resp2.json()["department"]["id"]

        dm2 = self._reload_department_membership(UUID(dept2_id), mem.id)
        self.assertIsNotNone(dm2)
        self.assertFalse(dm2.is_primary)
        self.assertEqual(resp2.json()["department"]["member_count"], 1)

    def test_controlled_self_leave_secondary_department(self) -> None:
        org = self._create_organization("Self Leave Org")
        user = self._create_user("leaver@example.com")
        mem = self._create_membership(user, org, role_name="member")
        dept_primary = self._create_department(org, "Primary Dept")
        dept_secondary = self._create_department(org, "Secondary Dept")
        self._create_department_membership(dept_primary, mem, is_primary=True)
        self._create_department_membership(dept_secondary, mem, is_primary=False)
        self.db.commit()

        self._authenticate(user)

        # Attempt to leave primary department -> must fail with 409 Conflict
        resp_primary = self.client.post(
            f"/organizations/{org.id}/departments/{dept_primary.id}/leave"
        )
        self.assertEqual(resp_primary.status_code, 409)
        self.assertIn("primary department", resp_primary.json()["detail"].lower())

        # Attempt to leave secondary department via POST /leave -> must succeed
        resp_sec = self.client.post(
            f"/organizations/{org.id}/departments/{dept_secondary.id}/leave"
        )
        self.assertEqual(resp_sec.status_code, 200)

        # Verify membership removed from secondary department
        dm_sec = self._reload_department_membership(dept_secondary.id, mem.id)
        self.assertIsNone(dm_sec)

        # Primary membership is untouched
        dm_prim = self._reload_department_membership(dept_primary.id, mem.id)
        self.assertIsNotNone(dm_prim)
        self.assertTrue(dm_prim.is_primary)

    def test_cannot_view_members_of_unassigned_department(self) -> None:
        org = self._create_organization("Dept Barrier Org")
        owner, _ = self._create_owner(org, "owner@example.com")

        dept_secret = self._create_department(org, "Secret Operations")
        dept_open = self._create_department(org, "Open Operations")

        user = self._create_user("outsider@example.com")
        mem = self._create_membership(user, org, role_name="member")
        self._create_department_membership(dept_open, mem, is_primary=True)
        self.db.commit()

        self._authenticate(user)

        # Allowed to view own department members
        resp_own = self.client.get(f"/organizations/{org.id}/departments/{dept_open.id}/members")
        self.assertEqual(resp_own.status_code, 200)

        # Forbidden from viewing unassigned department members
        resp_secret = self.client.get(f"/organizations/{org.id}/departments/{dept_secret.id}/members")
        self.assertEqual(resp_secret.status_code, 403)
        self.assertIn("permission", resp_secret.json()["detail"].lower())

    def test_department_listing_pre_aggregates_member_count(self) -> None:
        org = self._create_organization("Count Org")
        owner, _ = self._create_owner(org, "owner@example.com")

        dept = self._create_department(org, "Analytics")
        u1 = self._create_user("a@example.com")
        m1 = self._create_membership(u1, org, role_name="member")
        self._create_department_membership(dept, m1, is_primary=True)

        u2 = self._create_user("b@example.com")
        m2 = self._create_membership(u2, org, role_name="member")
        self._create_department_membership(dept, m2, is_primary=True)
        self.db.commit()

        self._authenticate(owner)
        resp = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(resp.status_code, 200)
        depts = resp.json()["departments"]
        analytics = next(d for d in depts if d["id"] == str(dept.id))
        self.assertEqual(analytics["member_count"], 2)


if __name__ == "__main__":
    unittest.main()
