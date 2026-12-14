"""Shared fixtures for the member and invitation API tests.

The suite is `unittest`-native: there is no `conftest.py`, no pytest and no
dependency-injection plugin anywhere in the repository. Rather than repeat the
engine, safety check and object factories in both `test_members_api.py` and
`test_invitations_api.py`, the pieces they share live here and each test module
owns a `unittest.TestCase` that inherits from the base below.

Everything mirrors `test_roles_api.py`: the real `clevercrest_test` PostgreSQL
database, the permission catalogue seeded from `app.core.permission_catalogue`,
requests made through the FastAPI test client so authentication, tenancy,
membership status and the permission check are all exercised in one pass, and a
`setUpClass` guard that refuses to run against any other database.
"""

import unittest
import uuid
from contextlib import contextmanager
from unittest.mock import patch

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
from app.models.organization_invitation import OrganizationInvitation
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

# `create_invitation` always sends through this service. Tests capture the
# delivered URL instead of letting a real SMTP connection be attempted, which
# keeps them deterministic and offline.
SEND_INVITATION_EMAIL = "app.services.invitation_service.email_service.send_invitation_email"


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


class OrganizationApiTestCase(unittest.TestCase):
    """Base case wiring the test client, database session and object factories."""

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

        # setUp hands out a fresh session, but each test reopens it for its own
        # fixtures and typically ends on an uncommitted read. Without an explicit
        # rollback and close the connection stays checked out of the pool holding
        # a read transaction on `organizations`, and the next module's DELETE
        # blocks on it forever.
        try:
            self.db.rollback()
        except Exception:
            pass

        try:
            self.db.close()
        except Exception:
            pass

        # A test that raises after committing its fixtures would otherwise leave
        # rows behind, and the *next* run would fail on a duplicate email before
        # it ever reached its own assertions. Clearing here as well as in setUp
        # keeps a failure contained to the test that caused it.
        try:
            self._clear_test_data()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # data factories
    # ------------------------------------------------------------------

    def _clear_test_data(self) -> None:
        """Wipe every organization-scoped table.

        Uses its own short-lived session rather than `self.db`, because this
        runs from both `setUp` and `tearDown` and `tearDown` has already closed
        the test session. Deletion order follows the foreign keys: tokens,
        invitations and memberships first, then the rows that own them.
        """
        db = TestSessionLocal()

        try:
            db.execute(text("DELETE FROM notifications"))
            db.execute(text("DELETE FROM audit_logs"))
            db.execute(text("DELETE FROM access_requests"))
            db.execute(text("DELETE FROM collection_department_shares"))
            db.execute(text("DELETE FROM chunk_embeddings"))
            db.execute(text("DELETE FROM document_chunks"))
            db.execute(text("DELETE FROM processing_jobs"))
            db.execute(text("DELETE FROM document_review_events"))
            db.execute(text("DELETE FROM document_reviews"))
            db.execute(text("DELETE FROM document_versions"))
            db.execute(text("DELETE FROM documents"))
            db.execute(text("DELETE FROM collections"))
            db.execute(text("DELETE FROM department_memberships"))
            db.execute(text("DELETE FROM departments"))
            db.execute(text("DELETE FROM email_verification_tokens"))
            db.execute(text("DELETE FROM password_reset_tokens"))
            db.execute(text("DELETE FROM organization_invitations"))
            db.execute(text("DELETE FROM organization_memberships"))
            db.execute(text("DELETE FROM users"))
            db.execute(text("DELETE FROM organizations"))
            db.commit()
        finally:
            db.rollback()
            db.close()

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

    def _create_system_role(
        self,
        organization: Organization,
        role_name: str,
        permission_names: list[str] | None = None,
    ) -> OrganizationRole:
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

    def _ensure_system_role(
        self,
        organization: Organization,
        role_name: str,
        permission_names: list[str] | None = None,
    ) -> OrganizationRole:
        """Return the organization's system role, creating it if necessary."""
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
        """Create the four seeded system roles with their permission mappings."""
        for role_name in SYSTEM_ROLE_NAMES:
            self._ensure_system_role(organization, role_name)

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

    def _create_owner(
        self,
        organization: Organization,
        email: str = "owner@example.com",
    ) -> tuple[User, OrganizationMembership]:
        """An ACTIVE owner: the actor used by most happy-path tests."""
        user = self._create_user(email)
        membership = self._create_membership(
            user,
            organization,
            role_name="owner",
            legacy_role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()
        return user, membership

    # ------------------------------------------------------------------
    # request helpers
    # ------------------------------------------------------------------

    def _authenticate(self, user: User) -> None:
        self.client.cookies.clear()
        self.client.cookies.set(
            settings.auth_cookie_name,
            create_access_token(user.id),
        )

    def _reload_membership(self, membership_id) -> OrganizationMembership:
        """Re-read a membership through a separate session.

        The API runs in its own session, so the identity map held by `self.db`
        would otherwise serve a stale, pre-request value and make an unchanged
        assertion pass when the row actually moved.
        """
        db = TestSessionLocal()

        try:
            return db.get(OrganizationMembership, membership_id)
        finally:
            db.close()

    def _reload_invitation(self, invitation_id) -> OrganizationInvitation | None:
        db = TestSessionLocal()

        try:
            return db.get(OrganizationInvitation, invitation_id)
        finally:
            db.close()

    def _count_memberships(self, user_id, organization_id) -> int:
        db = TestSessionLocal()

        try:
            return int(
                db.scalar(
                    text(
                        "SELECT count(*) FROM organization_memberships "
                        "WHERE user_id = :user_id "
                        "AND organization_id = :organization_id"
                    ),
                    {
                        "user_id": str(user_id),
                        "organization_id": str(organization_id),
                    },
                )
            )
        finally:
            db.close()

    @contextmanager
    def _capture_invitation_email(self):
        """Intercept invitation delivery and expose the mocked sender.

        The raw token exists only in the emailed URL, so capturing the call is
        the only way a test can act on a real invitation without reading the
        hash back out of the database.
        """
        with patch(SEND_INVITATION_EMAIL) as mock_send:
            yield mock_send