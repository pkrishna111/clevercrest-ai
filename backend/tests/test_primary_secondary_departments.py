"""Tests for Primary and Secondary Department Membership (Task B).

Verifies:
1. Adding a member to their first department sets is_primary = True.
2. Adding the member to a second department preserves the first department and sets is_primary = False.
3. Duplicate department assignment raises 409 Conflict.
4. Setting a secondary department as primary makes it is_primary = True and sets prior primary to is_primary = False.
5. Removing a secondary department preserves the primary department.
6. Removing a primary department automatically promotes the oldest remaining secondary department to primary.
7. Removing the last department leaves organization membership active with 0 department memberships.
"""

import unittest
import uuid
from sqlalchemy import select

from app.models.department import Department, DepartmentMembership
from app.models.organization_membership import OrganizationMembershipStatus
from tests.members_test_support import OrganizationApiTestCase, TestSessionLocal


class PrimarySecondaryDepartmentsTests(OrganizationApiTestCase):

    def _create_department(self, org, name: str) -> Department:
        dept = Department(
            organization_id=org.id,
            name=name,
            description=f"{name} description",
        )
        self.db.add(dept)
        self.db.flush()
        return dept

    def test_primary_and_secondary_lifecycle(self) -> None:
        org = self._create_organization("MultiDept Org")
        owner, _ = self._create_owner(org, "multidept_owner@example.com")
        member_user = self._create_user("multidept_user@example.com")
        mem = self._create_membership(member_user, org, role_name="member")

        dept_eng = self._create_department(org, "Engineering")
        dept_prod = self._create_department(org, "Product")
        dept_sec = self._create_department(org, "Security")
        self.db.commit()

        self._authenticate(owner)

        # 1. Assign Engineering (first department -> must be primary)
        resp1 = self.client.post(
            f"/organizations/{org.id}/departments/{dept_eng.id}/members",
            json={"organization_membership_id": str(mem.id)},
        )
        self.assertEqual(resp1.status_code, 201)

        eng_members = self.client.get(f"/organizations/{org.id}/departments/{dept_eng.id}/members").json()["members"]
        self.assertEqual(len(eng_members), 1)
        self.assertTrue(eng_members[0]["is_primary"])

        # 2. Assign Product (second department -> must NOT delete Engineering, must be secondary)
        resp2 = self.client.post(
            f"/organizations/{org.id}/departments/{dept_prod.id}/members",
            json={"organization_membership_id": str(mem.id)},
        )
        self.assertEqual(resp2.status_code, 201)

        # Check Engineering still has member and is still primary
        eng_members_after = self.client.get(f"/organizations/{org.id}/departments/{dept_eng.id}/members").json()["members"]
        self.assertEqual(len(eng_members_after), 1)
        self.assertTrue(eng_members_after[0]["is_primary"])

        # Check Product has member and is secondary
        prod_members = self.client.get(f"/organizations/{org.id}/departments/{dept_prod.id}/members").json()["members"]
        self.assertEqual(len(prod_members), 1)
        self.assertFalse(prod_members[0]["is_primary"])

        # 3. Duplicate assignment to Engineering is rejected
        resp_dup = self.client.post(
            f"/organizations/{org.id}/departments/{dept_eng.id}/members",
            json={"organization_membership_id": str(mem.id)},
        )
        self.assertEqual(resp_dup.status_code, 409)

        # Assign Security (third department -> secondary)
        resp3 = self.client.post(
            f"/organizations/{org.id}/departments/{dept_sec.id}/members",
            json={"organization_membership_id": str(mem.id)},
        )
        self.assertEqual(resp3.status_code, 201)

        sec_members = self.client.get(f"/organizations/{org.id}/departments/{dept_sec.id}/members").json()["members"]
        self.assertEqual(len(sec_members), 1)
        self.assertFalse(sec_members[0]["is_primary"])

        # 4. Make Product primary
        resp_make_primary = self.client.post(
            f"/organizations/{org.id}/departments/{dept_prod.id}/members/{mem.id}/primary",
        )
        self.assertEqual(resp_make_primary.status_code, 200)

        # Verify Product is now primary
        prod_members_updated = self.client.get(f"/organizations/{org.id}/departments/{dept_prod.id}/members").json()["members"]
        self.assertTrue(prod_members_updated[0]["is_primary"])

        # Verify Engineering is now secondary
        eng_members_updated = self.client.get(f"/organizations/{org.id}/departments/{dept_eng.id}/members").json()["members"]
        self.assertFalse(eng_members_updated[0]["is_primary"])

        # 5. Remove Security (secondary department) -> Product remains primary
        resp_del_sec = self.client.delete(
            f"/organizations/{org.id}/departments/{dept_sec.id}/members/{mem.id}"
        )
        self.assertEqual(resp_del_sec.status_code, 204)

        prod_members_check = self.client.get(f"/organizations/{org.id}/departments/{dept_prod.id}/members").json()["members"]
        self.assertTrue(prod_members_check[0]["is_primary"])

        # 6. Remove Product (primary department) -> Engineering (remaining secondary) must be promoted to primary
        resp_del_prod = self.client.delete(
            f"/organizations/{org.id}/departments/{dept_prod.id}/members/{mem.id}"
        )
        self.assertEqual(resp_del_prod.status_code, 204)

        eng_members_promoted = self.client.get(f"/organizations/{org.id}/departments/{dept_eng.id}/members").json()["members"]
        self.assertEqual(len(eng_members_promoted), 1)
        self.assertTrue(eng_members_promoted[0]["is_primary"])

        # 7. Remove Engineering (last department) -> user has 0 department memberships but remains org member
        resp_del_eng = self.client.delete(
            f"/organizations/{org.id}/departments/{dept_eng.id}/members/{mem.id}"
        )
        self.assertEqual(resp_del_eng.status_code, 204)

        reloaded_mem = self._reload_membership(mem.id)
        self.assertIsNotNone(reloaded_mem)
        self.assertEqual(reloaded_mem.status, OrganizationMembershipStatus.ACTIVE)


if __name__ == "__main__":
    unittest.main()
