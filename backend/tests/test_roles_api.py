"""Tests for the organization roles and permissions API.

These tests exercise the real HTTP surface through the FastAPI test client, so
every assertion covers authentication, tenancy, membership status, the
organization-scoped role, and the permission check in one pass.

Test data setup seeds the permission catalogue from
`app.core.permission_catalogue`, the same source of truth the application uses,
so the suite does not depend on whether a particular seed migration has been
applied to the test database.

Test database safety
--------------------
`clevercrest_test` is the only database these tests touch. `setUpClass` refuses
to run if the connection resolves to any other database, so a misconfigured
environment can never truncate `clevercrest_dev`.
"""

import unittest
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.permission_catalogue import (
    PERMISSION_CATALOGUE,
    SYSTEM_ROLE_NAMES,
    SYSTEM_ROLE_PERMISSION_NAMES,
)
from app.core.security import create_access_token
from app.db.session import get_db
from app.main import app
from app.models.organization import Organization, OrganizationStatus
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole
from app.models.permission import Permission
from app.models.role_permission import RolePermission
from app.models.user import User, UserStatus


TEST_DATABASE_NAME = "clevercrest_test"


def create_test_engine():
    database_url = URL.create(
        drivername="postgresql+psycopg",
        username=settings.db_user,
        password=settings.db_password,
        host=settings.db_host,
        port=settings.db_port,
        database=TEST_DATABASE_NAME,
    )

    return create_engine(
        database_url,
        pool_pre_ping=True,
    )


test_engine = create_test_engine()
TestSessionLocal = sessionmaker(
    bind=test_engine,
    autoflush=False,
    autocommit=False,
)


def override_get_db():
    db = TestSessionLocal()

    try:
        yield db
    finally:
        db.close()


def ensure_permission_catalogue(db: Session) -> dict[str, Permission]:
    """Insert any missing catalogue permission and return name -> Permission.

    Idempotent, so repeated test setup never produces duplicate rows.
    """
    existing = {
        permission.name: permission
        for permission in db.query(Permission).all()
    }

    for name, description in PERMISSION_CATALOGUE:
        if name in existing:
            continue

        permission = Permission(name=name, description=description)
        db.add(permission)
        db.flush()
        existing[name] = permission

    db.commit()

    return existing


class RolesApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        with test_engine.connect() as connection:
            database_name = connection.execute(
                text("SELECT current_database()")
            ).scalar_one()

        if database_name != TEST_DATABASE_NAME:
            raise RuntimeError(
                f"Safety check failed: expected {TEST_DATABASE_NAME!r}, "
                f"but connected to {database_name!r}."
            )

        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.close()

    def setUp(self) -> None:
        self.db = TestSessionLocal()
        self._clear_test_data()
        self.permissions = ensure_permission_catalogue(self.db)

        app.dependency_overrides = {
            get_db: override_get_db,
        }
        self.client.cookies.clear()

    def tearDown(self) -> None:
        app.dependency_overrides.clear()

        try:
            self.db.rollback()
        finally:
            self.db.close()

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------

    def _clear_test_data(self) -> None:
        self.db.execute(text("DELETE FROM email_verification_tokens"))
        self.db.execute(text("DELETE FROM password_reset_tokens"))
        self.db.execute(text("DELETE FROM organization_invitations"))
        self.db.execute(text("DELETE FROM organization_memberships"))
        self.db.execute(text("DELETE FROM users"))
        self.db.execute(text("DELETE FROM organizations"))
        self.db.commit()

    def _create_user(
        self,
        email: str,
        user_status: UserStatus = UserStatus.ACTIVE,
    ) -> User:
        user = User(
            email=email,
            password_hash="test-password-hash",
            first_name="Test",
            last_name="User",
            is_email_verified=True,
            status=user_status,
        )
        self.db.add(user)
        self.db.flush()
        return user

    def _create_organization(
        self,
        name: str,
        organization_status: OrganizationStatus = OrganizationStatus.ACTIVE,
    ) -> Organization:
        organization = Organization(
            name=name,
            slug=f"{name.lower().replace(' ', '-')}-{uuid.uuid4().hex[:6]}",
            description="Organization description",
            settings={},
            status=organization_status,
        )
        self.db.add(organization)
        self.db.flush()
        return organization

    def _create_system_role(
        self,
        organization: Organization,
        role_name: str,
        permission_names: list[str] | None = None,
    ) -> OrganizationRole:
        """Create a system role and map the seeded permissions onto it."""
        if permission_names is None:
            permission_names = list(SYSTEM_ROLE_PERMISSION_NAMES[role_name])

        role = OrganizationRole(
            organization_id=organization.id,
            name=role_name,
            is_system=True,
        )
        self.db.add(role)
        self.db.flush()

        self._set_role_permissions(role, permission_names)

        return role

    def _role_permission(self, role: OrganizationRole, permission: Permission):
        return RolePermission(role_id=role.id, permission_id=permission.id)

    def _set_role_permissions(
        self,
        role: OrganizationRole,
        permission_names: list[str],
    ) -> None:
        """Replace a role's permission mappings with exactly `permission_names`."""
        for mapping in self.db.query(RolePermission).filter_by(
            role_id=role.id
        ).all():
            self.db.delete(mapping)
        self.db.flush()

        for permission_name in permission_names:
            permission = self.db.query(Permission).filter_by(
                name=permission_name
            ).one()
            self.db.add(self._role_permission(role, permission))

        self.db.flush()

    def _ensure_system_role(
        self,
        organization: Organization,
        role_name: str,
        permission_names: list[str] | None = None,
    ) -> OrganizationRole:
        """Return the organization's system role, creating it if necessary.

        When `permission_names` is given the role's mappings are replaced, so a
        test can express "this role deliberately holds only these permissions".
        """
        role = self.db.query(OrganizationRole).filter_by(
            organization_id=organization.id,
            name=role_name,
        ).one_or_none()

        if role is None:
            return self._create_system_role(
                organization,
                role_name,
                permission_names,
            )

        if permission_names is not None:
            self._set_role_permissions(role, permission_names)

        return role

    def _create_all_system_roles(self, organization: Organization) -> None:
        """Create the four seeded system roles with their permission mappings.

        Mirrors what registration does, so listing and authorization tests see
        the same role set a real organization has.
        """
        for role_name in SYSTEM_ROLE_NAMES:
            self._ensure_system_role(organization, role_name)

    def _create_membership(
        self,
        user: User,
        organization: Organization,
        role_name: str = "member",
        membership_status: OrganizationMembershipStatus = (
            OrganizationMembershipStatus.ACTIVE
        ),
        legacy_role: OrganizationMembershipRole = OrganizationMembershipRole.MEMBER,
        permission_names: list[str] | None = None,
    ) -> OrganizationMembership:
        self._create_all_system_roles(organization)

        role = self._ensure_system_role(
            organization,
            role_name,
            permission_names,
        )

        membership = OrganizationMembership(
            user_id=user.id,
            organization_id=organization.id,
            status=membership_status,
            role=legacy_role,
            organization_role_id=role.id,
        )
        self.db.add(membership)
        self.db.flush()
        return membership

    def _create_custom_role(
        self,
        organization: Organization,
        name: str,
        permission_names: list[str] | None = None,
    ) -> OrganizationRole:
        role = OrganizationRole(
            organization_id=organization.id,
            name=name,
            description=f"{name} description",
            is_system=False,
        )
        self.db.add(role)
        self.db.flush()

        for permission_name in permission_names or []:
            permission = self.db.query(Permission).filter_by(
                name=permission_name
            ).one()
            self.db.add(self._role_permission(role, permission))

        self.db.flush()
        return role

    def _authenticate(self, user: User) -> None:
        self.client.cookies.clear()
        self.client.cookies.set(
            settings.auth_cookie_name,
            create_access_token(user.id),
        )

    def _permission_ids(self, *names: str) -> list[str]:
        return [str(self.permissions[name].id) for name in names]

    def _get_role_directly(self, role_id) -> OrganizationRole | None:
        db = TestSessionLocal()

        try:
            return db.get(OrganizationRole, role_id)
        finally:
            db.close()

    # ------------------------------------------------------------------
    # role listing
    # ------------------------------------------------------------------

    def test_roles_view_allows_owner_to_list_roles(self) -> None:
        user = self._create_user("owner-list@example.com")
        organization = self._create_organization("List Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/roles")

        self.assertEqual(response.status_code, 200)
        names = {role["name"] for role in response.json()["roles"]}
        self.assertEqual(names, set(SYSTEM_ROLE_NAMES))

    def test_roles_view_denies_member_without_roles_view(self) -> None:
        user = self._create_user("member-list@example.com")
        organization = self._create_organization("Member List Org")
        self._create_membership(user, organization, role_name="member")
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/roles")

        self.assertEqual(response.status_code, 403)

    def test_roles_view_denies_viewer(self) -> None:
        user = self._create_user("viewer-list@example.com")
        organization = self._create_organization("Viewer List Org")
        self._create_membership(user, organization, role_name="viewer")
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/roles")

        self.assertEqual(response.status_code, 403)

    def test_roles_view_denies_unauthenticated_caller(self) -> None:
        organization = self._create_organization("Unauth List Org")
        self.db.commit()

        response = self.client.get(f"/organizations/{organization.id}/roles")

        self.assertEqual(response.status_code, 401)

    def test_roles_view_denies_non_member_of_requested_organization(self) -> None:
        user = self._create_user("outsider-list@example.com")
        own_organization = self._create_organization("Own Org")
        other_organization = self._create_organization("Other Org")
        self._create_membership(user, own_organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{other_organization.id}/roles")

        self.assertEqual(response.status_code, 403)

    def test_role_list_only_returns_roles_of_requested_organization(self) -> None:
        user = self._create_user("scoped-list@example.com")
        organization_a = self._create_organization("Scoped A")
        organization_b = self._create_organization("Scoped B")
        self._create_membership(user, organization_a, role_name="owner")
        self._create_custom_role(organization_a, "A Reviewer")
        self._create_custom_role(organization_b, "B Reviewer")
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization_a.id}/roles")

        self.assertEqual(response.status_code, 200)
        names = {role["name"] for role in response.json()["roles"]}
        self.assertIn("A Reviewer", names)
        self.assertNotIn("B Reviewer", names)

    # ------------------------------------------------------------------
    # role creation
    # ------------------------------------------------------------------

    def test_roles_manage_allows_owner_to_create_custom_role(self) -> None:
        user = self._create_user("owner-create@example.com")
        organization = self._create_organization("Create Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        response = self.client.post(
            f"/organizations/{organization.id}/roles",
            json={
                "name": "Reviewer",
                "description": "Reviews documents",
                "permissions": self._permission_ids(
                    "documents.view",
                    "documents.review",
                ),
            },
        )

        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["role"]["name"], "Reviewer")
        self.assertFalse(body["role"]["is_system"])
        self.assertEqual(
            {permission["name"] for permission in body["role"]["permissions"]},
            {"documents.view", "documents.review"},
        )

    def test_default_admin_cannot_create_custom_role_without_roles_manage(self) -> None:
        user = self._create_user("admin-create@example.com")
        organization = self._create_organization("Admin Create Org")
        self._create_membership(user, organization, role_name="admin")
        self.db.commit()
        self._authenticate(user)

        response = self.client.post(
            f"/organizations/{organization.id}/roles",
            json={"name": "Trainer"},
        )

        self.assertEqual(response.status_code, 403)

    def test_admin_with_roles_manage_can_create_custom_role(self) -> None:
        user = self._create_user("admin-manage@example.com")
        organization = self._create_organization("Admin Manage Org")
        self._create_membership(user, organization, role_name="admin")

        admin_role = self.db.query(OrganizationRole).filter_by(
            organization_id=organization.id,
            name="admin",
        ).one()
        from app.models.permission import Permission
        from app.models.role_permission import RolePermission
        manage_perm = self.db.query(Permission).filter_by(name="roles.manage").one()
        self.db.add(RolePermission(role_id=admin_role.id, permission_id=manage_perm.id))
        self.db.commit()
        self._authenticate(user)

        response = self.client.post(
            f"/organizations/{organization.id}/roles",
            json={"name": "Trainer"},
        )

        self.assertEqual(response.status_code, 201)

    def test_role_creation_denied_for_member(self) -> None:
        user = self._create_user("member-create@example.com")
        organization = self._create_organization("Member Create Org")
        self._create_membership(user, organization, role_name="member")
        self.db.commit()
        self._authenticate(user)

        response = self.client.post(
            f"/organizations/{organization.id}/roles",
            json={"name": "Reviewer"},
        )

        self.assertEqual(response.status_code, 403)

    def test_role_creation_denied_for_viewer(self) -> None:
        user = self._create_user("viewer-create@example.com")
        organization = self._create_organization("Viewer Create Org")
        self._create_membership(user, organization, role_name="viewer")
        self.db.commit()
        self._authenticate(user)

        response = self.client.post(
            f"/organizations/{organization.id}/roles",
            json={"name": "Reviewer"},
        )

        self.assertEqual(response.status_code, 403)

    def test_role_creation_rejects_duplicate_name_in_same_organization(self) -> None:
        user = self._create_user("owner-duplicate@example.com")
        organization = self._create_organization("Duplicate Org")
        self._create_membership(user, organization, role_name="owner")
        self._create_custom_role(organization, "Reviewer")
        self.db.commit()
        self._authenticate(user)

        response = self.client.post(
            f"/organizations/{organization.id}/roles",
            json={"name": "Reviewer"},
        )

        self.assertEqual(response.status_code, 409)

    def test_same_role_name_is_allowed_in_a_different_organization(self) -> None:
        user = self._create_user("owner-crossname@example.com")
        organization_a = self._create_organization("Cross A")
        organization_b = self._create_organization("Cross B")
        self._create_membership(user, organization_a, role_name="owner")
        self._create_membership(user, organization_b, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        first = self.client.post(
            f"/organizations/{organization_a.id}/roles",
            json={"name": "Reviewer"},
        )
        second = self.client.post(
            f"/organizations/{organization_b.id}/roles",
            json={"name": "Reviewer"},
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertNotEqual(
            first.json()["role"]["id"],
            second.json()["role"]["id"],
        )

    def test_role_creation_rejects_unknown_permission(self) -> None:
        user = self._create_user("owner-badperm@example.com")
        organization = self._create_organization("Bad Permission Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        response = self.client.post(
            f"/organizations/{organization.id}/roles",
            json={
                "name": "Reviewer",
                "permissions": [str(uuid.uuid4())],
            },
        )

        self.assertEqual(response.status_code, 422)
        role = self.db.query(OrganizationRole).filter_by(
            organization_id=organization.id,
            name="Reviewer",
        ).one_or_none()
        self.assertIsNone(role, "No role may be created when a permission is unknown.")

    def test_role_creation_rejects_permission_name_instead_of_id(self) -> None:
        user = self._create_user("owner-nameperm@example.com")
        organization = self._create_organization("Name Permission Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        response = self.client.post(
            f"/organizations/{organization.id}/roles",
            json={"name": "Reviewer", "permissions": ["documents.view"]},
        )

        self.assertEqual(response.status_code, 422)

    def test_role_creation_rejects_client_supplied_is_system(self) -> None:
        user = self._create_user("owner-issystem@example.com")
        organization = self._create_organization("Is System Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        response = self.client.post(
            f"/organizations/{organization.id}/roles",
            json={"name": "Reviewer", "is_system": True},
        )

        self.assertEqual(response.status_code, 422)
        role = self.db.query(OrganizationRole).filter_by(
            organization_id=organization.id,
            name="Reviewer",
        ).one_or_none()
        self.assertIsNone(role)

    def test_role_creation_rejects_reserved_system_role_name(self) -> None:
        user = self._create_user("owner-reserved@example.com")
        organization = self._create_organization("Reserved Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        response = self.client.post(
            f"/organizations/{organization.id}/roles",
            json={"name": "admin"},
        )

        self.assertEqual(response.status_code, 409)

    def test_role_creation_rolls_back_when_permission_assignment_fails(self) -> None:
        user = self._create_user("owner-rollback@example.com")
        organization = self._create_organization("Rollback Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        response = self.client.post(
            f"/organizations/{organization.id}/roles",
            json={
                "name": "Half Created",
                "permissions": [
                    str(self.permissions["documents.view"].id),
                    str(uuid.uuid4()),
                ],
            },
        )

        self.assertEqual(response.status_code, 422)
        self.db.expire_all()
        role = self.db.query(OrganizationRole).filter_by(
            organization_id=organization.id,
            name="Half Created",
        ).one_or_none()
        self.assertIsNone(role, "Role must not survive a failed creation.")

    def test_role_creation_rejects_empty_name(self) -> None:
        user = self._create_user("owner-emptyname@example.com")
        organization = self._create_organization("Empty Name Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        response = self.client.post(
            f"/organizations/{organization.id}/roles",
            json={"name": ""},
        )

        self.assertEqual(response.status_code, 422)

    def test_role_creation_denied_across_organizations(self) -> None:
        user = self._create_user("owner-crosscreate@example.com")
        own_organization = self._create_organization("Cross Create Own")
        other_organization = self._create_organization("Cross Create Other")
        self._create_membership(user, own_organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        response = self.client.post(
            f"/organizations/{other_organization.id}/roles",
            json={"name": "Reviewer"},
        )

        self.assertEqual(response.status_code, 403)

    # ------------------------------------------------------------------
    # role read
    # ------------------------------------------------------------------

    def test_role_read_returns_role_with_permissions(self) -> None:
        user = self._create_user("owner-read@example.com")
        organization = self._create_organization("Read Org")
        self._create_membership(user, organization, role_name="owner")
        role = self._create_custom_role(
            organization,
            "Reviewer",
            ["documents.view", "documents.review"],
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(
            f"/organizations/{organization.id}/roles/{role.id}"
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["name"], "Reviewer")
        self.assertFalse(body["is_system"])
        self.assertEqual(
            {permission["name"] for permission in body["permissions"]},
            {"documents.view", "documents.review"},
        )

    def test_role_read_denied_across_organizations(self) -> None:
        user_a = self._create_user("read-a@example.com")
        organization_a = self._create_organization("Read A")
        self._create_membership(user_a, organization_a, role_name="owner")

        user_b = self._create_user("read-b@example.com")
        organization_b = self._create_organization("Read B")
        self._create_membership(user_b, organization_b, role_name="owner")

        secret_role = self._create_custom_role(organization_b, "B Reviewer")
        self.db.commit()
        self._authenticate(user_a)

        response = self.client.get(
            f"/organizations/{organization_a.id}/roles/{secret_role.id}"
        )

        self.assertEqual(response.status_code, 404)

    def test_role_read_returns_404_for_unknown_role(self) -> None:
        user = self._create_user("owner-unknown@example.com")
        organization = self._create_organization("Unknown Role Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(
            f"/organizations/{organization.id}/roles/{uuid.uuid4()}"
        )

        self.assertEqual(response.status_code, 404)

    def test_role_read_denied_for_viewer(self) -> None:
        user = self._create_user("viewer-read@example.com")
        organization = self._create_organization("Viewer Read Org")
        self._create_membership(user, organization, role_name="viewer")
        role = self._create_custom_role(organization, "Reviewer")
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(
            f"/organizations/{organization.id}/roles/{role.id}"
        )

        self.assertEqual(response.status_code, 403)

    # ------------------------------------------------------------------
    # role update
    # ------------------------------------------------------------------

    def test_role_update_changes_name(self) -> None:
        user = self._create_user("owner-updatename@example.com")
        organization = self._create_organization("Update Name Org")
        self._create_membership(user, organization, role_name="owner")
        role = self._create_custom_role(organization, "Reviewer")
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/roles/{role.id}",
            json={"name": "Senior Reviewer"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["role"]["name"], "Senior Reviewer")

    def test_role_update_changes_description(self) -> None:
        user = self._create_user("owner-updatedesc@example.com")
        organization = self._create_organization("Update Desc Org")
        self._create_membership(user, organization, role_name="owner")
        role = self._create_custom_role(organization, "Reviewer")
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/roles/{role.id}",
            json={"description": "Reviews and approves documents"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["role"]["description"],
            "Reviews and approves documents",
        )

    def test_role_update_replaces_permission_set(self) -> None:
        user = self._create_user("owner-updateperm@example.com")
        organization = self._create_organization("Update Perm Org")
        self._create_membership(user, organization, role_name="owner")
        role = self._create_custom_role(
            organization,
            "Reviewer",
            ["documents.view", "documents.review"],
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/roles/{role.id}",
            json={
                "permissions": self._permission_ids(
                    "documents.view",
                    "documents.approve",
                )
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {permission["name"] for permission in response.json()["role"]["permissions"]},
            {"documents.view", "documents.approve"},
        )

    def test_role_update_can_clear_permission_set(self) -> None:
        user = self._create_user("owner-clearperm@example.com")
        organization = self._create_organization("Clear Perm Org")
        self._create_membership(user, organization, role_name="owner")
        role = self._create_custom_role(
            organization,
            "Reviewer",
            ["documents.view"],
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/roles/{role.id}",
            json={"permissions": []},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["role"]["permissions"], [])

    def test_role_update_rejects_duplicate_name(self) -> None:
        user = self._create_user("owner-updatedup@example.com")
        organization = self._create_organization("Update Dup Org")
        self._create_membership(user, organization, role_name="owner")
        self._create_custom_role(organization, "Reviewer")
        self._create_custom_role(organization, "Trainer")
        self.db.commit()
        self._authenticate(user)

        trainer = self.db.query(OrganizationRole).filter_by(
            organization_id=organization.id,
            name="Trainer",
        ).one()
        response = self.client.patch(
            f"/organizations/{organization.id}/roles/{trainer.id}",
            json={"name": "Reviewer"},
        )

        self.assertEqual(response.status_code, 409)

    def test_role_update_allows_renaming_to_its_own_name(self) -> None:
        user = self._create_user("owner-samename@example.com")
        organization = self._create_organization("Same Name Org")
        self._create_membership(user, organization, role_name="owner")
        role = self._create_custom_role(organization, "Reviewer")
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/roles/{role.id}",
            json={"name": "Reviewer"},
        )

        self.assertEqual(response.status_code, 200)

    def test_role_update_rejects_unknown_permission(self) -> None:
        user = self._create_user("owner-updatebadperm@example.com")
        organization = self._create_organization("Update Bad Perm Org")
        self._create_membership(user, organization, role_name="owner")
        role = self._create_custom_role(organization, "Reviewer")
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/roles/{role.id}",
            json={"permissions": [str(uuid.uuid4())]},
        )

        self.assertEqual(response.status_code, 422)

    def test_role_update_rejects_empty_body(self) -> None:
        user = self._create_user("owner-emptybody@example.com")
        organization = self._create_organization("Empty Body Org")
        self._create_membership(user, organization, role_name="owner")
        role = self._create_custom_role(organization, "Reviewer")
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/roles/{role.id}",
            json={},
        )

        self.assertEqual(response.status_code, 400)

    def test_role_update_protects_system_role(self) -> None:
        user = self._create_user("owner-systemrole@example.com")
        organization = self._create_organization("System Role Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        system_role = self.db.query(OrganizationRole).filter_by(
            organization_id=organization.id,
            name="member",
        ).one()

        response = self.client.patch(
            f"/organizations/{organization.id}/roles/{system_role.id}",
            json={"name": "Renamed Member"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertIn("System roles", response.json()["detail"])

    def test_role_update_protects_owner_role(self) -> None:
        user = self._create_user("owner-ownerperm@example.com")
        organization = self._create_organization("Owner Perm Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        owner_role = self.db.query(OrganizationRole).filter_by(
            organization_id=organization.id,
            name="owner",
        ).one()

        response = self.client.patch(
            f"/organizations/{organization.id}/roles/{owner_role.id}",
            json={"permissions": self._permission_ids("documents.view")},
        )

        self.assertEqual(response.status_code, 403)
        self.assertIn("owner role cannot be modified", response.json()["detail"])

    def test_admin_cannot_customize_predefined_system_roles(self) -> None:
        owner = self._create_user("owner-admincust@example.com")
        admin = self._create_user("admin-admincust@example.com")
        organization = self._create_organization("Admin Cust Org")
        self._create_membership(owner, organization, role_name="owner")
        self._create_membership(admin, organization, role_name="admin")

        # Grant roles.manage to admin for testing boundary
        admin_role = self.db.query(OrganizationRole).filter_by(
            organization_id=organization.id,
            name="admin",
        ).one()
        self.db.commit()

        # Ensure admin has roles.manage
        from app.models.permission import Permission
        from app.models.role_permission import RolePermission
        manage_perm = self.db.query(Permission).filter_by(name="roles.manage").one()
        existing = self.db.query(RolePermission).filter_by(
            role_id=admin_role.id, permission_id=manage_perm.id
        ).first()
        if not existing:
            self.db.add(RolePermission(role_id=admin_role.id, permission_id=manage_perm.id))
            self.db.commit()

        self._authenticate(admin)

        member_role = self.db.query(OrganizationRole).filter_by(
            organization_id=organization.id,
            name="member",
        ).one()

        response = self.client.patch(
            f"/organizations/{organization.id}/roles/{member_role.id}",
            json={"permissions": self._permission_ids("documents.view")},
        )

        self.assertEqual(response.status_code, 403)
        self.assertIn("Only an organization owner can customize predefined roles", response.json()["detail"])

    def test_owner_can_customize_predefined_role_permissions(self) -> None:
        user = self._create_user("owner-customizesys@example.com")
        organization = self._create_organization("Customize Sys Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        member_role = self.db.query(OrganizationRole).filter_by(
            organization_id=organization.id,
            name="member",
        ).one()

        response = self.client.patch(
            f"/organizations/{organization.id}/roles/{member_role.id}",
            json={"permissions": self._permission_ids("documents.view", "documents.upload")},
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["role"]["name"], "member")
        self.assertTrue(data["role"]["is_customized"])
        self.assertEqual(data["role"]["permission_count"], 2)

    def test_role_update_rejects_client_supplied_is_system(self) -> None:
        user = self._create_user("owner-updateissystem@example.com")
        organization = self._create_organization("Update Is System Org")
        self._create_membership(user, organization, role_name="owner")
        role = self._create_custom_role(organization, "Reviewer")
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/roles/{role.id}",
            json={"is_system": True},
        )

        self.assertEqual(response.status_code, 422)

    def test_role_update_denied_for_member(self) -> None:
        user = self._create_user("member-update@example.com")
        organization = self._create_organization("Member Update Org")
        self._create_membership(user, organization, role_name="member")
        role = self._create_custom_role(organization, "Reviewer")
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/roles/{role.id}",
            json={"name": "Hijacked"},
        )

        self.assertEqual(response.status_code, 403)

    def test_role_update_denied_across_organizations(self) -> None:
        user_a = self._create_user("update-a@example.com")
        organization_a = self._create_organization("Update A")
        self._create_membership(user_a, organization_a, role_name="owner")

        user_b = self._create_user("update-b@example.com")
        organization_b = self._create_organization("Update B")
        self._create_membership(user_b, organization_b, role_name="owner")

        role_b = self._create_custom_role(organization_b, "B Reviewer")
        self.db.commit()
        self._authenticate(user_a)

        response = self.client.patch(
            f"/organizations/{organization_a.id}/roles/{role_b.id}",
            json={"name": "Hijacked"},
        )

        self.assertEqual(response.status_code, 404)
        self.assertIsNotNone(self._get_role_directly(role_b.id))

    # ------------------------------------------------------------------
    # role deletion
    # ------------------------------------------------------------------

    def test_role_delete_removes_unused_custom_role(self) -> None:
        user = self._create_user("owner-delete@example.com")
        organization = self._create_organization("Delete Org")
        self._create_membership(user, organization, role_name="owner")
        role = self._create_custom_role(organization, "Reviewer")
        role_id = role.id
        self.db.commit()
        self._authenticate(user)

        response = self.client.delete(
            f"/organizations/{organization.id}/roles/{role_id}"
        )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self._get_role_directly(role_id))

    def test_role_delete_denied_for_system_role(self) -> None:
        user = self._create_user("owner-delsystem@example.com")
        organization = self._create_organization("Delete System Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        system_role = self.db.query(OrganizationRole).filter_by(
            organization_id=organization.id,
            name="owner",
        ).one()

        response = self.client.delete(
            f"/organizations/{organization.id}/roles/{system_role.id}"
        )

        self.assertEqual(response.status_code, 403)
        self.assertIsNotNone(self._get_role_directly(system_role.id))

    def test_role_delete_conflicts_when_role_is_assigned_to_member(self) -> None:
        user = self._create_user("owner-delinuse@example.com")
        organization = self._create_organization("Delete In Use Org")
        self._create_membership(user, organization, role_name="owner")

        assignee = self._create_user("assignee@example.com")
        assigned_role = self._create_custom_role(
            organization,
            "Reviewer",
            ["documents.review"],
        )
        membership = OrganizationMembership(
            user_id=assignee.id,
            organization_id=organization.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=assigned_role.id,
        )
        self.db.add(membership)
        self.db.commit()
        self._authenticate(user)

        response = self.client.delete(
            f"/organizations/{organization.id}/roles/{assigned_role.id}"
        )

        self.assertEqual(response.status_code, 409)
        self.assertIsNotNone(self._get_role_directly(assigned_role.id))

        # The membership must survive the refused deletion.
        db = TestSessionLocal()
        try:
            surviving_membership = db.scalar(
                text(
                    "SELECT count(*) FROM organization_memberships "
                    "WHERE organization_role_id = :role_id"
                ),
                {"role_id": assigned_role.id},
            )
        finally:
            db.close()

        self.assertEqual(surviving_membership, 1)

    def test_role_delete_denied_for_member(self) -> None:
        user = self._create_user("member-delete@example.com")
        organization = self._create_organization("Member Delete Org")
        self._create_membership(user, organization, role_name="member")
        role = self._create_custom_role(organization, "Reviewer")
        role_id = role.id
        self.db.commit()
        self._authenticate(user)

        response = self.client.delete(
            f"/organizations/{organization.id}/roles/{role_id}"
        )

        self.assertEqual(response.status_code, 403)
        self.assertIsNotNone(self._get_role_directly(role_id))

    def test_role_delete_denied_across_organizations(self) -> None:
        user_a = self._create_user("delete-a@example.com")
        organization_a = self._create_organization("Delete A")
        self._create_membership(user_a, organization_a, role_name="owner")

        user_b = self._create_user("delete-b@example.com")
        organization_b = self._create_organization("Delete B")
        self._create_membership(user_b, organization_b, role_name="owner")

        role_b = self._create_custom_role(organization_b, "B Reviewer")
        self.db.commit()
        self._authenticate(user_a)

        response = self.client.delete(
            f"/organizations/{organization_a.id}/roles/{role_b.id}"
        )

        self.assertEqual(response.status_code, 404)
        self.assertIsNotNone(self._get_role_directly(role_b.id))

    # ------------------------------------------------------------------
    # permission catalogue
    # ------------------------------------------------------------------

    def test_permission_catalogue_returns_seeded_permissions(self) -> None:
        user = self._create_user("owner-perms@example.com")
        organization = self._create_organization("Permissions Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/permissions")

        self.assertEqual(response.status_code, 200)
        names = {permission["name"] for permission in response.json()["permissions"]}
        self.assertEqual(names, {name for name, _ in PERMISSION_CATALOGUE})

    def test_permission_catalogue_is_not_organization_owned(self) -> None:
        user = self._create_user("owner-globalperms@example.com")
        organization_a = self._create_organization("Global Perms A")
        organization_b = self._create_organization("Global Perms B")
        self._create_membership(user, organization_a, role_name="owner")
        self._create_membership(user, organization_b, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        first = self.client.get(f"/organizations/{organization_a.id}/permissions")
        second = self.client.get(f"/organizations/{organization_b.id}/permissions")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(
            first.json()["permissions"],
            second.json()["permissions"],
        )

    def test_permission_catalogue_denied_for_viewer(self) -> None:
        user = self._create_user("viewer-perms@example.com")
        organization = self._create_organization("Viewer Perms Org")
        self._create_membership(user, organization, role_name="viewer")
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/permissions")

        self.assertEqual(response.status_code, 403)

    def test_permission_catalogue_denied_unauthenticated(self) -> None:
        organization = self._create_organization("Unauth Perms Org")
        self.db.commit()

        response = self.client.get(f"/organizations/{organization.id}/permissions")

        self.assertEqual(response.status_code, 401)

    def test_cannot_invent_permission_through_role_payload(self) -> None:
        user = self._create_user("owner-invent@example.com")
        organization = self._create_organization("Invent Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        response = self.client.post(
            f"/organizations/{organization.id}/roles",
            json={
                "name": "Inventor",
                "permissions": ["documents.publish_everything"],
            },
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(
            self.db.query(Permission).filter_by(
                name="documents.publish_everything"
            ).count(),
            0,
        )

    # ------------------------------------------------------------------
    # custom role authorization end to end
    # ------------------------------------------------------------------

    def test_custom_role_permission_authorizes_a_request(self) -> None:
        user = self._create_user("custom-authorized@example.com")
        organization = self._create_organization("Custom Authorized Org")

        custom_role = self._create_custom_role(
            organization,
            "Reviewer",
            ["roles.view"],
        )
        membership = OrganizationMembership(
            user_id=user.id,
            organization_id=organization.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=custom_role.id,
        )
        self.db.add(membership)
        self.db.flush()
        self.db.commit()
        self._authenticate(user)

        # The custom role holds roles.view, so reading roles and the
        # permission catalogue are both allowed.
        allowed = self.client.get(f"/organizations/{organization.id}/roles")
        self.assertEqual(allowed.status_code, 200)

        allowed_catalogue = self.client.get(
            f"/organizations/{organization.id}/permissions"
        )
        self.assertEqual(allowed_catalogue.status_code, 200)

        # It does not hold roles.manage, so writing is refused.
        denied = self.client.post(
            f"/organizations/{organization.id}/roles",
            json={"name": "Should Not Exist"},
        )
        self.assertEqual(denied.status_code, 403)

    def test_custom_role_without_permission_is_denied(self) -> None:
        user = self._create_user("custom-denied@example.com")
        organization = self._create_organization("Custom Denied Org")

        custom_role = self._create_custom_role(organization, "Observer", [])
        membership = OrganizationMembership(
            user_id=user.id,
            organization_id=organization.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.MEMBER,
            organization_role_id=custom_role.id,
        )
        self.db.add(membership)
        self.db.flush()
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/roles")

        self.assertEqual(response.status_code, 403)

    def test_permission_granted_by_a_custom_role_can_manage_roles(self) -> None:
        user = self._create_user("custom-manager@example.com")
        organization = self._create_organization("Custom Manager Org")

        custom_role = self._create_custom_role(
            organization,
            "Role Steward",
            ["roles.view", "roles.manage"],
        )
        membership = OrganizationMembership(
            user_id=user.id,
            organization_id=organization.id,
            status=OrganizationMembershipStatus.ACTIVE,
            role=OrganizationMembershipRole.VIEWER,
            organization_role_id=custom_role.id,
        )
        self.db.add(membership)
        self.db.flush()
        self.db.commit()
        self._authenticate(user)

        response = self.client.post(
            f"/organizations/{organization.id}/roles",
            json={"name": "Created By Custom Role"},
        )

        self.assertEqual(response.status_code, 201)

    def test_permission_check_ignores_the_legacy_membership_enum(self) -> None:
        """The legacy enum must not grant or deny access on its own.

        A viewer-legacy membership holding a custom role with `roles.manage`
        must be allowed, and an owner-legacy membership whose role lacks the
        permission must be denied.
        """
        allowed_user = self._create_user("legacy-allowed@example.com")
        allowed_organization = self._create_organization("Legacy Allowed Org")
        allowed_role = self._create_custom_role(
            allowed_organization,
            "Role Steward",
            ["roles.view", "roles.manage"],
        )
        self.db.add(
            OrganizationMembership(
                user_id=allowed_user.id,
                organization_id=allowed_organization.id,
                status=OrganizationMembershipStatus.ACTIVE,
                role=OrganizationMembershipRole.VIEWER,
                organization_role_id=allowed_role.id,
            )
        )

        denied_user = self._create_user("legacy-denied@example.com")
        denied_organization = self._create_organization("Legacy Denied Org")
        self._create_membership(
            denied_user,
            denied_organization,
            role_name="owner",
            legacy_role=OrganizationMembershipRole.OWNER,
            permission_names=["organization.view"],
        )

        self.db.commit()

        self._authenticate(allowed_user)
        allowed = self.client.get(
            f"/organizations/{allowed_organization.id}/roles"
        )
        self.assertEqual(allowed.status_code, 200)

        self._authenticate(denied_user)
        denied = self.client.get(f"/organizations/{denied_organization.id}/roles")
        self.assertEqual(denied.status_code, 403)

    # ------------------------------------------------------------------
    # membership and organization status boundaries
    # ------------------------------------------------------------------

    def test_suspended_membership_cannot_manage_roles(self) -> None:
        user = self._create_user("suspended-roles@example.com")
        organization = self._create_organization("Suspended Roles Org")
        self._create_membership(
            user,
            organization,
            role_name="owner",
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/roles")

        self.assertEqual(response.status_code, 403)

    def test_removed_membership_cannot_manage_roles(self) -> None:
        user = self._create_user("removed-roles@example.com")
        organization = self._create_organization("Removed Roles Org")
        self._create_membership(
            user,
            organization,
            role_name="owner",
            membership_status=OrganizationMembershipStatus.REMOVED,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/roles")

        self.assertEqual(response.status_code, 403)

    def test_inactive_organization_cannot_manage_roles(self) -> None:
        user = self._create_user("inactive-org-roles@example.com")
        organization = self._create_organization(
            "Inactive Roles Org",
            organization_status=OrganizationStatus.INACTIVE,
        )
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/roles")

        self.assertEqual(response.status_code, 403)

    def test_suspended_organization_cannot_manage_roles(self) -> None:
        user = self._create_user("suspended-org-roles@example.com")
        organization = self._create_organization(
            "Suspended Roles Org",
            organization_status=OrganizationStatus.SUSPENDED,
        )
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/roles")

        self.assertEqual(response.status_code, 403)

    def test_suspended_user_cannot_manage_roles(self) -> None:
        user = self._create_user("suspended-user-roles@example.com")
        organization = self._create_organization("Suspended User Org")
        self._create_membership(user, organization, role_name="owner")
        self.db.commit()
        self._authenticate(user)

        self.db.query(User).filter_by(id=user.id).one().status = (
            UserStatus.SUSPENDED
        )
        self.db.commit()

        response = self.client.get(f"/organizations/{organization.id}/roles")

        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()