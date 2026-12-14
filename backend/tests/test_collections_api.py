"""Comprehensive API tests for the Collections module (Module 6).

Verifies:
- Authentication & RBAC permission enforcement (collections.view, collections.manage, system & custom roles)
- Inactive user, suspended membership, inactive/suspended organization rejection
- Multi-tenancy isolation across organizations (isolation of list, get, patch, delete)
- Rejection of cross-tenant owner and department references
- CRUD operations, input validation, max lengths, forbidden extras, and error handling
- Partial update semantics (empty patch rejection, unsetting department, reassigning owner)
- Status (active/archived) and visibility (private/internal/public) validation
- Safe deletion
"""

import unittest
import uuid

from sqlalchemy import select, text

from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.department import Department, DepartmentStatus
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


class CollectionsApiTests(OrganizationApiTestCase):
    """Collection endpoints test suite exercising HTTP API and database behavior."""

    def _clear_test_data(self) -> None:
        """Wipe collection and department tables before memberships and organizations."""
        db = TestSessionLocal()
        try:
            db.execute(text("DELETE FROM documents"))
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

    def _create_collection(
        self,
        organization: Organization,
        owner: User,
        name: str = "Standard Operating Procedures",
        description: str | None = "Core SOPs",
        department: Department | None = None,
        tags: list[str] | None = None,
        status: CollectionStatus = CollectionStatus.ACTIVE,
        visibility: CollectionVisibility = CollectionVisibility.INTERNAL,
    ) -> Collection:
        collection = Collection(
            organization_id=organization.id,
            owner_id=owner.id,
            name=name,
            description=description,
            department_id=department.id if department else None,
            tags=tags or [],
            status=status,
            visibility=visibility,
        )
        self.db.add(collection)
        self.db.flush()
        return collection

    def _reload_collection(self, collection_id: uuid.UUID) -> Collection | None:
        db = TestSessionLocal()
        try:
            return db.get(Collection, collection_id)
        finally:
            db.close()

    # =========================================================================
    # A. Authentication & RBAC Authorization
    # =========================================================================

    def test_unauthenticated_request_rejected(self) -> None:
        org = self._create_organization("Unauth Org")
        self.db.commit()

        # No cookie sent
        res = self.client.get(f"/organizations/{org.id}/collections")
        self.assertEqual(res.status_code, 401)

    def test_owner_can_list_and_manage_collections(self) -> None:
        org = self._create_organization("Owner Coll Org")
        user, _ = self._create_owner(org, "owner-coll@example.com")
        self._authenticate(user)

        # Create
        create_res = self.client.post(
            f"/organizations/{org.id}/collections",
            json={"name": "Owner Collection", "description": "Created by owner"},
        )
        self.assertEqual(create_res.status_code, 201)
        data = create_res.json()["collection"]
        coll_id = data["id"]
        self.assertEqual(data["name"], "Owner Collection")
        self.assertEqual(data["owner"]["email"], "owner-coll@example.com")

        # List
        list_res = self.client.get(f"/organizations/{org.id}/collections")
        self.assertEqual(list_res.status_code, 200)
        self.assertEqual(len(list_res.json()["collections"]), 1)

        # Patch
        patch_res = self.client.patch(
            f"/organizations/{org.id}/collections/{coll_id}",
            json={"name": "Updated Owner Collection"},
        )
        self.assertEqual(patch_res.status_code, 200)

        # Delete
        del_res = self.client.delete(f"/organizations/{org.id}/collections/{coll_id}")
        self.assertEqual(del_res.status_code, 204)

    def test_admin_can_list_and_manage_collections(self) -> None:
        org = self._create_organization("Admin Coll Org")
        user = self._create_user("admin-coll@example.com")
        self._create_membership(user, org, role_name="admin")
        self.db.commit()
        self._authenticate(user)

        create_res = self.client.post(
            f"/organizations/{org.id}/collections",
            json={"name": "Admin Shelf"},
        )
        self.assertEqual(create_res.status_code, 201)
        coll_id = create_res.json()["collection"]["id"]

        del_res = self.client.delete(f"/organizations/{org.id}/collections/{coll_id}")
        self.assertEqual(del_res.status_code, 204)

    def test_member_can_view_but_cannot_manage(self) -> None:
        org = self._create_organization("Member Coll Org")
        owner, _ = self._create_owner(org, "org-owner@example.com")
        member = self._create_user("member-coll@example.com")
        self._create_membership(member, org, role_name="member")
        coll = self._create_collection(org, owner, name="Member Visible Shelf")
        self.db.commit()

        self._authenticate(member)

        # Can list
        list_res = self.client.get(f"/organizations/{org.id}/collections")
        self.assertEqual(list_res.status_code, 200)
        self.assertEqual(len(list_res.json()["collections"]), 1)

        # Can retrieve
        get_res = self.client.get(f"/organizations/{org.id}/collections/{coll.id}")
        self.assertEqual(get_res.status_code, 200)

        # Cannot create
        create_res = self.client.post(
            f"/organizations/{org.id}/collections",
            json={"name": "Member Should Fail"},
        )
        self.assertEqual(create_res.status_code, 403)

        # Cannot patch
        patch_res = self.client.patch(
            f"/organizations/{org.id}/collections/{coll.id}",
            json={"name": "Member Patch Fail"},
        )
        self.assertEqual(patch_res.status_code, 403)

        # Cannot delete
        del_res = self.client.delete(f"/organizations/{org.id}/collections/{coll.id}")
        self.assertEqual(del_res.status_code, 403)

    def test_viewer_can_view_but_cannot_manage(self) -> None:
        org = self._create_organization("Viewer Coll Org")
        owner, _ = self._create_owner(org, "viewer-test-owner@example.com")
        viewer = self._create_user("viewer-coll@example.com")
        self._create_membership(viewer, org, role_name="viewer")
        coll = self._create_collection(org, owner, name="Viewer Visible Shelf")
        self.db.commit()

        self._authenticate(viewer)

        # Can list and retrieve
        self.assertEqual(
            self.client.get(f"/organizations/{org.id}/collections").status_code, 200
        )
        self.assertEqual(
            self.client.get(f"/organizations/{org.id}/collections/{coll.id}").status_code,
            200,
        )

        # Cannot mutate
        self.assertEqual(
            self.client.post(
                f"/organizations/{org.id}/collections", json={"name": "Fail"}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                f"/organizations/{org.id}/collections/{coll.id}",
                json={"name": "Fail"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(
                f"/organizations/{org.id}/collections/{coll.id}"
            ).status_code,
            403,
        )

    def test_custom_role_with_view_only(self) -> None:
        org = self._create_organization("Custom Coll Reader Org")
        self._create_owner(org, "custom-reader-owner@example.com")
        user = self._create_user("custom-coll-reader@example.com")
        role = self._create_custom_role(org, "Knowledge Reader", ["collections.view"])
        self._create_membership(
            user,
            org,
            role_name=role.name,
            legacy_role=OrganizationMembershipRole.MEMBER,
        )
        # Point the membership to the custom role
        mem = self.db.query(OrganizationMembership).filter_by(user_id=user.id).one()
        mem.organization_role_id = role.id
        coll = self._create_collection(org, user, name="Custom Reader Shelf")
        self.db.commit()

        self._authenticate(user)
        self.assertEqual(
            self.client.get(f"/organizations/{org.id}/collections").status_code, 200
        )
        self.assertEqual(
            self.client.post(
                f"/organizations/{org.id}/collections", json={"name": "Fail"}
            ).status_code,
            403,
        )

    def test_custom_role_with_manage(self) -> None:
        org = self._create_organization("Custom Coll Mgr Org")
        self._create_owner(org, "custom-mgr-owner@example.com")
        user = self._create_user("custom-coll-mgr@example.com")
        role = self._create_custom_role(
            org,
            "Knowledge Manager",
            ["collections.view", "collections.manage"],
        )
        self._create_membership(
            user,
            org,
            role_name=role.name,
            legacy_role=OrganizationMembershipRole.MEMBER,
        )
        mem = self.db.query(OrganizationMembership).filter_by(user_id=user.id).one()
        mem.organization_role_id = role.id
        self.db.commit()

        self._authenticate(user)
        create_res = self.client.post(
            f"/organizations/{org.id}/collections",
            json={"name": "Custom Manager Shelf"},
        )
        self.assertEqual(create_res.status_code, 201)

    def test_inactive_user_rejected(self) -> None:
        org = self._create_organization("Inactive User Coll Org")
        user = self._create_user("inactive-coll-user@example.com", user_status=UserStatus.INACTIVE)
        self._create_membership(user, org, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        res = self.client.get(f"/organizations/{org.id}/collections")
        self.assertIn(res.status_code, (401, 403))

    def test_suspended_membership_rejected(self) -> None:
        org = self._create_organization("Suspended Member Coll Org")
        user = self._create_user("suspended-coll-user@example.com")
        self._create_membership(
            user,
            org,
            role_name="owner",
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        self.db.commit()
        self._authenticate(user)

        res = self.client.get(f"/organizations/{org.id}/collections")
        self.assertEqual(res.status_code, 403)

    def test_inactive_organization_rejected(self) -> None:
        org = self._create_organization(
            "Inactive Coll Org", organization_status=OrganizationStatus.INACTIVE
        )
        user, _ = self._create_owner(org, "inactive-coll-org-user@example.com")
        self.db.commit()
        self._authenticate(user)

        res = self.client.get(f"/organizations/{org.id}/collections")
        self.assertEqual(res.status_code, 403)

    # =========================================================================
    # B. Multi-Tenancy & Tenant Boundary
    # =========================================================================

    def test_cannot_list_collections_of_another_organization(self) -> None:
        org_a = self._create_organization("Org A")
        user_a, _ = self._create_owner(org_a, "user-org-a@example.com")

        org_b = self._create_organization("Org B")
        user_b, _ = self._create_owner(org_b, "user-org-b@example.com")
        self._create_collection(org_b, user_b, name="Org B Shelf")
        self.db.commit()

        # User A authenticated, tries to access Org B
        self._authenticate(user_a)
        res = self.client.get(f"/organizations/{org_b.id}/collections")
        self.assertEqual(res.status_code, 403)

    def test_cannot_get_collection_of_another_organization(self) -> None:
        org_a = self._create_organization("Org A Get")
        user_a, _ = self._create_owner(org_a, "user-a-get@example.com")

        org_b = self._create_organization("Org B Get")
        user_b, _ = self._create_owner(org_b, "user-b-get@example.com")
        coll_b = self._create_collection(org_b, user_b, name="Org B Secret")
        self.db.commit()

        self._authenticate(user_a)
        # Even if passing Org A's URL with Org B's collection_id
        res = self.client.get(f"/organizations/{org_a.id}/collections/{coll_b.id}")
        self.assertEqual(res.status_code, 404)

    def test_cannot_patch_collection_of_another_organization(self) -> None:
        org_a = self._create_organization("Org A Patch")
        user_a, _ = self._create_owner(org_a, "user-a-patch@example.com")

        org_b = self._create_organization("Org B Patch")
        user_b, _ = self._create_owner(org_b, "user-b-patch@example.com")
        coll_b = self._create_collection(org_b, user_b, name="Org B Shelf")
        self.db.commit()

        self._authenticate(user_a)
        res = self.client.patch(
            f"/organizations/{org_a.id}/collections/{coll_b.id}",
            json={"name": "Hijacked"},
        )
        self.assertEqual(res.status_code, 404)

    def test_cannot_delete_collection_of_another_organization(self) -> None:
        org_a = self._create_organization("Org A Del")
        user_a, _ = self._create_owner(org_a, "user-a-del@example.com")

        org_b = self._create_organization("Org B Del")
        user_b, _ = self._create_owner(org_b, "user-b-del@example.com")
        coll_b = self._create_collection(org_b, user_b, name="Org B Shelf")
        self.db.commit()

        self._authenticate(user_a)
        res = self.client.delete(f"/organizations/{org_a.id}/collections/{coll_b.id}")
        self.assertEqual(res.status_code, 404)

    def test_cross_tenant_owner_rejected(self) -> None:
        org_a = self._create_organization("Org A Owner Test")
        user_a, _ = self._create_owner(org_a, "user-a-owner-test@example.com")

        org_b = self._create_organization("Org B Foreign")
        user_b, _ = self._create_owner(org_b, "user-b-foreign@example.com")
        self.db.commit()

        self._authenticate(user_a)
        # Attempt to create collection in Org A with user_b as owner
        res = self.client.post(
            f"/organizations/{org_a.id}/collections",
            json={
                "name": "Invalid Owner Shelf",
                "owner_id": str(user_b.id),
            },
        )
        self.assertEqual(res.status_code, 422)
        self.assertIn("active member", res.json()["detail"].lower())

    def test_cross_tenant_department_rejected(self) -> None:
        org_a = self._create_organization("Org A Dept Test")
        user_a, _ = self._create_owner(org_a, "user-a-dept-test@example.com")

        org_b = self._create_organization("Org B Dept Test")
        user_b, _ = self._create_owner(org_b, "user-b-dept-test@example.com")
        dept_b = self._create_department(org_b, name="Foreign Dept")
        self.db.commit()

        self._authenticate(user_a)
        # Attempt to create collection in Org A referencing dept_b from Org B
        res = self.client.post(
            f"/organizations/{org_a.id}/collections",
            json={
                "name": "Invalid Dept Shelf",
                "department_id": str(dept_b.id),
            },
        )
        self.assertEqual(res.status_code, 422)
        self.assertIn("department not found", res.json()["detail"].lower())

    # =========================================================================
    # C. CRUD Operations & Lifecycle
    # =========================================================================

    def test_create_collection_with_all_fields(self) -> None:
        org = self._create_organization("Full Create Org")
        user, _ = self._create_owner(org, "coll-full-create@example.com")
        dept = self._create_department(org, name="Applied Research")
        self.db.commit()

        self._authenticate(user)
        res = self.client.post(
            f"/organizations/{org.id}/collections",
            json={
                "name": "AI Research Papers",
                "description": "Foundational literature and summaries.",
                "owner_id": str(user.id),
                "department_id": str(dept.id),
                "tags": ["ai", "research", "machine-learning"],
                "status": "active",
                "visibility": "internal",
            },
        )
        self.assertEqual(res.status_code, 201)
        data = res.json()["collection"]
        self.assertEqual(data["name"], "AI Research Papers")
        self.assertEqual(data["description"], "Foundational literature and summaries.")
        self.assertEqual(data["owner"]["id"], str(user.id))
        self.assertEqual(data["department"]["id"], str(dept.id))
        self.assertEqual(data["department"]["name"], "Applied Research")
        self.assertEqual(data["tags"], ["ai", "research", "machine-learning"])
        self.assertEqual(data["status"], "active")
        self.assertEqual(data["visibility"], "internal")

        # Verify DB
        reloaded = self._reload_collection(uuid.UUID(data["id"]))
        self.assertIsNotNone(reloaded)
        self.assertEqual(reloaded.name, "AI Research Papers")

    def test_list_collections_ordered_alphabetically(self) -> None:
        org = self._create_organization("List Order Org")
        user, _ = self._create_owner(org, "coll-list-order@example.com")
        self._create_collection(org, user, name="Zeta Collection")
        self._create_collection(org, user, name="Alpha Collection")
        self._create_collection(org, user, name="Gamma Collection")
        self.db.commit()

        self._authenticate(user)
        res = self.client.get(f"/organizations/{org.id}/collections")
        self.assertEqual(res.status_code, 200)
        names = [c["name"] for c in res.json()["collections"]]
        self.assertEqual(names, ["Alpha Collection", "Gamma Collection", "Zeta Collection"])

    def test_get_collection_by_id(self) -> None:
        org = self._create_organization("Get ID Org")
        user, _ = self._create_owner(org, "coll-get-id@example.com")
        coll = self._create_collection(
            org, user, name="Fetch Me", description="Target description", tags=["tag1", "tag2"]
        )
        self.db.commit()

        self._authenticate(user)
        res = self.client.get(f"/organizations/{org.id}/collections/{coll.id}")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["id"], str(coll.id))
        self.assertEqual(data["name"], "Fetch Me")
        self.assertEqual(data["description"], "Target description")
        self.assertEqual(data["tags"], ["tag1", "tag2"])
        self.assertEqual(data["owner"]["email"], "coll-get-id@example.com")

    def test_patch_collection_partial_updates(self) -> None:
        org = self._create_organization("Patch Coll Org")
        user1, _ = self._create_owner(org, "coll-patch1@example.com")
        user2 = self._create_user("coll-patch2@example.com")
        self._create_membership(user2, org, role_name="admin")
        dept = self._create_department(org, name="Legal")
        coll = self._create_collection(
            org, user1, name="Original Name", description="Original Desc", department=dept
        )
        self.db.commit()

        self._authenticate(user1)

        # 1. Update name and tags
        res1 = self.client.patch(
            f"/organizations/{org.id}/collections/{coll.id}",
            json={"name": "Renamed Collection", "tags": ["updated", "tags"]},
        )
        self.assertEqual(res1.status_code, 200)
        self.assertEqual(res1.json()["collection"]["name"], "Renamed Collection")
        self.assertEqual(res1.json()["collection"]["tags"], ["updated", "tags"])

        # 2. Reassign owner
        res2 = self.client.patch(
            f"/organizations/{org.id}/collections/{coll.id}",
            json={"owner_id": str(user2.id)},
        )
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.json()["collection"]["owner"]["id"], str(user2.id))

        # 3. Unset department
        res3 = self.client.patch(
            f"/organizations/{org.id}/collections/{coll.id}",
            json={"department_id": None},
        )
        self.assertEqual(res3.status_code, 200)
        self.assertIsNone(res3.json()["collection"]["department"])

        # 4. Update status and visibility
        res4 = self.client.patch(
            f"/organizations/{org.id}/collections/{coll.id}",
            json={"status": "archived", "visibility": "private"},
        )
        self.assertEqual(res4.status_code, 200)
        self.assertEqual(res4.json()["collection"]["status"], "archived")
        self.assertEqual(res4.json()["collection"]["visibility"], "private")

    def test_delete_collection(self) -> None:
        org = self._create_organization("Delete Coll Org")
        user, _ = self._create_owner(org, "coll-delete@example.com")
        coll = self._create_collection(org, user, name="Doomed Shelf")
        self.db.commit()

        self._authenticate(user)
        del_res = self.client.delete(f"/organizations/{org.id}/collections/{coll.id}")
        self.assertEqual(del_res.status_code, 204)

        # Re-querying should return 404
        get_res = self.client.get(f"/organizations/{org.id}/collections/{coll.id}")
        self.assertEqual(get_res.status_code, 404)
        self.assertIsNone(self._reload_collection(coll.id))

    # =========================================================================
    # D. Validation, Error Handling & Constraints
    # =========================================================================

    def test_duplicate_name_in_same_organization_rejected(self) -> None:
        org = self._create_organization("Dup Name Coll Org")
        user, _ = self._create_owner(org, "dup-name-coll@example.com")
        self._create_collection(org, user, name="Duplicate Name")
        self.db.commit()

        self._authenticate(user)
        # Attempt to create with duplicate name
        res = self.client.post(
            f"/organizations/{org.id}/collections",
            json={"name": "Duplicate Name"},
        )
        self.assertEqual(res.status_code, 409)

    def test_same_name_in_different_organizations_allowed(self) -> None:
        org_a = self._create_organization("Org Same A")
        user_a, _ = self._create_owner(org_a, "same-name-a@example.com")
        self._create_collection(org_a, user_a, name="Company Standards")

        org_b = self._create_organization("Org Same B")
        user_b, _ = self._create_owner(org_b, "same-name-b@example.com")
        self.db.commit()

        self._authenticate(user_b)
        res = self.client.post(
            f"/organizations/{org_b.id}/collections",
            json={"name": "Company Standards"},
        )
        self.assertEqual(res.status_code, 201)

    def test_empty_and_whitespace_name_rejected(self) -> None:
        org = self._create_organization("Empty Name Coll Org")
        user, _ = self._create_owner(org, "empty-name-coll@example.com")

        self._authenticate(user)
        res1 = self.client.post(
            f"/organizations/{org.id}/collections",
            json={"name": ""},
        )
        self.assertEqual(res1.status_code, 422)

        res2 = self.client.post(
            f"/organizations/{org.id}/collections",
            json={"name": "   "},
        )
        self.assertEqual(res2.status_code, 422)

    def test_name_exceeding_max_length_rejected(self) -> None:
        org = self._create_organization("Max Name Coll Org")
        user, _ = self._create_owner(org, "max-name-coll@example.com")

        self._authenticate(user)
        res = self.client.post(
            f"/organizations/{org.id}/collections",
            json={"name": "X" * 256},
        )
        self.assertEqual(res.status_code, 422)

    def test_description_exceeding_max_length_rejected(self) -> None:
        org = self._create_organization("Max Desc Coll Org")
        user, _ = self._create_owner(org, "max-desc-coll@example.com")

        self._authenticate(user)
        res = self.client.post(
            f"/organizations/{org.id}/collections",
            json={"name": "Valid Name", "description": "D" * 2001},
        )
        self.assertEqual(res.status_code, 422)

    def test_empty_patch_rejected(self) -> None:
        org = self._create_organization("Empty Patch Coll Org")
        user, _ = self._create_owner(org, "empty-patch-coll@example.com")
        coll = self._create_collection(org, user, name="Valid Shelf")
        self.db.commit()

        self._authenticate(user)
        res = self.client.patch(
            f"/organizations/{org.id}/collections/{coll.id}",
            json={},
        )
        self.assertEqual(res.status_code, 422)

    def test_null_name_patch_rejected(self) -> None:
        org = self._create_organization("Null Name Coll Org")
        user, _ = self._create_owner(org, "null-name-coll@example.com")
        coll = self._create_collection(org, user, name="Valid Shelf")
        self.db.commit()

        self._authenticate(user)
        res = self.client.patch(
            f"/organizations/{org.id}/collections/{coll.id}",
            json={"name": None},
        )
        self.assertEqual(res.status_code, 422)

    def test_null_owner_patch_rejected(self) -> None:
        org = self._create_organization("Null Owner Coll Org")
        user, _ = self._create_owner(org, "null-owner-coll@example.com")
        coll = self._create_collection(org, user, name="Valid Shelf")
        self.db.commit()

        self._authenticate(user)
        res = self.client.patch(
            f"/organizations/{org.id}/collections/{coll.id}",
            json={"owner_id": None},
        )
        self.assertEqual(res.status_code, 422)

    def test_invalid_status_rejected(self) -> None:
        org = self._create_organization("Bad Status Coll Org")
        user, _ = self._create_owner(org, "bad-status-coll@example.com")

        self._authenticate(user)
        res = self.client.post(
            f"/organizations/{org.id}/collections",
            json={"name": "Bad Status", "status": "unknown_status"},
        )
        self.assertEqual(res.status_code, 422)

    def test_invalid_visibility_rejected(self) -> None:
        org = self._create_organization("Bad Vis Coll Org")
        user, _ = self._create_owner(org, "bad-vis-coll@example.com")

        self._authenticate(user)
        res = self.client.post(
            f"/organizations/{org.id}/collections",
            json={"name": "Bad Vis", "visibility": "cosmic"},
        )
        self.assertEqual(res.status_code, 422)

    def test_forbidden_extra_fields_rejected(self) -> None:
        org = self._create_organization("Extra Fields Coll Org")
        user, _ = self._create_owner(org, "extra-fields-coll@example.com")

        self._authenticate(user)
        res = self.client.post(
            f"/organizations/{org.id}/collections",
            json={"name": "Valid Shelf", "malicious_field": "injected"},
        )
        self.assertEqual(res.status_code, 422)

    def test_invalid_uuid_in_path_rejected(self) -> None:
        org = self._create_organization("Bad UUID Coll Org")
        user, _ = self._create_owner(org, "bad-uuid-coll@example.com")

        self._authenticate(user)
        res = self.client.get(f"/organizations/{org.id}/collections/not-a-valid-uuid")
        self.assertEqual(res.status_code, 422)


if __name__ == "__main__":
    unittest.main()
