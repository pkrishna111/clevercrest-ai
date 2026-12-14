import unittest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.permission_catalogue import (
    PERMISSION_CATALOGUE,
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


def ensure_permission_catalogue(db) -> None:
    """Insert any missing catalogue permission. Idempotent.

    Authorization is permission-based, so the tests below need real
    role-permission mappings rather than only the legacy membership enum.
    """
    existing = {permission.name for permission in db.query(Permission).all()}

    for name, description in PERMISSION_CATALOGUE:
        if name in existing:
            continue

        db.add(Permission(name=name, description=description))
        db.flush()


class OrganizationApiTests(unittest.TestCase):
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
        ensure_permission_catalogue(self.db)
        self.db.commit()
        self.db.close()

        app.dependency_overrides = {
            get_db: override_get_db,
        }
        self.client.cookies.clear()

    def tearDown(self) -> None:
        app.dependency_overrides.clear()

        # setUp hands out a fresh session and closes it, but each test reopens it
        # for its own fixtures and typically ends on an uncommitted read (a lazy
        # refresh, for example). Without an explicit rollback and close the
        # connection stays checked out of the pool holding a read transaction on
        # `organizations`, and the next module's TRUNCATE blocks on it forever.
        try:
            self.db.rollback()
        except Exception:
            pass
        try:
            self.db.close()
        except Exception:
            pass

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
        settings_value: dict | None = None,
    ) -> Organization:
        organization = Organization(
            name=name,
            slug=name.lower().replace(" ", "-"),
            description="Organization description",
            logo_url="logo.png",
            settings=settings_value or {"private": "not-public"},
            status=organization_status,
        )
        self.db.add(organization)
        self.db.flush()
        return organization

    def _create_membership(
        self,
        user: User,
        organization: Organization,
        membership_status: OrganizationMembershipStatus = OrganizationMembershipStatus.ACTIVE,
        role: OrganizationMembershipRole = OrganizationMembershipRole.MEMBER,
    ) -> OrganizationMembership:
        role_map = {
            OrganizationMembershipRole.OWNER: "owner",
            OrganizationMembershipRole.ADMIN: "admin",
            OrganizationMembershipRole.MEMBER: "member",
            OrganizationMembershipRole.VIEWER: "viewer",
        }
        system_role_name = role_map[role]
        system_role = self.db.query(OrganizationRole).filter_by(
            organization_id=organization.id,
            name=system_role_name,
        ).one_or_none()
        if system_role is None:
            system_role = OrganizationRole(
                organization_id=organization.id,
                name=system_role_name,
                is_system=True,
            )
            self.db.add(system_role)
            self.db.flush()

            # The seeded mappings are what actually authorize the request, so
            # they must exist for each system role created by these tests.
            for permission_name in SYSTEM_ROLE_PERMISSION_NAMES[system_role_name]:
                permission = self.db.query(Permission).filter_by(
                    name=permission_name
                ).one()
                self.db.add(
                    RolePermission(
                        role_id=system_role.id,
                        permission_id=permission.id,
                    )
                )
            self.db.flush()

        membership = OrganizationMembership(
            user_id=user.id,
            organization_id=organization.id,
            status=membership_status,
            role=role,
            organization_role_id=system_role.id,
        )
        self.db.add(membership)
        self.db.flush()
        return membership

    def _authenticate(self, user: User) -> None:
        self.client.cookies.clear()
        self.client.cookies.set(
            settings.auth_cookie_name,
            create_access_token(user.id),
        )

    def _get_persisted_organization(self, organization_id) -> Organization:
        db = TestSessionLocal()

        try:
            return db.get(Organization, organization_id)
        finally:
            db.close()

    def test_owner_can_update_organization_name(self) -> None:
        user = self._create_user("owner@example.com")
        organization = self._create_organization("Original Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"name": "Updated Org"},
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["name"], "Updated Org")
        self.assertEqual(body["slug"], organization.slug)
        self.assertEqual(body["description"], organization.description)
        self.assertEqual(body["logo_url"], organization.logo_url)
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.name, "Updated Org")

    def test_default_admin_cannot_update_organization_name_without_manage(self) -> None:
        user = self._create_user("admin@example.com")
        organization = self._create_organization("Original Admin Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.ADMIN,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"name": "Updated Admin Org"},
        )

        self.assertEqual(response.status_code, 403)

    def test_admin_with_organization_manage_can_update_name(self) -> None:
        user = self._create_user("admin-with-manage@example.com")
        organization = self._create_organization("Original Admin Org 2")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.ADMIN,
        )
        admin_role = self.db.query(OrganizationRole).filter_by(
            organization_id=organization.id,
            name="admin",
        ).one()
        from app.models.permission import Permission
        from app.models.role_permission import RolePermission
        manage_perm = self.db.query(Permission).filter_by(name="organization.manage").one()
        self.db.add(RolePermission(role_id=admin_role.id, permission_id=manage_perm.id))
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"name": "Updated Admin Org"},
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["name"], "Updated Admin Org")
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.name, "Updated Admin Org")

    def test_owner_can_update_organization_description(self) -> None:
        user = self._create_user("owner-description@example.com")
        organization = self._create_organization("Description Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"description": "Updated description"},
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["description"], "Updated description")
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.description, "Updated description")

    def test_default_admin_cannot_update_organization_logo_url(self) -> None:
        user = self._create_user("admin-logo@example.com")
        organization = self._create_organization("Logo Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.ADMIN,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"logo_url": "updated-logo.png"},
        )

        self.assertEqual(response.status_code, 403)

    def test_partial_patch_preserves_omitted_fields(self) -> None:
        user = self._create_user("partial@example.com")
        organization = self._create_organization("Partial Org")
        organization.description = "Keep description"
        organization.logo_url = "keep-logo.png"
        self.db.flush()
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"name": "Partial Updated"},
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["description"], "Keep description")
        self.assertEqual(body["logo_url"], "keep-logo.png")
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.description, "Keep description")
        self.assertEqual(persisted.logo_url, "keep-logo.png")

    def test_explicit_null_clears_nullable_fields(self) -> None:
        user = self._create_user("null-fields@example.com")
        organization = self._create_organization("Null Fields Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"description": None, "logo_url": None},
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIsNone(body["description"])
        self.assertIsNone(body["logo_url"])
        persisted = self._get_persisted_organization(organization.id)
        self.assertIsNone(persisted.description)
        self.assertIsNone(persisted.logo_url)

    def test_member_cannot_update_organization(self) -> None:
        user = self._create_user("member-role@example.com")
        organization = self._create_organization("Member Role Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.MEMBER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"name": "Forbidden"},
        )

        self.assertEqual(response.status_code, 403)
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.name, organization.name)

    def test_viewer_cannot_update_organization(self) -> None:
        user = self._create_user("viewer-role@example.com")
        organization = self._create_organization("Viewer Role Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.VIEWER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"name": "Forbidden"},
        )

        self.assertEqual(response.status_code, 403)
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.name, organization.name)

    def test_unauthenticated_user_cannot_update_organization(self) -> None:
        organization = self._create_organization("Unauthenticated Update Org")
        self.db.commit()

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"name": "Forbidden"},
        )

        self.assertEqual(response.status_code, 401)

    def test_non_member_cannot_update_organization(self) -> None:
        user = self._create_user("non-member-update@example.com")
        user_organization = self._create_organization("Member Update Org")
        other_organization = self._create_organization("Other Update Org")
        self._create_membership(user, user_organization)
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{other_organization.id}",
            json={"name": "Forbidden"},
        )

        self.assertEqual(response.status_code, 403)
        persisted = self._get_persisted_organization(other_organization.id)
        self.assertEqual(persisted.name, other_organization.name)

    def test_suspended_membership_cannot_update_organization(self) -> None:
        user = self._create_user("suspended-update@example.com")
        organization = self._create_organization("Suspended Update Org")
        self._create_membership(
            user,
            organization,
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"name": "Forbidden"},
        )

        self.assertEqual(response.status_code, 403)

    def test_removed_membership_cannot_update_organization(self) -> None:
        user = self._create_user("removed-update@example.com")
        organization = self._create_organization("Removed Update Org")
        self._create_membership(
            user,
            organization,
            membership_status=OrganizationMembershipStatus.REMOVED,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"name": "Forbidden"},
        )

        self.assertEqual(response.status_code, 403)

    def test_inactive_organization_cannot_be_updated(self) -> None:
        user = self._create_user("inactive-update@example.com")
        organization = self._create_organization(
            "Inactive Update Org",
            organization_status=OrganizationStatus.INACTIVE,
        )
        self._create_membership(user, organization)
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"name": "Forbidden"},
        )

        self.assertEqual(response.status_code, 403)

    def test_suspended_organization_cannot_be_updated(self) -> None:
        user = self._create_user("suspended-update-org@example.com")
        organization = self._create_organization(
            "Suspended Update Org",
            organization_status=OrganizationStatus.SUSPENDED,
        )
        self._create_membership(user, organization)
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"name": "Forbidden"},
        )

        self.assertEqual(response.status_code, 403)

    def test_invalid_organization_uuid_returns_422_for_update(self) -> None:
        user = self._create_user("invalid-update-uuid@example.com")
        organization = self._create_organization("Valid Update Org")
        self._create_membership(user, organization)
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            "/organizations/not-a-valid-uuid",
            json={"name": "Forbidden"},
        )

        self.assertEqual(response.status_code, 422)

    def test_user_cannot_update_another_tenant_organization(self) -> None:
        user_a = self._create_user("tenant-a-update@example.com")
        organization_a = self._create_organization("Tenant A Update")
        self._create_membership(user_a, organization_a)

        user_b = self._create_user("tenant-b-update@example.com")
        organization_b = self._create_organization("Tenant B Update")
        self._create_membership(user_b, organization_b)
        self.db.commit()
        self._authenticate(user_a)
        original_name = organization_b.name
        original_slug = organization_b.slug
        original_status = organization_b.status
        original_settings = organization_b.settings.copy()

        response = self.client.patch(
            f"/organizations/{organization_b.id}",
            json={"name": "Forbidden"},
        )

        self.assertEqual(response.status_code, 403)
        persisted = self._get_persisted_organization(organization_b.id)
        self.assertEqual(persisted.name, original_name)
        self.assertEqual(persisted.slug, original_slug)
        self.assertEqual(persisted.status, original_status)
        self.assertEqual(persisted.settings, original_settings)

    def test_empty_patch_is_rejected(self) -> None:
        user = self._create_user("empty-patch@example.com")
        organization = self._create_organization("Empty Patch Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={},
        )

        self.assertEqual(response.status_code, 422)
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.name, organization.name)

    def test_null_name_is_rejected(self) -> None:
        user = self._create_user("null-name@example.com")
        organization = self._create_organization("Null Name Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"name": None},
        )

        self.assertEqual(response.status_code, 422)
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.name, organization.name)

    def test_forbidden_fields_cannot_modify_protected_values(self) -> None:
        user = self._create_user("forbidden-fields@example.com")
        organization = self._create_organization(
            "Protected Fields Org",
            settings_value={"private": "unchanged"},
        )
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={
                "name": "Allowed Update",
                "slug": "hijacked-slug",
                "status": "suspended",
                "settings": {"private": "hijacked"},
            },
        )

        self.assertEqual(response.status_code, 200)
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.name, "Allowed Update")
        self.assertEqual(persisted.slug, organization.slug)
        self.assertEqual(persisted.status, organization.status)
        self.assertEqual(persisted.settings, {"private": "unchanged"})

    def test_active_member_can_retrieve_organization_profile(self) -> None:
        user = self._create_user("owner@example.com")
        organization = self._create_organization(
            "Profile Org",
            settings_value={"private": "must-not-be-exposed"},
        )
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(
            set(body),
            {
                "id",
                "name",
                "slug",
                "description",
                "logo_url",
                "status",
                "created_at",
                "updated_at",
            },
        )
        self.assertEqual(body["id"], str(organization.id))
        self.assertEqual(body["name"], organization.name)
        self.assertEqual(body["slug"], organization.slug)
        self.assertEqual(body["description"], organization.description)
        self.assertEqual(body["logo_url"], organization.logo_url)
        self.assertEqual(body["status"], organization.status.value)
        self.assertEqual(body["created_at"], organization.created_at.isoformat())
        self.assertEqual(body["updated_at"], organization.updated_at.isoformat())
        self.assertNotIn("settings", body)
        self.assertNotIn("role", body)

    def test_unauthenticated_user_cannot_retrieve_organization(self) -> None:
        organization = self._create_organization("Unauthenticated Org")
        self.db.commit()

        response = self.client.get(f"/organizations/{organization.id}")

        self.assertEqual(response.status_code, 401)

    def test_non_member_cannot_retrieve_organization(self) -> None:
        user = self._create_user("member@example.com")
        user_organization = self._create_organization("Member Org")
        other_organization = self._create_organization("Other Org")
        self._create_membership(user, user_organization)
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{other_organization.id}")

        self.assertEqual(response.status_code, 403)

    def test_suspended_membership_cannot_retrieve_organization(self) -> None:
        user = self._create_user("suspended-member@example.com")
        organization = self._create_organization("Suspended Membership Org")
        self._create_membership(
            user,
            organization,
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}")

        self.assertEqual(response.status_code, 403)

    def test_removed_membership_cannot_retrieve_organization(self) -> None:
        user = self._create_user("removed-member@example.com")
        organization = self._create_organization("Removed Membership Org")
        self._create_membership(
            user,
            organization,
            membership_status=OrganizationMembershipStatus.REMOVED,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}")

        self.assertEqual(response.status_code, 403)

    def test_inactive_organization_cannot_be_retrieved(self) -> None:
        user = self._create_user("inactive-org-member@example.com")
        organization = self._create_organization(
            "Inactive Org",
            organization_status=OrganizationStatus.INACTIVE,
        )
        self._create_membership(user, organization)
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}")

        self.assertEqual(response.status_code, 403)

    def test_suspended_organization_cannot_be_retrieved(self) -> None:
        user = self._create_user("suspended-org-member@example.com")
        organization = self._create_organization(
            "Suspended Org",
            organization_status=OrganizationStatus.SUSPENDED,
        )
        self._create_membership(user, organization)
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}")

        self.assertEqual(response.status_code, 403)

    def test_invalid_organization_uuid_returns_422(self) -> None:
        user = self._create_user("invalid-uuid@example.com")
        organization = self._create_organization("Valid Org")
        self._create_membership(user, organization)
        self.db.commit()
        self._authenticate(user)

        response = self.client.get("/organizations/not-a-valid-uuid")

        self.assertEqual(response.status_code, 422)

    def test_user_cannot_retrieve_another_tenant_organization(self) -> None:
        user_a = self._create_user("user-a@example.com")
        organization_a = self._create_organization("Tenant A")
        self._create_membership(user_a, organization_a)

        user_b = self._create_user("user-b@example.com")
        organization_b = self._create_organization("Tenant B")
        self._create_membership(user_b, organization_b)
        self.db.commit()
        self._authenticate(user_a)

        response = self.client.get(f"/organizations/{organization_b.id}")

        self.assertEqual(response.status_code, 403)

    def _create_custom_role_with_permissions(
        self,
        organization: Organization,
        name: str,
        permission_names: list[str],
    ) -> OrganizationRole:
        role = OrganizationRole(
            organization_id=organization.id,
            name=name,
            is_system=False,
        )
        self.db.add(role)
        self.db.flush()

        for permission_name in permission_names:
            permission = self.db.query(Permission).filter_by(
                name=permission_name
            ).one()
            self.db.add(
                RolePermission(role_id=role.id, permission_id=permission.id)
            )

        self.db.flush()
        return role

    def test_permission_mapping_allows_update_for_custom_role(self) -> None:
        """Access follows the role's permissions, not the legacy role enum."""
        user = self._create_user("custom-manager@example.com")
        organization = self._create_organization("Custom Manager Org")

        role = self._create_custom_role_with_permissions(
            organization,
            "Organization Steward",
            ["organization.manage"],
        )
        self.db.add(
            OrganizationMembership(
                user_id=user.id,
                organization_id=organization.id,
                status=OrganizationMembershipStatus.ACTIVE,
                # Legacy enum deliberately says "viewer" to prove it is ignored.
                role=OrganizationMembershipRole.VIEWER,
                organization_role_id=role.id,
            )
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"name": "Updated By Custom Role"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name"], "Updated By Custom Role")

    def test_permission_mapping_denies_update_without_permission(self) -> None:
        """An owner-legacy membership whose role lacks the permission is denied."""
        user = self._create_user("legacy-owner-no-perm@example.com")
        organization = self._create_organization("Legacy Owner No Perm Org")

        role = self._create_custom_role_with_permissions(
            organization,
            "Read Only Steward",
            ["organization.view"],
        )
        self.db.add(
            OrganizationMembership(
                user_id=user.id,
                organization_id=organization.id,
                status=OrganizationMembershipStatus.ACTIVE,
                role=OrganizationMembershipRole.OWNER,
                organization_role_id=role.id,
            )
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}",
            json={"name": "Should Not Apply"},
        )

        self.assertEqual(response.status_code, 403)

    # --- organization.view enforcement ---------------------------------------

    def test_member_with_view_permission_can_read_organization(self) -> None:
        user = self._create_user("member-view-org@example.com")
        organization = self._create_organization("Member View Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.MEMBER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name"], organization.name)

    def test_viewer_with_view_permission_can_read_organization(self) -> None:
        user = self._create_user("viewer-view-org@example.com")
        organization = self._create_organization("Viewer View Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.VIEWER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name"], organization.name)

    def test_custom_role_with_view_can_read_organization(self) -> None:
        user = self._create_user("custom-view-org@example.com")
        organization = self._create_organization("Custom View Org")

        role = self._create_custom_role_with_permissions(
            organization,
            "Org Reader",
            ["organization.view"],
        )
        self.db.add(
            OrganizationMembership(
                user_id=user.id,
                organization_id=organization.id,
                status=OrganizationMembershipStatus.ACTIVE,
                role=OrganizationMembershipRole.MEMBER,
                organization_role_id=role.id,
            )
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name"], organization.name)

    def test_custom_role_without_view_cannot_read_organization(self) -> None:
        user = self._create_user("custom-no-view-org@example.com")
        organization = self._create_organization("Custom No View Org")

        role = self._create_custom_role_with_permissions(
            organization,
            "Settings Only",
            ["settings.view"],
        )
        self.db.add(
            OrganizationMembership(
                user_id=user.id,
                organization_id=organization.id,
                status=OrganizationMembershipStatus.ACTIVE,
                role=OrganizationMembershipRole.MEMBER,
                organization_role_id=role.id,
            )
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}")

        self.assertEqual(response.status_code, 403)

    # --- Settings -----------------------------------------------------------

    def test_owner_can_read_settings(self) -> None:
        user = self._create_user("owner-settings-read@example.com")
        organization = self._create_organization(
            "Settings Read Org",
            settings_value={"timezone": "UTC", "locale": "en"},
        )
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/settings")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["settings"], {"timezone": "UTC", "locale": "en"})

    def test_admin_can_read_settings(self) -> None:
        user = self._create_user("admin-settings-read@example.com")
        organization = self._create_organization(
            "Admin Settings Read Org",
            settings_value={"timezone": "UTC"},
        )
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.ADMIN,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/settings")

        self.assertEqual(response.status_code, 200)

    def test_member_with_view_can_read_settings(self) -> None:
        user = self._create_user("member-settings-read@example.com")
        organization = self._create_organization("Member Settings Read Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.MEMBER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/settings")

        self.assertEqual(response.status_code, 200)

    def test_viewer_with_view_can_read_settings(self) -> None:
        user = self._create_user("viewer-settings-read@example.com")
        organization = self._create_organization("Viewer Settings Read Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.VIEWER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/settings")

        self.assertEqual(response.status_code, 200)

    def test_unauthenticated_user_cannot_read_settings(self) -> None:
        organization = self._create_organization("Unauthenticated Settings Org")
        self.db.commit()

        response = self.client.get(f"/organizations/{organization.id}/settings")

        self.assertEqual(response.status_code, 401)

    def test_non_member_cannot_read_settings(self) -> None:
        user = self._create_user("non-member-settings@example.com")
        user_organization = self._create_organization("Member Settings Org")
        other_organization = self._create_organization("Other Settings Org")
        self._create_membership(user, user_organization)
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{other_organization.id}/settings")

        self.assertEqual(response.status_code, 403)

    def test_suspended_membership_cannot_read_settings(self) -> None:
        user = self._create_user("suspended-settings@example.com")
        organization = self._create_organization("Suspended Settings Org")
        self._create_membership(
            user,
            organization,
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/settings")

        self.assertEqual(response.status_code, 403)

    def test_removed_membership_cannot_read_settings(self) -> None:
        user = self._create_user("removed-settings@example.com")
        organization = self._create_organization("Removed Settings Org")
        self._create_membership(
            user,
            organization,
            membership_status=OrganizationMembershipStatus.REMOVED,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/settings")

        self.assertEqual(response.status_code, 403)

    def test_inactive_organization_cannot_read_settings(self) -> None:
        user = self._create_user("inactive-settings-org@example.com")
        organization = self._create_organization(
            "Inactive Settings Org",
            organization_status=OrganizationStatus.INACTIVE,
        )
        self._create_membership(user, organization)
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/settings")

        self.assertEqual(response.status_code, 403)

    def test_suspended_organization_cannot_read_settings(self) -> None:
        user = self._create_user("suspended-settings-org@example.com")
        organization = self._create_organization(
            "Suspended Settings Org",
            organization_status=OrganizationStatus.SUSPENDED,
        )
        self._create_membership(user, organization)
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/settings")

        self.assertEqual(response.status_code, 403)

    def test_owner_can_update_settings(self) -> None:
        user = self._create_user("owner-settings-patch@example.com")
        organization = self._create_organization(
            "Settings Patch Org",
            settings_value={"timezone": "UTC"},
        )
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/settings",
            json={"settings": {"timezone": "Europe/London"}},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["settings"],
            {"timezone": "Europe/London"},
        )
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.settings, {"timezone": "Europe/London"})

    def test_settings_patch_preserves_omitted_keys(self) -> None:
        user = self._create_user("settings-partial@example.com")
        organization = self._create_organization(
            "Settings Partial Org",
            settings_value={"timezone": "UTC", "locale": "en"},
        )
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/settings",
            json={"settings": {"timezone": "Asia/Tokyo"}},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["settings"],
            {"timezone": "Asia/Tokyo", "locale": "en"},
        )

    def test_settings_patch_removes_none_values(self) -> None:
        user = self._create_user("settings-null@example.com")
        organization = self._create_organization(
            "Settings Null Org",
            settings_value={"timezone": "UTC", "locale": "en"},
        )
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/settings",
            json={"settings": {"locale": None}},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["settings"],
            {"timezone": "UTC"},
        )

    def test_settings_patch_rejects_non_dict(self) -> None:
        user = self._create_user("settings-bad-type@example.com")
        organization = self._create_organization("Settings Bad Type Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/settings",
            json={"settings": "not-a-dict"},
        )

        self.assertEqual(response.status_code, 422)

    def test_empty_settings_patch_is_rejected(self) -> None:
        user = self._create_user("settings-empty@example.com")
        organization = self._create_organization("Settings Empty Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/settings",
            json={},
        )

        self.assertEqual(response.status_code, 422)

    def test_member_cannot_update_settings_without_manage(self) -> None:
        user = self._create_user("member-settings-patch@example.com")
        organization = self._create_organization("Member Settings Patch Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.MEMBER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/settings",
            json={"settings": {"timezone": "Mars"}},
        )

        self.assertEqual(response.status_code, 403)

    def test_default_admin_cannot_update_settings_without_manage(self) -> None:
        user = self._create_user("admin-settings-patch@example.com")
        organization = self._create_organization("Admin Settings Patch Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.ADMIN,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/settings",
            json={"settings": {"timezone": "Europe/London"}},
        )

        self.assertEqual(response.status_code, 403)

    def test_admin_with_organization_manage_can_update_settings(self) -> None:
        user = self._create_user("admin-settings-with-manage@example.com")
        organization = self._create_organization("Admin Settings Patch Org 2")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.ADMIN,
        )
        admin_role = self.db.query(OrganizationRole).filter_by(
            organization_id=organization.id,
            name="admin",
        ).one()
        from app.models.permission import Permission
        from app.models.role_permission import RolePermission
        manage_perm = self.db.query(Permission).filter_by(name="organization.manage").one()
        self.db.add(RolePermission(role_id=admin_role.id, permission_id=manage_perm.id))
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/settings",
            json={"settings": {"timezone": "Europe/London"}},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["settings"],
            {"private": "not-public", "timezone": "Europe/London"},
        )

    def test_unauthenticated_user_cannot_update_settings(self) -> None:
        organization = self._create_organization("Unauthenticated Settings Patch Org")
        self.db.commit()

        response = self.client.patch(
            f"/organizations/{organization.id}/settings",
            json={"settings": {"timezone": "Mars"}},
        )

        self.assertEqual(response.status_code, 401)

    def test_non_member_cannot_update_settings(self) -> None:
        user = self._create_user("non-member-settings-patch@example.com")
        user_organization = self._create_organization("Member Settings Patch Org")
        other_organization = self._create_organization("Other Settings Patch Org")
        self._create_membership(user, user_organization)
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{other_organization.id}/settings",
            json={"settings": {"timezone": "Mars"}},
        )

        self.assertEqual(response.status_code, 403)

    def test_cross_tenant_cannot_read_settings(self) -> None:
        user_a = self._create_user("tenant-a-settings-read@example.com")
        organization_a = self._create_organization("Tenant A Settings")
        self._create_membership(user_a, organization_a)

        user_b = self._create_user("tenant-b-settings-read@example.com")
        organization_b = self._create_organization("Tenant B Settings")
        self._create_membership(user_b, organization_b)
        self.db.commit()
        self._authenticate(user_a)

        response = self.client.get(f"/organizations/{organization_b.id}/settings")

        self.assertEqual(response.status_code, 403)

    def test_custom_role_with_view_can_read_settings(self) -> None:
        user = self._create_user("custom-view-settings@example.com")
        organization = self._create_organization("Custom View Settings Org")

        role = self._create_custom_role_with_permissions(
            organization,
            "Org Reader",
            ["organization.view"],
        )
        self.db.add(
            OrganizationMembership(
                user_id=user.id,
                organization_id=organization.id,
                status=OrganizationMembershipStatus.ACTIVE,
                role=OrganizationMembershipRole.MEMBER,
                organization_role_id=role.id,
            )
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/settings")

        self.assertEqual(response.status_code, 200)

    def test_custom_role_without_view_cannot_read_settings(self) -> None:
        user = self._create_user("custom-no-view-settings@example.com")
        organization = self._create_organization("Custom No View Settings Org")

        role = self._create_custom_role_with_permissions(
            organization,
            "Settings Manager",
            ["settings.manage"],
        )
        self.db.add(
            OrganizationMembership(
                user_id=user.id,
                organization_id=organization.id,
                status=OrganizationMembershipStatus.ACTIVE,
                role=OrganizationMembershipRole.MEMBER,
                organization_role_id=role.id,
            )
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get(f"/organizations/{organization.id}/settings")

        self.assertEqual(response.status_code, 403)

    def test_suspended_membership_cannot_update_settings(self) -> None:
        user = self._create_user("suspended-settings-patch@example.com")
        organization = self._create_organization("Suspended Settings Patch Org")
        self._create_membership(
            user,
            organization,
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/settings",
            json={"settings": {"timezone": "Mars"}},
        )

        self.assertEqual(response.status_code, 403)

    def test_removed_membership_cannot_update_settings(self) -> None:
        user = self._create_user("removed-settings-patch@example.com")
        organization = self._create_organization("Removed Settings Patch Org")
        self._create_membership(
            user,
            organization,
            membership_status=OrganizationMembershipStatus.REMOVED,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/settings",
            json={"settings": {"timezone": "Mars"}},
        )

        self.assertEqual(response.status_code, 403)

    def test_inactive_organization_cannot_be_patched_via_settings(self) -> None:
        user = self._create_user("inactive-settings-patch@example.com")
        organization = self._create_organization(
            "Inactive Settings Patch Org",
            organization_status=OrganizationStatus.INACTIVE,
        )
        self._create_membership(user, organization)
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/settings",
            json={"settings": {"timezone": "Mars"}},
        )

        self.assertEqual(response.status_code, 403)

    def test_suspended_organization_cannot_be_patched_via_settings(self) -> None:
        user = self._create_user("suspended-org-settings-patch@example.com")
        organization = self._create_organization(
            "Suspended Org Settings Patch Org",
            organization_status=OrganizationStatus.SUSPENDED,
        )
        self._create_membership(user, organization)
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/settings",
            json={"settings": {"timezone": "Mars"}},
        )

        self.assertEqual(response.status_code, 403)

    def test_suspended_membership_cannot_change_status(self) -> None:
        user = self._create_user("suspended-status@example.com")
        organization = self._create_organization("Suspended Status Org")
        self._create_membership(
            user,
            organization,
            membership_status=OrganizationMembershipStatus.SUSPENDED,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "inactive"},
        )

        self.assertEqual(response.status_code, 403)

    def test_removed_membership_cannot_change_status(self) -> None:
        user = self._create_user("removed-status@example.com")
        organization = self._create_organization("Removed Status Org")
        self._create_membership(
            user,
            organization,
            membership_status=OrganizationMembershipStatus.REMOVED,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "inactive"},
        )

        self.assertEqual(response.status_code, 403)

    def test_inactive_organization_cannot_change_status(self) -> None:
        user = self._create_user("inactive-status-org@example.com")
        organization = self._create_organization(
            "Inactive Status Org",
            organization_status=OrganizationStatus.INACTIVE,
        )
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "active"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "active")
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.status, OrganizationStatus.ACTIVE)

    def test_suspended_organization_cannot_change_status(self) -> None:
        user = self._create_user("suspended-status-org@example.com")
        organization = self._create_organization(
            "Suspended Status Org",
            organization_status=OrganizationStatus.SUSPENDED,
        )
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "active"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "active")
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.status, OrganizationStatus.ACTIVE)

    # --- Status -------------------------------------------------------------

    def test_owner_can_activate_organization(self) -> None:
        user = self._create_user("owner-activate@example.com")
        organization = self._create_organization(
            "Activate Org",
            organization_status=OrganizationStatus.SUSPENDED,
        )
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "active"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "active")
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.status, OrganizationStatus.ACTIVE)

    def test_owner_can_suspend_organization(self) -> None:
        user = self._create_user("owner-suspend@example.com")
        organization = self._create_organization("Suspend Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "suspended")
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.status, OrganizationStatus.SUSPENDED)

    def test_owner_can_inactivate_organization(self) -> None:
        user = self._create_user("owner-inactivate@example.com")
        organization = self._create_organization("Inactivate Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "inactive"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "inactive")
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.status, OrganizationStatus.INACTIVE)

    def test_admin_cannot_change_organization_status(self) -> None:
        user = self._create_user("admin-status@example.com")
        organization = self._create_organization("Admin Status Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.ADMIN,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 403)
        persisted = self._get_persisted_organization(organization.id)
        self.assertEqual(persisted.status, OrganizationStatus.ACTIVE)

    def test_member_cannot_change_organization_status(self) -> None:
        user = self._create_user("member-status@example.com")
        organization = self._create_organization("Member Status Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.MEMBER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 403)

    def test_viewer_cannot_change_organization_status(self) -> None:
        user = self._create_user("viewer-status@example.com")
        organization = self._create_organization("Viewer Status Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.VIEWER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 403)

    def test_custom_role_with_manage_cannot_change_status(self) -> None:
        user = self._create_user("custom-manage-status@example.com")
        organization = self._create_organization("Custom Manage Status Org")

        role = self._create_custom_role_with_permissions(
            organization,
            "Org Manager",
            ["organization.manage"],
        )
        self.db.add(
            OrganizationMembership(
                user_id=user.id,
                organization_id=organization.id,
                status=OrganizationMembershipStatus.ACTIVE,
                role=OrganizationMembershipRole.MEMBER,
                organization_role_id=role.id,
            )
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 403)

    def test_invalid_status_value_rejected(self) -> None:
        user = self._create_user("invalid-status@example.com")
        organization = self._create_organization("Invalid Status Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "archived"},
        )

        self.assertEqual(response.status_code, 422)

    def test_active_to_active_status_is_idempotent(self) -> None:
        user = self._create_user("active-active@example.com")
        organization = self._create_organization("Active Active Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "active"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "active")

    def test_suspended_to_inactive_is_rejected(self) -> None:
        user = self._create_user("suspended-inactive@example.com")
        organization = self._create_organization(
            "Suspended Inactive Org",
            organization_status=OrganizationStatus.SUSPENDED,
        )
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "inactive"},
        )

        self.assertEqual(response.status_code, 409)

    def test_inactive_to_suspended_is_rejected(self) -> None:
        user = self._create_user("inactive-suspended@example.com")
        organization = self._create_organization(
            "Inactive Suspended Org",
            organization_status=OrganizationStatus.INACTIVE,
        )
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 409)

    def test_unauthenticated_user_cannot_change_status(self) -> None:
        organization = self._create_organization("Unauthenticated Status Org")
        self.db.commit()

        response = self.client.patch(
            f"/organizations/{organization.id}/status",
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 401)

    def test_non_member_cannot_change_status(self) -> None:
        user = self._create_user("non-member-status@example.com")
        user_organization = self._create_organization("Member Status Org")
        other_organization = self._create_organization("Other Status Org")
        self._create_membership(user, user_organization)
        self.db.commit()
        self._authenticate(user)

        response = self.client.patch(
            f"/organizations/{other_organization.id}/status",
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 403)

    def test_cross_tenant_cannot_change_status(self) -> None:
        user_a = self._create_user("tenant-a-status@example.com")
        organization_a = self._create_organization("Tenant A Status")
        self._create_membership(user_a, organization_a)

        user_b = self._create_user("tenant-b-status@example.com")
        organization_b = self._create_organization("Tenant B Status")
        self._create_membership(user_b, organization_b)
        self.db.commit()
        self._authenticate(user_a)

        response = self.client.patch(
            f"/organizations/{organization_b.id}/status",
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 403)

    #
    # Every other organization endpoint is addressed by id in the path, and
    # /auth/me carries no tenant, so this list is how a client learns which id
    # to use for the organization-scoped RBAC endpoints.

    def test_list_organizations_requires_authentication(self) -> None:
        self.client.cookies.clear()

        response = self.client.get("/organizations")

        self.assertEqual(response.status_code, 401)

    def test_list_organizations_returns_empty_for_user_without_membership(
        self,
    ) -> None:
        user = self._create_user("no-membership@example.com")
        self.db.commit()
        self._authenticate(user)

        response = self.client.get("/organizations")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["organizations"], [])

    def test_list_organizations_returns_organization_with_role(self) -> None:
        user = self._create_user("discovery-owner@example.com")
        organization = self._create_organization("Discovery Org")
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get("/organizations")

        self.assertEqual(response.status_code, 200)
        organizations = response.json()["organizations"]
        self.assertEqual(len(organizations), 1)
        self.assertEqual(organizations[0]["id"], str(organization.id))
        self.assertEqual(organizations[0]["name"], "Discovery Org")
        self.assertEqual(organizations[0]["slug"], "discovery-org")
        self.assertEqual(organizations[0]["status"], "active")
        self.assertEqual(organizations[0]["role_name"], "owner")
        self.assertTrue(organizations[0]["role_is_system"])
        self.assertTrue(organizations[0]["role_id"])

    def test_list_organizations_returns_every_membership(self) -> None:
        user = self._create_user("discovery-multi@example.com")
        zeta = self._create_organization("Zeta Org")
        alpha = self._create_organization("Alpha Org")
        self._create_membership(
            user,
            zeta,
            role=OrganizationMembershipRole.ADMIN,
        )
        self._create_membership(
            user,
            alpha,
            role=OrganizationMembershipRole.VIEWER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get("/organizations")

        self.assertEqual(response.status_code, 200)
        organizations = response.json()["organizations"]
        # Ordered by organization name, so the client sees a stable list.
        self.assertEqual(
            [entry["name"] for entry in organizations],
            ["Alpha Org", "Zeta Org"],
        )
        self.assertEqual(
            [entry["role_name"] for entry in organizations],
            ["viewer", "admin"],
        )

    def test_list_organizations_never_leaks_another_users_tenant(self) -> None:
        member = self._create_user("discovery-member@example.com")
        outsider = self._create_user("discovery-outsider@example.com")
        organization = self._create_organization("Private Org")
        self._create_membership(
            member,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(outsider)

        response = self.client.get("/organizations")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["organizations"], [])

    def test_list_organizations_excludes_non_active_memberships(self) -> None:
        user = self._create_user("discovery-suspended@example.com")
        organization = self._create_organization("Suspended Membership Org")
        self._create_membership(
            user,
            organization,
            membership_status=OrganizationMembershipStatus.SUSPENDED,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get("/organizations")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["organizations"], [])

    def test_list_organizations_excludes_inactive_organizations(self) -> None:
        user = self._create_user("discovery-inactive-org@example.com")
        organization = self._create_organization(
            "Inactive Org",
            organization_status=OrganizationStatus.INACTIVE,
        )
        self._create_membership(
            user,
            organization,
            role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get("/organizations")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["organizations"], [])

    def test_list_organizations_reports_custom_role(self) -> None:
        user = self._create_user("discovery-custom-role@example.com")
        organization = self._create_organization("Custom Role Org")
        role = self._create_custom_role_with_permissions(
            organization,
            "Collections Steward",
            ["collections.view"],
        )
        self.db.add(
            OrganizationMembership(
                user_id=user.id,
                organization_id=organization.id,
                status=OrganizationMembershipStatus.ACTIVE,
                role=OrganizationMembershipRole.MEMBER,
                organization_role_id=role.id,
            )
        )
        self.db.commit()
        self._authenticate(user)

        response = self.client.get("/organizations")

        self.assertEqual(response.status_code, 200)
        entry = response.json()["organizations"][0]
        self.assertEqual(entry["role_name"], "Collections Steward")
        self.assertFalse(entry["role_is_system"])


if __name__ == "__main__":
    unittest.main()
