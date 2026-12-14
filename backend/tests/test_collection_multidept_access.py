"""Tests for Collection Access with Multiple Departments (Task C).

Verifies that get_accessible_collection_ids and endpoints properly grant access to:
1. Organization-wide collections (department_id IS NULL).
2. Collections owned by member's primary department.
3. Collections owned by member's secondary department.
4. Collections explicitly shared with member's secondary department.
5. Collections owned by unassigned departments remain inaccessible.
"""

import unittest
import uuid

from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.collection_share import CollectionDepartmentShare
from app.models.department import Department, DepartmentMembership
from app.services.collection_service import get_accessible_collection_ids, is_collection_accessible
from tests.members_test_support import OrganizationApiTestCase


class CollectionMultiDeptAccessTests(OrganizationApiTestCase):

    def _create_department(self, org, name: str) -> Department:
        dept = Department(
            organization_id=org.id,
            name=name,
            description=f"{name} description",
        )
        self.db.add(dept)
        self.db.flush()
        return dept

    def _create_collection(self, org, owner_id: uuid.UUID, name: str, dept: Department | None = None) -> Collection:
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

    def test_multi_department_collection_access(self) -> None:
        org = self._create_organization("Coll MultiDept Org")
        owner, _ = self._create_owner(org, "coll_owner@example.com")
        member_user = self._create_user("coll_member@example.com")
        mem = self._create_membership(member_user, org, role_name="member")

        dept_a = self._create_department(org, "Dept Alpha")
        dept_b = self._create_department(org, "Dept Beta")
        dept_c = self._create_department(org, "Dept Gamma")
        dept_d = self._create_department(org, "Dept Delta")

        # Assign Member to Dept A (primary) and Dept B (secondary)
        dm_a = DepartmentMembership(
            department_id=dept_a.id,
            organization_membership_id=mem.id,
            is_primary=True,
        )
        dm_b = DepartmentMembership(
            department_id=dept_b.id,
            organization_membership_id=mem.id,
            is_primary=False,
        )
        self.db.add(dm_a)
        self.db.add(dm_b)

        # Collections
        coll_orgwide = self._create_collection(org, owner.id, "Org Wide Coll", None)
        coll_dept_a = self._create_collection(org, owner.id, "Dept A Coll", dept_a)
        coll_dept_b = self._create_collection(org, owner.id, "Dept B Coll", dept_b)
        coll_dept_c = self._create_collection(org, owner.id, "Dept C Coll", dept_c)
        coll_dept_d = self._create_collection(org, owner.id, "Dept D Coll", dept_d)

        # Explicitly share Dept D's collection with Dept B (member's secondary department)
        share = CollectionDepartmentShare(
            organization_id=org.id,
            collection_id=coll_dept_d.id,
            department_id=dept_b.id,
        )
        self.db.add(share)
        self.db.commit()

        # Check accessible IDs for member
        accessible = get_accessible_collection_ids(self.db, mem)

        # Must include:
        # 1. Org-wide
        self.assertIn(coll_orgwide.id, accessible)
        # 2. Dept A (primary)
        self.assertIn(coll_dept_a.id, accessible)
        # 3. Dept B (secondary)
        self.assertIn(coll_dept_b.id, accessible)
        # 4. Dept D shared with Dept B
        self.assertIn(coll_dept_d.id, accessible)

        # Must NOT include:
        # Dept C (unassigned department, not shared)
        self.assertNotIn(coll_dept_c.id, accessible)

        # Helper is_collection_accessible
        self.assertTrue(is_collection_accessible(self.db, mem, coll_orgwide.id))
        self.assertTrue(is_collection_accessible(self.db, mem, coll_dept_a.id))
        self.assertTrue(is_collection_accessible(self.db, mem, coll_dept_b.id))
        self.assertTrue(is_collection_accessible(self.db, mem, coll_dept_d.id))
        self.assertFalse(is_collection_accessible(self.db, mem, coll_dept_c.id))

        # Test collections API list for member
        self._authenticate(member_user)
        resp = self.client.get(f"/organizations/{org.id}/collections")
        self.assertEqual(resp.status_code, 200)
        returned_ids = {c["id"] for c in resp.json()["collections"]}

        self.assertIn(str(coll_orgwide.id), returned_ids)
        self.assertIn(str(coll_dept_a.id), returned_ids)
        self.assertIn(str(coll_dept_b.id), returned_ids)
        self.assertIn(str(coll_dept_d.id), returned_ids)
        self.assertNotIn(str(coll_dept_c.id), returned_ids)


if __name__ == "__main__":
    unittest.main()
