"""Comprehensive API tests for the Departments module (Module 5).

Verifies:
- Authentication & RBAC permission enforcement (departments.view, departments.manage, system & custom roles)
- Inactive user, suspended membership, inactive/suspended organization rejection
- Multi-tenancy isolation across organizations
- CRUD operations, input validation, max lengths, forbidden extras, and error handling
- Status transitions (active <-> inactive), idempotency, and rules for inactive departments
- Department memberships (M2M via OrganizationMembership), duplicate prevention, rich member listings,
  safe removal preserving organization membership, and rejection of foreign memberships.
"""

import unittest
import uuid

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.models.department import Department, DepartmentMembership, DepartmentStatus
from app.models.organization import Organization, OrganizationStatus
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole
from app.models.user import User, UserStatus
from tests.members_test_support import (
    OrganizationApiTestCase,
    TestSessionLocal,
)


class DepartmentsApiTests(OrganizationApiTestCase):
    """Department endpoints test suite exercising HTTP API and database behavior."""

    def _clear_test_data(self) -> None:
        """Wipe collection and department tables before memberships and organizations."""
        db = TestSessionLocal()
        try:
            db.execute(text("DELETE FROM collections"))
            db.execute(text("DELETE FROM department_memberships"))
            db.execute(text("DELETE FROM departments"))
            db.commit()
        finally:
            db.close()
        super()._clear_test_data()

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
    ) -> DepartmentMembership:
        dm = DepartmentMembership(
            department_id=department.id,
            organization_membership_id=membership.id,
        )
        self.db.add(dm)
        self.db.flush()
        return dm

    def _reload_department(self, department_id: uuid.UUID) -> Department | None:
        db = TestSessionLocal()
        try:
            return db.get(Department, department_id)
        finally:
            db.close()

    def _reload_department_membership(
        self,
        department_id: uuid.UUID,
        membership_id: uuid.UUID,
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

    # =========================================================================
    # A. AUTHENTICATION AND PERMISSIONS
    # =========================================================================

    def test_unauthenticated_requests_are_rejected(self) -> None:
        """Every department endpoint rejects unauthenticated requests with 401."""
        org = self._create_organization("Unauth Org")
        dept = self._create_department(org, "Security")
        self.db.commit()

        # Ensure no cookies
        self.client.cookies.clear()
        fake_uuid = uuid.uuid4()

        endpoints = [
            ("get", f"/organizations/{org.id}/departments", {}),
            ("get", f"/organizations/{org.id}/departments/{dept.id}", {}),
            ("post", f"/organizations/{org.id}/departments", {"json": {"name": "New"}}),
            ("patch", f"/organizations/{org.id}/departments/{dept.id}", {"json": {"name": "Edit"}}),
            ("patch", f"/organizations/{org.id}/departments/{dept.id}/status", {"json": {"status": "inactive"}}),
            ("get", f"/organizations/{org.id}/departments/{dept.id}/members", {}),
            ("post", f"/organizations/{org.id}/departments/{dept.id}/members", {"json": {"organization_membership_id": str(fake_uuid)}}),
            ("delete", f"/organizations/{org.id}/departments/{dept.id}/members/{fake_uuid}", {}),
        ]

        for method, url, kwargs in endpoints:
            with self.subTest(method=method, url=url):
                client_fn = getattr(self.client, method)
                response = client_fn(url, **kwargs)
                self.assertEqual(response.status_code, 401)

    def test_owner_can_perform_all_department_operations(self) -> None:
        """Owner role possesses departments.view and departments.manage."""
        org = self._create_organization("Owner Org")
        owner, owner_mem = self._create_owner(org, "owner-dept@example.com")
        member_user = self._create_user("target-member@example.com")
        target_mem = self._create_membership(member_user, org, role_name="member")
        self.db.commit()

        self._authenticate(owner)

        # 1. Create department
        resp = self.client.post(
            f"/organizations/{org.id}/departments",
            json={"name": "DevOps", "description": "Cloud operations"},
        )
        self.assertEqual(resp.status_code, 201)
        dept_id = resp.json()["department"]["id"]

        # 2. List departments
        resp = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["departments"]), 1)

        # 3. Get department
        resp = self.client.get(f"/organizations/{org.id}/departments/{dept_id}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["name"], "DevOps")

        # 4. Update department
        resp = self.client.patch(
            f"/organizations/{org.id}/departments/{dept_id}",
            json={"name": "SRE", "description": "Site reliability"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["department"]["name"], "SRE")

        # 5. Add member
        resp = self.client.post(
            f"/organizations/{org.id}/departments/{dept_id}/members",
            json={"organization_membership_id": str(target_mem.id)},
        )
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()["department"]["member_count"], 2)

        # 6. List members
        resp = self.client.get(f"/organizations/{org.id}/departments/{dept_id}/members")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["members"]), 2)

        # 7. Remove member
        resp = self.client.delete(
            f"/organizations/{org.id}/departments/{dept_id}/members/{target_mem.id}"
        )
        self.assertEqual(resp.status_code, 204)

        # 8. Status transition
        resp = self.client.patch(
            f"/organizations/{org.id}/departments/{dept_id}/status",
            json={"status": "inactive"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["department"]["status"], "inactive")

    def test_admin_can_perform_all_department_operations(self) -> None:
        """Admin role possesses departments.view and departments.manage."""
        org = self._create_organization("Admin Org")
        admin_user = self._create_user("admin-dept@example.com")
        self._create_membership(admin_user, org, role_name="admin", legacy_role=OrganizationMembershipRole.ADMIN)
        self.db.commit()

        self._authenticate(admin_user)

        resp = self.client.post(
            f"/organizations/{org.id}/departments",
            json={"name": "QA", "description": "Quality Assurance"},
        )
        self.assertEqual(resp.status_code, 201)
        dept_id = resp.json()["department"]["id"]

        resp = self.client.get(f"/organizations/{org.id}/departments/{dept_id}")
        self.assertEqual(resp.status_code, 200)

        resp = self.client.patch(
            f"/organizations/{org.id}/departments/{dept_id}",
            json={"name": "Testing"},
        )
        self.assertEqual(resp.status_code, 200)

    def test_member_can_read_departments_and_members_but_cannot_manage(self) -> None:
        """Member role possesses departments.view but lacks departments.manage."""
        org = self._create_organization("Member Org")
        member_user = self._create_user("member-dept@example.com")
        mem = self._create_membership(member_user, org, role_name="member")
        dept = self._create_department(org, "Analytics")
        self._create_department_membership(dept, mem)
        self.db.commit()

        self._authenticate(member_user)

        # Reading allowed
        self.assertEqual(self.client.get(f"/organizations/{org.id}/departments").status_code, 200)
        self.assertEqual(self.client.get(f"/organizations/{org.id}/departments/{dept.id}").status_code, 200)
        self.assertEqual(self.client.get(f"/organizations/{org.id}/departments/{dept.id}/members").status_code, 200)

        # Mutations denied
        self.assertEqual(
            self.client.post(f"/organizations/{org.id}/departments", json={"name": "Forbidden"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(f"/organizations/{org.id}/departments/{dept.id}", json={"name": "Renamed"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(f"/organizations/{org.id}/departments/{dept.id}/status", json={"status": "inactive"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/organizations/{org.id}/departments/{dept.id}/members", json={"organization_membership_id": str(mem.id)}).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(f"/organizations/{org.id}/departments/{dept.id}/members/{mem.id}").status_code,
            403,
        )

    def test_viewer_can_read_departments_and_members_but_cannot_manage(self) -> None:
        """Viewer role possesses departments.view but lacks departments.manage."""
        org = self._create_organization("Viewer Org")
        viewer_user = self._create_user("viewer-dept@example.com")
        mem = self._create_membership(viewer_user, org, role_name="viewer", legacy_role=OrganizationMembershipRole.VIEWER)
        dept = self._create_department(org, "Support")
        self._create_department_membership(dept, mem)
        self.db.commit()

        self._authenticate(viewer_user)

        # Reading allowed
        self.assertEqual(self.client.get(f"/organizations/{org.id}/departments").status_code, 200)
        self.assertEqual(self.client.get(f"/organizations/{org.id}/departments/{dept.id}").status_code, 200)
        self.assertEqual(self.client.get(f"/organizations/{org.id}/departments/{dept.id}/members").status_code, 200)

        # Mutations denied
        self.assertEqual(
            self.client.post(f"/organizations/{org.id}/departments", json={"name": "Forbidden"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(f"/organizations/{org.id}/departments/{dept.id}", json={"name": "Renamed"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(f"/organizations/{org.id}/departments/{dept.id}/status", json={"status": "inactive"}).status_code,
            403,
        )

    def test_custom_role_with_departments_view_can_read_only(self) -> None:
        """Custom role with only departments.view can read but not mutate."""
        org = self._create_organization("Custom View Org")
        self._create_all_system_roles(org)
        user = self._create_user("custom-reader@example.com")
        role = self._create_custom_role(org, "Dept Auditor", ["departments.view"])
        mem = OrganizationMembership(
            user_id=user.id,
            organization_id=org.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=role.id,
        )
        self.db.add(mem)
        dept = self._create_department(org, "Audit Dept")
        self._create_department_membership(dept, mem)
        self.db.commit()

        self._authenticate(user)

        self.assertEqual(self.client.get(f"/organizations/{org.id}/departments").status_code, 200)
        self.assertEqual(self.client.get(f"/organizations/{org.id}/departments/{dept.id}").status_code, 200)
        self.assertEqual(self.client.get(f"/organizations/{org.id}/departments/{dept.id}/members").status_code, 200)

        self.assertEqual(
            self.client.post(f"/organizations/{org.id}/departments", json={"name": "Denied"}).status_code,
            403,
        )

    def test_custom_role_with_departments_manage_can_mutate_and_inspect_own_role(self) -> None:
        """Custom role with departments.view and departments.manage can mutate departments,
        and can inspect their own role even without roles.view.
        """
        org = self._create_organization("Custom Manage Org")
        self._create_all_system_roles(org)
        user = self._create_user("custom-lead@example.com")
        role = self._create_custom_role(org, "Dept Manager", ["departments.view", "departments.manage"])
        mem = OrganizationMembership(
            user_id=user.id,
            organization_id=org.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=role.id,
        )
        self.db.add(mem)
        self.db.commit()

        self._authenticate(user)

        # 1. Management works
        resp = self.client.post(
            f"/organizations/{org.id}/departments",
            json={"name": "Innovations", "description": "R&D"},
        )
        self.assertEqual(resp.status_code, 201)
        dept_id = resp.json()["department"]["id"]

        # 2. Inspecting own role succeeds (Phase D requirement)
        resp_role = self.client.get(f"/organizations/{org.id}/roles/{role.id}")
        self.assertEqual(resp_role.status_code, 200)
        perms = {p["name"] for p in resp_role.json()["permissions"]}
        self.assertIn("departments.manage", perms)
        self.assertIn("departments.view", perms)

        # 3. Inspecting another role is denied because caller lacks roles.view
        other_role = self.db.query(OrganizationRole).filter_by(organization_id=org.id, name="owner").one()
        resp_other = self.client.get(f"/organizations/{org.id}/roles/{other_role.id}")
        self.assertEqual(resp_other.status_code, 403)

    def test_custom_role_without_department_permissions_is_denied(self) -> None:
        """Custom role lacking departments.view receives 403."""
        org = self._create_organization("No Dept Perm Org")
        self._create_all_system_roles(org)
        user = self._create_user("documents-only@example.com")
        role = self._create_custom_role(org, "Doc Clerk", ["documents.view"])
        mem = OrganizationMembership(
            user_id=user.id,
            organization_id=org.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=role.id,
        )
        self.db.add(mem)
        dept = self._create_department(org, "Doc Dept")
        self.db.commit()

        self._authenticate(user)

        self.assertEqual(self.client.get(f"/organizations/{org.id}/departments").status_code, 403)
        self.assertEqual(self.client.get(f"/organizations/{org.id}/departments/{dept.id}").status_code, 403)
        self.assertEqual(self.client.get(f"/organizations/{org.id}/departments/{dept.id}/members").status_code, 403)

    def test_suspended_user_is_denied(self) -> None:
        org = self._create_organization("Suspended User Org")
        user = self._create_user("suspended-user@example.com", user_status=UserStatus.SUSPENDED)
        self._create_membership(user, org, role_name="owner")
        self.db.commit()

        self._authenticate(user)
        resp = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(resp.status_code, 403)
        self.assertIn("suspended", resp.json()["detail"].lower())

    def test_inactive_user_is_denied(self) -> None:
        org = self._create_organization("Inactive User Org")
        user = self._create_user("inactive-user@example.com", user_status=UserStatus.INACTIVE)
        self._create_membership(user, org, role_name="owner")
        self.db.commit()

        self._authenticate(user)
        resp = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(resp.status_code, 403)
        self.assertIn("inactive", resp.json()["detail"].lower())

    def test_suspended_membership_is_denied(self) -> None:
        org = self._create_organization("Suspended Mem Org")
        user = self._create_user("suspended-mem@example.com")
        self._create_membership(
            user,
            org,
            role_name="owner",
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        self.db.commit()

        self._authenticate(user)
        resp = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(resp.status_code, 403)
        self.assertIn("suspended", resp.json()["detail"].lower())

    def test_removed_membership_is_denied(self) -> None:
        org = self._create_organization("Removed Mem Org")
        user = self._create_user("removed-mem@example.com")
        self._create_membership(
            user,
            org,
            role_name="owner",
            membership_status=OrganizationMembershipStatus.REMOVED,
        )
        self.db.commit()

        self._authenticate(user)
        resp = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(resp.status_code, 403)
        self.assertIn("removed", resp.json()["detail"].lower())

    def test_inactive_organization_is_denied(self) -> None:
        org = self._create_organization("Inactive Org", organization_status=OrganizationStatus.INACTIVE)
        user = self._create_user("inactive-org-user@example.com")
        self._create_membership(user, org, role_name="owner")
        self.db.commit()

        self._authenticate(user)
        resp = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(resp.status_code, 403)
        self.assertIn("inactive", resp.json()["detail"].lower())

    def test_suspended_organization_is_denied(self) -> None:
        org = self._create_organization("Suspended Org", organization_status=OrganizationStatus.SUSPENDED)
        user = self._create_user("suspended-org-user@example.com")
        self._create_membership(user, org, role_name="owner")
        self.db.commit()

        self._authenticate(user)
        resp = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(resp.status_code, 403)
        self.assertIn("suspended", resp.json()["detail"].lower())

    def test_non_member_of_organization_is_denied(self) -> None:
        org_a = self._create_organization("Org A")
        org_b = self._create_organization("Org B")
        user_a = self._create_user("user-a@example.com")
        self._create_membership(user_a, org_a, role_name="owner")
        self.db.commit()

        self._authenticate(user_a)
        # Attempt to access Org B's departments
        resp = self.client.get(f"/organizations/{org_b.id}/departments")
        self.assertEqual(resp.status_code, 403)

    # =========================================================================
    # B. TENANT ISOLATION
    # =========================================================================

    def test_cross_tenant_isolation_enforced(self) -> None:
        """Organization A cannot view, update, list members, or mutate Organization B's department."""
        org_a = self._create_organization("Tenant A")
        org_b = self._create_organization("Tenant B")

        user_a = self._create_user("tenant-a-owner@example.com")
        self._create_membership(user_a, org_a, role_name="owner")

        user_b = self._create_user("tenant-b-owner@example.com")
        mem_b = self._create_membership(user_b, org_b, role_name="owner")

        dept_b = self._create_department(org_b, "B Secret Dept")
        self._create_department_membership(dept_b, mem_b)
        self.db.commit()

        self._authenticate(user_a)

        # 1. Org A cannot get Org B department
        resp = self.client.get(f"/organizations/{org_a.id}/departments/{dept_b.id}")
        self.assertEqual(resp.status_code, 404)

        # 2. Org A cannot update Org B department
        resp = self.client.patch(
            f"/organizations/{org_a.id}/departments/{dept_b.id}",
            json={"name": "Hijacked"},
        )
        self.assertEqual(resp.status_code, 404)
        reloaded_b = self._reload_department(dept_b.id)
        self.assertEqual(reloaded_b.name, "B Secret Dept")

        # 3. Org A cannot change status of Org B department
        resp = self.client.patch(
            f"/organizations/{org_a.id}/departments/{dept_b.id}/status",
            json={"status": "inactive"},
        )
        self.assertEqual(resp.status_code, 404)
        reloaded_b = self._reload_department(dept_b.id)
        self.assertEqual(reloaded_b.status, DepartmentStatus.ACTIVE)

        # 4. Org A cannot list Org B department members
        resp = self.client.get(f"/organizations/{org_a.id}/departments/{dept_b.id}/members")
        self.assertEqual(resp.status_code, 404)

        # 5. Org A cannot remove member from Org B department
        resp = self.client.delete(f"/organizations/{org_a.id}/departments/{dept_b.id}/members/{mem_b.id}")
        self.assertEqual(resp.status_code, 404)

    def test_cannot_assign_foreign_organization_member_to_department(self) -> None:
        """Org A cannot add a member belonging to Org B into an Org A department."""
        org_a = self._create_organization("Tenant A")
        org_b = self._create_organization("Tenant B")

        user_a = self._create_user("tenant-a-owner@example.com")
        self._create_membership(user_a, org_a, role_name="owner")
        dept_a = self._create_department(org_a, "A Engineering")

        user_b = self._create_user("tenant-b-user@example.com")
        mem_b = self._create_membership(user_b, org_b, role_name="member")
        self.db.commit()

        self._authenticate(user_a)

        resp = self.client.post(
            f"/organizations/{org_a.id}/departments/{dept_a.id}/members",
            json={"organization_membership_id": str(mem_b.id)},
        )
        # Foreign membership must not be attached and is reported as 404 (not in this org)
        self.assertEqual(resp.status_code, 404)
        self.assertIn("not found", resp.json()["detail"].lower())

    # =========================================================================
    # C. CRUD AND INPUT VALIDATION
    # =========================================================================

    def test_department_crud_operations(self) -> None:
        """Creation, retrieval, listing, partial update, and clearing description."""
        org = self._create_organization("CRUD Org")
        user, _ = self._create_owner(org, "crud-owner@example.com")
        self.db.commit()

        self._authenticate(user)

        # 1. Create with description
        resp = self.client.post(
            f"/organizations/{org.id}/departments",
            json={"name": "Engineering", "description": "Building product"},
        )
        self.assertEqual(resp.status_code, 201)
        data = resp.json()["department"]
        dept_id = data["id"]
        self.assertEqual(data["name"], "Engineering")
        self.assertEqual(data["description"], "Building product")
        self.assertEqual(data["status"], "active")
        self.assertEqual(data["member_count"], 1)

        # 2. Create second department with null description
        resp2 = self.client.post(
            f"/organizations/{org.id}/departments",
            json={"name": "Finance"},
        )
        self.assertEqual(resp2.status_code, 201)
        self.assertIsNone(resp2.json()["department"]["description"])

        # 3. List departments ordered by name
        resp_list = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(resp_list.status_code, 200)
        names = [d["name"] for d in resp_list.json()["departments"]]
        self.assertEqual(names, ["Engineering", "Finance"])

        # 4. Get department detail
        resp_get = self.client.get(f"/organizations/{org.id}/departments/{dept_id}")
        self.assertEqual(resp_get.status_code, 200)
        self.assertEqual(resp_get.json()["id"], dept_id)
        self.assertEqual(resp_get.json()["member_count"], 1)

        # 5. Partial update: name only
        resp_up1 = self.client.patch(
            f"/organizations/{org.id}/departments/{dept_id}",
            json={"name": "Core Engineering"},
        )
        self.assertEqual(resp_up1.status_code, 200)
        self.assertEqual(resp_up1.json()["department"]["name"], "Core Engineering")
        self.assertEqual(resp_up1.json()["department"]["description"], "Building product")

        # 6. Partial update: clear description by passing null
        resp_up2 = self.client.patch(
            f"/organizations/{org.id}/departments/{dept_id}",
            json={"description": None},
        )
        self.assertEqual(resp_up2.status_code, 200)
        self.assertIsNone(resp_up2.json()["department"]["description"])

    def test_duplicate_name_within_same_organization_is_rejected(self) -> None:
        """Duplicate department name in same organization returns 409 Conflict."""
        org = self._create_organization("Dup Name Org")
        user, _ = self._create_owner(org, "dup-owner@example.com")
        self._create_department(org, "Marketing")
        dept2 = self._create_department(org, "Sales")
        self.db.commit()

        self._authenticate(user)

        # Attempt to create duplicate name
        resp = self.client.post(
            f"/organizations/{org.id}/departments",
            json={"name": "Marketing"},
        )
        self.assertEqual(resp.status_code, 409)
        self.assertIn("already exists", resp.json()["detail"])

        # Attempt to update dept2 to "Marketing"
        resp_update = self.client.patch(
            f"/organizations/{org.id}/departments/{dept2.id}",
            json={"name": "Marketing"},
        )
        self.assertEqual(resp_update.status_code, 409)

        # Updating dept2 to its own existing name is allowed
        resp_self = self.client.patch(
            f"/organizations/{org.id}/departments/{dept2.id}",
            json={"name": "Sales"},
        )
        self.assertEqual(resp_self.status_code, 200)

    def test_identical_names_allowed_across_different_organizations(self) -> None:
        """Different organizations can have departments with identical names."""
        org_a = self._create_organization("Org Alpha")
        org_b = self._create_organization("Org Beta")

        user_a, _ = self._create_owner(org_a, "alpha-owner@example.com")
        user_b, _ = self._create_owner(org_b, "beta-owner@example.com")
        self.db.commit()

        self._authenticate(user_a)
        resp_a = self.client.post(
            f"/organizations/{org_a.id}/departments",
            json={"name": "Operations"},
        )
        self.assertEqual(resp_a.status_code, 201)

        self._authenticate(user_b)
        resp_b = self.client.post(
            f"/organizations/{org_b.id}/departments",
            json={"name": "Operations"},
        )
        self.assertEqual(resp_b.status_code, 201)

    def test_input_validation_rules(self) -> None:
        """Empty names, whitespace names, length bounds, and forbidden extra fields."""
        org = self._create_organization("Validation Org")
        user, _ = self._create_owner(org, "val-owner@example.com")
        dept = self._create_department(org, "Initial")
        self.db.commit()

        self._authenticate(user)

        # 1. Empty name on create
        resp = self.client.post(f"/organizations/{org.id}/departments", json={"name": ""})
        self.assertEqual(resp.status_code, 422)

        # 2. Whitespace-only name on create
        resp = self.client.post(f"/organizations/{org.id}/departments", json={"name": "   "})
        self.assertEqual(resp.status_code, 422)

        # 3. Name exceeding 255 chars
        resp = self.client.post(f"/organizations/{org.id}/departments", json={"name": "x" * 256})
        self.assertEqual(resp.status_code, 422)

        # 4. Description exceeding 2000 chars
        resp = self.client.post(
            f"/organizations/{org.id}/departments",
            json={"name": "Valid", "description": "d" * 2001},
        )
        self.assertEqual(resp.status_code, 422)

        # 5. Unexpected request fields (extra="forbid")
        resp = self.client.post(
            f"/organizations/{org.id}/departments",
            json={"name": "Valid", "status": "active"},
        )
        self.assertEqual(resp.status_code, 422)

        # 6. Empty update payload
        resp = self.client.patch(f"/organizations/{org.id}/departments/{dept.id}", json={})
        self.assertEqual(resp.status_code, 422)

        # 7. Null name on update
        resp = self.client.patch(f"/organizations/{org.id}/departments/{dept.id}", json={"name": None})
        self.assertEqual(resp.status_code, 422)

        # 8. Extra field on update
        resp = self.client.patch(
            f"/organizations/{org.id}/departments/{dept.id}",
            json={"name": "New", "organization_id": str(uuid.uuid4())},
        )
        self.assertEqual(resp.status_code, 422)

        # 9. Invalid status value
        resp = self.client.patch(
            f"/organizations/{org.id}/departments/{dept.id}/status",
            json={"status": "archived"},
        )
        self.assertEqual(resp.status_code, 422)

        # 10. Missing department ID
        fake_id = uuid.uuid4()
        resp = self.client.get(f"/organizations/{org.id}/departments/{fake_id}")
        self.assertEqual(resp.status_code, 404)

        # 11. Malformed UUID in path
        resp = self.client.get(f"/organizations/{org.id}/departments/not-a-valid-uuid")
        self.assertEqual(resp.status_code, 422)

    # =========================================================================
    # D. STATUS TRANSITIONS
    # =========================================================================

    def test_status_transitions_and_idempotency(self) -> None:
        """Active <-> Inactive transitions and repeated status updates are idempotent."""
        org = self._create_organization("Status Org")
        user, _ = self._create_owner(org, "status-owner@example.com")
        dept = self._create_department(org, "Logistics", status=DepartmentStatus.ACTIVE)
        self.db.commit()

        self._authenticate(user)

        # 1. Active -> Inactive
        resp1 = self.client.patch(
            f"/organizations/{org.id}/departments/{dept.id}/status",
            json={"status": "inactive"},
        )
        self.assertEqual(resp1.status_code, 200)
        self.assertEqual(resp1.json()["department"]["status"], "inactive")
        self.assertIn("now inactive", resp1.json()["message"])

        # 2. Repeated Inactive -> Inactive (idempotent)
        resp2 = self.client.patch(
            f"/organizations/{org.id}/departments/{dept.id}/status",
            json={"status": "inactive"},
        )
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.json()["department"]["status"], "inactive")
        self.assertIn("already inactive", resp2.json()["message"])

        # 3. Inactive -> Active
        resp3 = self.client.patch(
            f"/organizations/{org.id}/departments/{dept.id}/status",
            json={"status": "active"},
        )
        self.assertEqual(resp3.status_code, 200)
        self.assertEqual(resp3.json()["department"]["status"], "active")
        self.assertIn("now active", resp3.json()["message"])

        # 4. Repeated Active -> Active (idempotent)
        resp4 = self.client.patch(
            f"/organizations/{org.id}/departments/{dept.id}/status",
            json={"status": "active"},
        )
        self.assertEqual(resp4.status_code, 200)
        self.assertEqual(resp4.json()["department"]["status"], "active")
        self.assertIn("already active", resp4.json()["message"])

    def test_inactive_department_business_rules(self) -> None:
        """Inactive departments remain readable, reject new member assignments,
        and preserve existing memberships.
        """
        org = self._create_organization("Inactive Rules Org")
        owner, _ = self._create_owner(org, "inact-rules-owner@example.com")
        member1_user = self._create_user("existing-dept-member@example.com")
        mem1 = self._create_membership(member1_user, org, role_name="member")
        member2_user = self._create_user("new-candidate@example.com")
        mem2 = self._create_membership(member2_user, org, role_name="member")

        dept = self._create_department(org, "Procurement", status=DepartmentStatus.ACTIVE)
        self._create_department_membership(dept, mem1)
        self.db.commit()

        self._authenticate(owner)

        # Deactivate department
        resp = self.client.patch(
            f"/organizations/{org.id}/departments/{dept.id}/status",
            json={"status": "inactive"},
        )
        self.assertEqual(resp.status_code, 200)

        # Inactive department remains readable:
        # a) GET department detail
        resp_get = self.client.get(f"/organizations/{org.id}/departments/{dept.id}")
        self.assertEqual(resp_get.status_code, 200)
        self.assertEqual(resp_get.json()["status"], "inactive")
        self.assertEqual(resp_get.json()["member_count"], 1)

        # b) List departments includes it
        resp_list = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(resp_list.status_code, 200)
        dept_ids = [d["id"] for d in resp_list.json()["departments"]]
        self.assertIn(str(dept.id), dept_ids)

        # c) List members returns existing member
        resp_mems = self.client.get(f"/organizations/{org.id}/departments/{dept.id}/members")
        self.assertEqual(resp_mems.status_code, 200)
        self.assertEqual(len(resp_mems.json()["members"]), 1)
        self.assertEqual(resp_mems.json()["members"][0]["email"], "existing-dept-member@example.com")

        # Inactive department rejects NEW member assignments with 409 Conflict
        resp_add = self.client.post(
            f"/organizations/{org.id}/departments/{dept.id}/members",
            json={"organization_membership_id": str(mem2.id)},
        )
        self.assertEqual(resp_add.status_code, 409)
        self.assertIn("inactive", resp_add.json()["detail"].lower())

    # =========================================================================
    # E. DEPARTMENT MEMBERSHIP
    # =========================================================================

    def test_department_membership_lifecycle(self) -> None:
        """Assign member, verify rich details, reject duplicates, and remove member."""
        org = self._create_organization("Membership Org")
        owner, _ = self._create_owner(org, "membership-owner@example.com")
        member_user = self._create_user("worker@example.com")
        mem = self._create_membership(member_user, org, role_name="member")
        dept = self._create_department(org, "Hardware")
        self.db.commit()

        self._authenticate(owner)

        # 1. List members is initially empty
        resp_empty = self.client.get(f"/organizations/{org.id}/departments/{dept.id}/members")
        self.assertEqual(resp_empty.status_code, 200)
        self.assertEqual(resp_empty.json()["members"], [])

        # 2. Add member
        resp_add = self.client.post(
            f"/organizations/{org.id}/departments/{dept.id}/members",
            json={"organization_membership_id": str(mem.id)},
        )
        self.assertEqual(resp_add.status_code, 201)
        self.assertEqual(resp_add.json()["department"]["member_count"], 1)

        # 3. List members returns detailed record
        resp_list = self.client.get(f"/organizations/{org.id}/departments/{dept.id}/members")
        self.assertEqual(resp_list.status_code, 200)
        members = resp_list.json()["members"]
        self.assertEqual(len(members), 1)
        member_record = members[0]
        self.assertEqual(member_record["membership_id"], str(mem.id))
        self.assertEqual(member_record["user_id"], str(member_user.id))
        self.assertEqual(member_record["email"], "worker@example.com")
        self.assertEqual(member_record["role_name"], "member")
        self.assertTrue(member_record["role_is_system"])
        self.assertEqual(member_record["membership_status"], "active")

        # 4. Duplicate assignment rejected with 409 Conflict
        resp_dup = self.client.post(
            f"/organizations/{org.id}/departments/{dept.id}/members",
            json={"organization_membership_id": str(mem.id)},
        )
        self.assertEqual(resp_dup.status_code, 409)
        self.assertIn("already assigned", resp_dup.json()["detail"].lower())

        # 5. Remove member
        resp_del = self.client.delete(
            f"/organizations/{org.id}/departments/{dept.id}/members/{mem.id}"
        )
        self.assertEqual(resp_del.status_code, 204)

        # 6. Verify removed from department
        resp_after = self.client.get(f"/organizations/{org.id}/departments/{dept.id}/members")
        self.assertEqual(resp_after.status_code, 200)
        self.assertEqual(resp_after.json()["members"], [])

        # 7. Removing nonexistent association returns 404
        resp_del_again = self.client.delete(
            f"/organizations/{org.id}/departments/{dept.id}/members/{mem.id}"
        )
        self.assertEqual(resp_del_again.status_code, 404)

    def test_removing_department_membership_preserves_organization_membership(self) -> None:
        """Removing a user from a department must NOT alter their organization membership,
        role, or status.
        """
        org = self._create_organization("Preserve Org")
        owner, _ = self._create_owner(org, "preserve-owner@example.com")
        member_user = self._create_user("preserved-user@example.com")
        mem = self._create_membership(member_user, org, role_name="member")
        dept = self._create_department(org, "Cloud Architecture")
        self._create_department_membership(dept, mem)
        self.db.commit()

        self._authenticate(owner)

        resp = self.client.delete(
            f"/organizations/{org.id}/departments/{dept.id}/members/{mem.id}"
        )
        self.assertEqual(resp.status_code, 204)

        # Verify department membership row is deleted
        dm = self._reload_department_membership(dept.id, mem.id)
        self.assertIsNone(dm)

        # Verify organization membership remains ACTIVE with original role and status
        reloaded_mem = self._reload_membership(mem.id)
        self.assertIsNotNone(reloaded_mem)
        self.assertEqual(reloaded_mem.status, OrganizationMembershipStatus.ACTIVE)
        self.assertEqual(reloaded_mem.organization_role_id, mem.organization_role_id)
        self.assertEqual(reloaded_mem.user_id, member_user.id)
        self.assertEqual(reloaded_mem.organization_id, org.id)

    def test_database_integrity_and_rollback(self) -> None:
        """Unique constraint violations trigger transaction rollback cleanly."""
        org = self._create_organization("Constraint Org")
        user, _ = self._create_owner(org, "constraint-owner@example.com")
        dept = self._create_department(org, "Original")
        self.db.commit()

        # Direct duplicate department name in same org triggers IntegrityError
        db = TestSessionLocal()
        try:
            dup = Department(organization_id=org.id, name="Original")
            db.add(dup)
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()
        finally:
            db.close()

        # Database session remains healthy and usable after rollback
        self._authenticate(user)
        resp = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(resp.status_code, 200)


if __name__ == "__main__":
    unittest.main()
