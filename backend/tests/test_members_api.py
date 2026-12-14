"""Tests for the organization members API.

Every test goes through the FastAPI test client, so one assertion covers the
whole authorization chain the module is required to enforce:

    authenticated user -> organization membership -> membership status ->
    permission -> organization boundary

The endpoints under test are:

    GET   /organizations/{organization_id}/members
    PATCH /organizations/{organization_id}/members/{member_id}/role
    PATCH /organizations/{organization_id}/members/{member_id}/status

`{member_id}` is the **membership** id, which is what the members list returns
as `id`.

The ownership rules get dedicated coverage because a regression in any of them
is a security hole rather than a cosmetic bug:

- a member can never change their own role or status;
- the owner role can only be assigned by somebody who already holds it;
- demoting, suspending or removing the last ACTIVE owner is refused with 409.
"""

import unittest

try:
    from tests.members_test_support import OrganizationApiTestCase
except ImportError:
    from members_test_support import OrganizationApiTestCase

from app.models.organization import OrganizationStatus
from app.models.organization_membership import (
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.user import UserStatus


# A role that may view and manage members but is not an owner. Used to prove the
# owner-only rules are enforced independently of `members.manage`.
MANAGE_PERMISSIONS = ["members.view", "members.manage"]


class MemberTestCase(OrganizationApiTestCase):
    """Shared URLs for the member endpoints."""

    def _members_url(self, organization) -> str:
        return f"/organizations/{organization.id}/members"

    def _role_url(self, organization, membership) -> str:
        return f"/organizations/{organization.id}/members/{membership.id}/role"

    def _status_url(self, organization, membership) -> str:
        return f"/organizations/{organization.id}/members/{membership.id}/status"

    def _find_member_payload(self, response, membership_id) -> dict:
        for member in response.json()["members"]:
            if member["id"] == str(membership_id):
                return member

        self.fail(
            f"membership {membership_id} was not present in the members list"
        )

    def _make_manager(
        self,
        organization,
        email: str = "admin@example.com",
        role_name: str = "admin",
    ):
        """A member who holds `members.manage` but is not an owner."""
        manager = self._create_user(email)

        self._create_membership(
            manager,
            organization,
            role_name=role_name,
            permission_names=MANAGE_PERMISSIONS,
        )
        self.db.commit()

        return manager

    def _make_second_owner(self, organization, email: str = "second@example.com"):
        user = self._create_user(email)

        self._create_membership(
            user,
            organization,
            role_name="owner",
            legacy_role=OrganizationMembershipRole.OWNER,
        )
        self.db.commit()

        return user


class MemberListTests(MemberTestCase):
    def test_members_view_allows_owner_to_list_members(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        self.db.commit()

        self._authenticate(owner)

        response = self.client.get(self._members_url(organization))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["members"]), 1)

    def test_member_list_returns_identity_and_role_fields(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member_user = self._create_user("member@example.com")
        member = self._create_membership(member_user, organization)
        self.db.commit()

        original_created_at = member.created_at
        self._authenticate(owner)

        response = self.client.get(self._members_url(organization))

        self.assertEqual(response.status_code, 200)

        payload = self._find_member_payload(response, member.id)

        self.assertEqual(
            set(payload.keys()),
            {
                "id",
                "user_id",
                "email",
                "first_name",
                "last_name",
                "membership_status",
                "role_id",
                "role_name",
                "role_is_system",
                "joined_at",
                "is_email_verified",
                "department_id",
                "department_name",
                "departments",
            },
        )
        self.assertEqual(payload["id"], str(member.id))
        self.assertEqual(payload["user_id"], str(member_user.id))
        self.assertEqual(payload["email"], "member@example.com")
        self.assertEqual(payload["first_name"], "Test")
        self.assertEqual(payload["membership_status"], "active")
        self.assertEqual(payload["role_name"], "member")
        self.assertTrue(payload["role_is_system"])
        self.assertEqual(
            payload["joined_at"],
            original_created_at.isoformat(),
        )

    def test_member_list_never_exposes_sensitive_fields(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        self.db.commit()

        self._authenticate(owner)

        body = self.client.get(self._members_url(organization)).text

        self.assertNotIn("password", body.lower())
        self.assertNotIn("token", body.lower())
        self.assertNotIn("test-password-hash", body)

    def test_member_list_includes_active_suspended_and_removed(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)

        active = self._create_membership(
            self._create_user("active@example.com"),
            organization,
        )
        suspended = self._create_membership(
            self._create_user("suspended@example.com"),
            organization,
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        removed = self._create_membership(
            self._create_user("removed@example.com"),
            organization,
            membership_status=OrganizationMembershipStatus.REMOVED,
        )
        self.db.commit()

        self._authenticate(owner)

        response = self.client.get(self._members_url(organization))

        self.assertEqual(response.status_code, 200)

        for membership, expected in (
            (active, "active"),
            (suspended, "suspended"),
            (removed, "removed"),
        ):
            with self.subTest(status=expected):
                payload = self._find_member_payload(response, membership.id)
                self.assertEqual(payload["membership_status"], expected)

    def test_member_list_excludes_members_of_another_organization(self) -> None:
        organization = self._create_organization("Acme")
        other_organization = self._create_organization("Globex")

        owner, _ = self._create_owner(organization)

        outsider = self._create_user("outsider@example.com")
        self._create_membership(outsider, other_organization, role_name="owner")
        self.db.commit()

        self._authenticate(owner)

        response = self.client.get(self._members_url(organization))

        self.assertEqual(response.status_code, 200)

        emails = {member["email"] for member in response.json()["members"]}

        self.assertEqual(emails, {"owner@example.com"})

    def test_member_list_reports_custom_role_names(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)

        reviewer_role = self._create_custom_role(
            organization,
            "Reviewer",
            ["documents.review", "documents.approve"],
        )

        reviewer = self._create_membership(
            self._create_user("reviewer@example.com"),
            organization,
        )
        reviewer.organization_role_id = reviewer_role.id
        self.db.commit()

        self._authenticate(owner)

        response = self.client.get(self._members_url(organization))

        payload = self._find_member_payload(response, reviewer.id)

        self.assertEqual(payload["role_id"], str(reviewer_role.id))
        self.assertEqual(payload["role_name"], "Reviewer")
        self.assertFalse(payload["role_is_system"])

    def test_members_view_allows_a_role_holding_only_members_view(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)

        reader = self._create_user("reader@example.com")
        self._create_membership(
            reader,
            organization,
            role_name="member",
            permission_names=["members.view"],
        )
        self.db.commit()

        self._authenticate(reader)

        response = self.client.get(self._members_url(organization))

        self.assertEqual(response.status_code, 200)

    def test_member_list_denied_for_role_without_members_view(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)

        restricted_role = self._create_custom_role(
            organization,
            "Restricted",
            ["organization.view"],
        )
        restricted_user = self._create_user("restricted@example.com")
        membership = self._create_membership(
            restricted_user,
            organization,
        )
        membership.organization_role_id = restricted_role.id
        self.db.commit()

        self._authenticate(restricted_user)

        response = self.client.get(self._members_url(organization))

        self.assertEqual(response.status_code, 403)

    def test_member_list_denied_without_membership(self) -> None:
        organization = self._create_organization("Acme")
        outsider = self._create_user("outsider@example.com")
        self.db.commit()

        self._authenticate(outsider)

        response = self.client.get(self._members_url(organization))

        self.assertEqual(response.status_code, 403)

    def test_member_list_denied_for_suspended_membership(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)

        suspended = self._create_user("suspended@example.com")
        self._create_membership(
            suspended,
            organization,
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        self.db.commit()

        self._authenticate(suspended)

        response = self.client.get(self._members_url(organization))

        self.assertEqual(response.status_code, 403)

    def test_member_list_denied_for_removed_membership(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)

        removed = self._create_user("removed@example.com")
        self._create_membership(
            removed,
            organization,
            membership_status=OrganizationMembershipStatus.REMOVED,
        )
        self.db.commit()

        self._authenticate(removed)

        response = self.client.get(self._members_url(organization))

        self.assertEqual(response.status_code, 403)

    def test_member_list_denied_for_inactive_organization(self) -> None:
        organization = self._create_organization(
            "Acme",
            organization_status=OrganizationStatus.INACTIVE,
        )
        owner, _ = self._create_owner(organization)
        self.db.commit()

        self._authenticate(owner)

        response = self.client.get(self._members_url(organization))

        self.assertEqual(response.status_code, 403)

    def test_member_list_denied_for_suspended_organization(self) -> None:
        organization = self._create_organization(
            "Acme",
            organization_status=OrganizationStatus.SUSPENDED,
        )
        owner, _ = self._create_owner(organization)
        self.db.commit()

        self._authenticate(owner)

        response = self.client.get(self._members_url(organization))

        self.assertEqual(response.status_code, 403)

    def test_member_list_requires_authentication(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        self.db.commit()

        self.client.cookies.clear()

        response = self.client.get(self._members_url(organization))

        self.assertEqual(response.status_code, 401)

    def test_member_list_denied_for_inactive_user_account(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)

        inactive = self._create_user(
            "inactive@example.com",
            user_status=UserStatus.INACTIVE,
        )
        self._create_membership(inactive, organization)
        self.db.commit()

        self._authenticate(inactive)

        response = self.client.get(self._members_url(organization))

        self.assertEqual(response.status_code, 403)


class MemberRoleUpdateTests(MemberTestCase):
    def test_owner_can_assign_system_role_to_member(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(viewer_role.id)},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["member"]["role_name"], "viewer")

        stored = self._reload_membership(member.id)
        self.assertEqual(stored.organization_role_id, viewer_role.id)

    def test_owner_can_assign_custom_role_to_member(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        reviewer_role = self._create_custom_role(
            organization,
            "Reviewer",
            ["documents.review"],
        )
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(reviewer_role.id)},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["member"]["role_name"], "Reviewer")

        stored = self._reload_membership(member.id)
        self.assertEqual(stored.organization_role_id, reviewer_role.id)

    def test_role_change_preserves_status_and_joined_at(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        admin_role = self._ensure_system_role(organization, "admin")
        self.db.commit()

        original_created_at = member.created_at
        self._authenticate(owner)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(admin_role.id)},
        )

        self.assertEqual(response.status_code, 200)

        payload = response.json()["member"]

        # A role change must never double as a reactivation.
        self.assertEqual(payload["membership_status"], "suspended")
        self.assertEqual(payload["joined_at"], original_created_at.isoformat())

        stored = self._reload_membership(member.id)
        self.assertEqual(stored.status, OrganizationMembershipStatus.SUSPENDED)
        self.assertEqual(stored.created_at, original_created_at)

    def test_role_change_does_not_rewrite_the_legacy_role_enum(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
            legacy_role=OrganizationMembershipRole.MEMBER,
        )
        admin_role = self._ensure_system_role(organization, "admin")
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(admin_role.id)},
        )

        self.assertEqual(response.status_code, 200)

        # The legacy enum is compatibility-only. The authoritative role moved and
        # the enum must not be consulted or rewritten to mirror it.
        stored = self._reload_membership(member.id)
        self.assertEqual(stored.organization_role_id, admin_role.id)
        self.assertEqual(stored.role, OrganizationMembershipRole.MEMBER)

    def test_role_update_rejects_unknown_role(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        self.db.commit()

        original_role_id = member.organization_role_id
        self._authenticate(owner)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": "1b3f0d1a-0000-4000-8000-000000000000"},
        )

        self.assertEqual(response.status_code, 404)

        stored = self._reload_membership(member.id)
        self.assertEqual(stored.organization_role_id, original_role_id)

    def test_role_update_rejects_role_from_another_organization(self) -> None:
        organization = self._create_organization("Acme")
        other_organization = self._create_organization("Globex")

        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        foreign_role = self._create_custom_role(
            other_organization,
            "Foreign Reviewer",
        )
        self.db.commit()

        original_role_id = member.organization_role_id
        self._authenticate(owner)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(foreign_role.id)},
        )

        self.assertEqual(response.status_code, 404)

        stored = self._reload_membership(member.id)
        self.assertEqual(stored.organization_role_id, original_role_id)

    def test_role_update_rejects_missing_role_id(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            self._role_url(organization, member),
            json={},
        )

        self.assertEqual(response.status_code, 422)

    def test_role_update_rejects_a_smuggled_legacy_role(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        admin_role = self._ensure_system_role(organization, "admin")
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(admin_role.id), "role": "admin"},
        )

        self.assertEqual(response.status_code, 422)

    def test_role_update_rejects_invalid_uuid(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": "not-a-uuid"},
        )

        self.assertEqual(response.status_code, 422)

    def test_role_update_rejects_invalid_member_id(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        admin_role = self._ensure_system_role(organization, "admin")
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            f"/organizations/{organization.id}/members/not-a-uuid/role",
            json={"role_id": str(admin_role.id)},
        )

        self.assertEqual(response.status_code, 422)

    def test_role_update_rejects_removed_member(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("removed@example.com"),
            organization,
            membership_status=OrganizationMembershipStatus.REMOVED,
        )
        admin_role = self._ensure_system_role(organization, "admin")
        self.db.commit()

        original_role_id = member.organization_role_id
        self._authenticate(owner)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(admin_role.id)},
        )

        self.assertEqual(response.status_code, 409)

        stored = self._reload_membership(member.id)
        self.assertEqual(stored.organization_role_id, original_role_id)

    def test_role_update_rejects_self_role_change(self) -> None:
        organization = self._create_organization("Acme")
        owner, owner_membership = self._create_owner(organization)
        admin_role = self._ensure_system_role(organization, "admin")
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            self._role_url(organization, owner_membership),
            json={"role_id": str(admin_role.id)},
        )

        self.assertEqual(response.status_code, 403)

        stored = self._reload_membership(owner_membership.id)
        self.assertNotEqual(stored.organization_role_id, admin_role.id)

    def test_role_update_cannot_target_another_organization(self) -> None:
        organization = self._create_organization("Acme")
        other_organization = self._create_organization("Globex")

        owner, _ = self._create_owner(organization)

        outsider_membership = self._create_membership(
            self._create_user("outsider@example.com"),
            other_organization,
        )
        admin_role = self._ensure_system_role(organization, "admin")
        self.db.commit()

        original_role_id = outsider_membership.organization_role_id
        self._authenticate(owner)

        response = self.client.patch(
            self._role_url(organization, outsider_membership),
            json={"role_id": str(admin_role.id)},
        )

        self.assertEqual(response.status_code, 404)

        stored = self._reload_membership(outsider_membership.id)
        self.assertEqual(stored.organization_role_id, original_role_id)

    def test_role_update_requires_members_manage(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        admin_role = self._ensure_system_role(organization, "admin")
        actor = self._create_user("viewer@example.com")
        self._create_membership(
            actor,
            organization,
            role_name="viewer",
            permission_names=["members.view"],
        )
        self.db.commit()

        self._authenticate(actor)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(admin_role.id)},
        )

        self.assertEqual(response.status_code, 403)

    def test_role_update_requires_authentication(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        role_id = member.organization_role_id
        self.db.commit()

        self.client.cookies.clear()

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(role_id)},
        )

        self.assertEqual(response.status_code, 401)

    def test_role_update_denied_without_membership(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        admin_role = self._ensure_system_role(organization, "admin")
        outsider = self._create_user("outsider@example.com")
        self.db.commit()

        self._authenticate(outsider)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(admin_role.id)},
        )

        self.assertEqual(response.status_code, 403)

    def test_role_update_denied_for_suspended_membership(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        admin_role = self._ensure_system_role(organization, "admin")

        actor = self._create_user("suspended@example.com")
        self._create_membership(
            actor,
            organization,
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        self.db.commit()

        self._authenticate(actor)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(admin_role.id)},
        )

        self.assertEqual(response.status_code, 403)

    def test_role_update_denied_for_removed_membership(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        admin_role = self._ensure_system_role(organization, "admin")

        actor = self._create_user("removed@example.com")
        self._create_membership(
            actor,
            organization,
            membership_status=OrganizationMembershipStatus.REMOVED,
        )
        self.db.commit()

        self._authenticate(actor)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(admin_role.id)},
        )

        self.assertEqual(response.status_code, 403)

    def test_role_update_denied_for_inactive_organization(self) -> None:
        organization = self._create_organization(
            "Acme",
            organization_status=OrganizationStatus.INACTIVE,
        )
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        admin_role = self._ensure_system_role(organization, "admin")
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(admin_role.id)},
        )

        self.assertEqual(response.status_code, 403)

    def test_role_update_denied_for_suspended_organization(self) -> None:
        organization = self._create_organization(
            "Acme",
            organization_status=OrganizationStatus.SUSPENDED,
        )
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        admin_role = self._ensure_system_role(organization, "admin")
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(admin_role.id)},
        )

        self.assertEqual(response.status_code, 403)


class MemberOwnershipTests(MemberTestCase):
    """Owner assignment and the last-active-owner invariant."""

    def test_non_owner_manager_cannot_assign_owner_role(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        owner_role = self._ensure_system_role(organization, "owner")
        original_role_id = member.organization_role_id

        # An admin holds `members.manage`, and still may not hand out ownership.
        manager = self._make_manager(organization)

        self._authenticate(manager)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(owner_role.id)},
        )

        self.assertEqual(response.status_code, 403)

        stored = self._reload_membership(member.id)
        self.assertEqual(stored.organization_role_id, original_role_id)

    def test_non_owner_manager_can_assign_ordinary_roles(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        reviewer_role = self._create_custom_role(organization, "Reviewer")
        manager = self._make_manager(organization)

        self._authenticate(manager)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(reviewer_role.id)},
        )

        self.assertEqual(response.status_code, 200)

        stored = self._reload_membership(member.id)
        self.assertEqual(stored.organization_role_id, reviewer_role.id)

    def test_owner_can_assign_owner_role_to_another_member(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        owner_role = self._ensure_system_role(organization, "owner")
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(owner_role.id)},
        )

        self.assertEqual(response.status_code, 200)

        stored = self._reload_membership(member.id)
        self.assertEqual(stored.organization_role_id, owner_role.id)

    def test_last_active_owner_cannot_be_demoted(self) -> None:
        organization = self._create_organization("Acme")
        owner, owner_membership = self._create_owner(organization)
        admin_role = self._ensure_system_role(organization, "admin")
        original_role_id = owner_membership.organization_role_id

        manager = self._make_manager(organization)

        self._authenticate(manager)

        response = self.client.patch(
            self._role_url(organization, owner_membership),
            json={"role_id": str(admin_role.id)},
        )

        self.assertEqual(response.status_code, 409)

        stored = self._reload_membership(owner_membership.id)
        self.assertEqual(stored.organization_role_id, original_role_id)

    def test_owner_can_be_demoted_while_another_active_owner_exists(self) -> None:
        organization = self._create_organization("Acme")
        owner, owner_membership = self._create_owner(organization)
        second_owner = self._make_second_owner(organization)
        admin_role = self._ensure_system_role(organization, "admin")

        self._authenticate(second_owner)

        response = self.client.patch(
            self._role_url(organization, owner_membership),
            json={"role_id": str(admin_role.id)},
        )

        self.assertEqual(response.status_code, 200)

        stored = self._reload_membership(owner_membership.id)
        self.assertEqual(stored.organization_role_id, admin_role.id)

    def test_non_owner_manager_cannot_demote_owner_even_if_another_owner_exists(self) -> None:
        organization = self._create_organization("Acme")
        _, owner_membership = self._create_owner(organization)
        self._make_second_owner(organization)
        admin_role = self._ensure_system_role(organization, "admin")
        manager = self._make_manager(organization)

        self._authenticate(manager)

        response = self.client.patch(
            self._role_url(organization, owner_membership),
            json={"role_id": str(admin_role.id)},
        )

        self.assertEqual(response.status_code, 403)
        self.assertIn("Only an organization owner", response.json()["detail"])

    def test_non_owner_manager_cannot_suspend_owner_even_if_another_owner_exists(self) -> None:
        organization = self._create_organization("Acme")
        _, owner_membership = self._create_owner(organization)
        self._make_second_owner(organization)
        manager = self._make_manager(organization)

        self._authenticate(manager)

        response = self.client.patch(
            self._status_url(organization, owner_membership),
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertIn("Only an organization owner", response.json()["detail"])

    def test_non_owner_manager_cannot_remove_owner_even_if_another_owner_exists(self) -> None:
        organization = self._create_organization("Acme")
        _, owner_membership = self._create_owner(organization)
        self._make_second_owner(organization)
        manager = self._make_manager(organization)

        self._authenticate(manager)

        response = self.client.patch(
            self._status_url(organization, owner_membership),
            json={"status": "removed"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertIn("Only an organization owner", response.json()["detail"])

    def test_last_active_owner_cannot_be_suspended(self) -> None:
        organization = self._create_organization("Acme")
        _, owner_membership = self._create_owner(organization)
        manager = self._make_manager(organization)

        self._authenticate(manager)

        response = self.client.patch(
            self._status_url(organization, owner_membership),
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 409)

        stored = self._reload_membership(owner_membership.id)
        self.assertEqual(stored.status, OrganizationMembershipStatus.ACTIVE)

    def test_last_active_owner_cannot_be_removed(self) -> None:
        organization = self._create_organization("Acme")
        _, owner_membership = self._create_owner(organization)
        manager = self._make_manager(organization)

        self._authenticate(manager)

        response = self.client.patch(
            self._status_url(organization, owner_membership),
            json={"status": "removed"},
        )

        self.assertEqual(response.status_code, 409)

        stored = self._reload_membership(owner_membership.id)
        self.assertEqual(stored.status, OrganizationMembershipStatus.ACTIVE)

    def test_owner_may_be_suspended_once_another_active_owner_exists(self) -> None:
        organization = self._create_organization("Acme")
        _, owner_membership = self._create_owner(organization)
        second_owner = self._make_second_owner(organization)

        self._authenticate(second_owner)

        response = self.client.patch(
            self._status_url(organization, owner_membership),
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 200)

        stored = self._reload_membership(owner_membership.id)
        self.assertEqual(stored.status, OrganizationMembershipStatus.SUSPENDED)

    def test_owner_cannot_remove_themselves(self) -> None:
        organization = self._create_organization("Acme")
        owner, owner_membership = self._create_owner(organization)
        self._make_second_owner(organization)

        # A second active owner exists, so the last-owner guard would not fire.
        # Self-removal is refused regardless, by rule.
        self._authenticate(owner)

        response = self.client.patch(
            self._status_url(organization, owner_membership),
            json={"status": "removed"},
        )

        self.assertEqual(response.status_code, 403)

    def test_owner_cannot_suspend_themselves(self) -> None:
        organization = self._create_organization("Acme")
        owner, owner_membership = self._create_owner(organization)
        self._make_second_owner(organization)

        self._authenticate(owner)

        response = self.client.patch(
            self._status_url(organization, owner_membership),
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 403)

        stored = self._reload_membership(owner_membership.id)
        self.assertEqual(stored.status, OrganizationMembershipStatus.ACTIVE)


class MemberLifecycleTests(MemberTestCase):
    def test_owner_can_suspend_member(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            self._status_url(organization, member),
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["member"]["membership_status"],
            "suspended",
        )

        stored = self._reload_membership(member.id)
        self.assertEqual(stored.status, OrganizationMembershipStatus.SUSPENDED)

    def test_owner_can_reactivate_suspended_member(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            self._status_url(organization, member),
            json={"status": "active"},
        )

        self.assertEqual(response.status_code, 200)

        stored = self._reload_membership(member.id)
        self.assertEqual(stored.status, OrganizationMembershipStatus.ACTIVE)

    def test_removal_is_soft_and_keeps_the_membership_row(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        self.db.commit()

        original_created_at = member.created_at
        self._authenticate(owner)

        response = self.client.patch(
            self._status_url(organization, member),
            json={"status": "removed"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["member"]["membership_status"],
            "removed",
        )

        stored = self._reload_membership(member.id)

        # The row survives with its original join date: removal is a status
        # change, never a delete.
        self.assertIsNotNone(stored)
        self.assertEqual(stored.status, OrganizationMembershipStatus.REMOVED)
        self.assertEqual(stored.created_at, original_created_at)

    def test_reactivating_removed_member_preserves_the_join_date(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        self.db.commit()

        original_created_at = member.created_at
        self._authenticate(owner)

        removed = self.client.patch(
            self._status_url(organization, member),
            json={"status": "removed"},
        )
        self.assertEqual(removed.status_code, 200)

        reactivated = self.client.patch(
            self._status_url(organization, member),
            json={"status": "active"},
        )

        self.assertEqual(reactivated.status_code, 200)
        self.assertEqual(
            reactivated.json()["member"]["joined_at"],
            original_created_at.isoformat(),
        )

        # The unique (user_id, organization_id) constraint means reactivation
        # revives the original row instead of adding a second one.
        self.assertEqual(
            self._count_memberships(member.user_id, organization.id),
            1,
        )

    def test_status_update_rejects_self_removal(self) -> None:
        organization = self._create_organization("Acme")
        owner, owner_membership = self._create_owner(organization)
        self._make_second_owner(organization)

        self._authenticate(owner)

        response = self.client.patch(
            self._status_url(organization, owner_membership),
            json={"status": "removed"},
        )

        self.assertEqual(response.status_code, 403)

        stored = self._reload_membership(owner_membership.id)
        self.assertEqual(stored.status, OrganizationMembershipStatus.ACTIVE)

    def test_status_update_rejects_self_suspension(self) -> None:
        organization = self._create_organization("Acme")
        owner, owner_membership = self._create_owner(organization)
        self._make_second_owner(organization)

        self._authenticate(owner)

        response = self.client.patch(
            self._status_url(organization, owner_membership),
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 403)

        stored = self._reload_membership(owner_membership.id)
        self.assertEqual(stored.status, OrganizationMembershipStatus.ACTIVE)

    def test_status_update_rejects_invalid_status(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        self.db.commit()

        self._authenticate(owner)

        for invalid in ("pending", "invited", "ACTIVE", "deleted", ""):
            with self.subTest(status=invalid):
                response = self.client.patch(
                    self._status_url(organization, member),
                    json={"status": invalid},
                )

                self.assertEqual(response.status_code, 422)

        stored = self._reload_membership(member.id)
        self.assertEqual(stored.status, OrganizationMembershipStatus.ACTIVE)

    def test_status_update_rejects_unknown_field(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            self._status_url(organization, member),
            json={"status": "suspended", "role": "admin"},
        )

        self.assertEqual(response.status_code, 422)

    def test_status_update_is_idempotent(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        self.db.commit()

        self._authenticate(owner)

        first = self.client.patch(
            self._status_url(organization, member),
            json={"status": "suspended"},
        )
        second = self.client.patch(
            self._status_url(organization, member),
            json={"status": "suspended"},
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertIn("already suspended", second.json()["message"])

    def test_status_update_requires_members_manage(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )

        actor = self._create_user("viewer@example.com")
        self._create_membership(
            actor,
            organization,
            role_name="viewer",
            permission_names=["members.view"],
        )
        self.db.commit()

        self._authenticate(actor)

        response = self.client.patch(
            self._status_url(organization, member),
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 403)

    def test_status_update_requires_authentication(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        self.db.commit()

        self.client.cookies.clear()

        response = self.client.patch(
            self._status_url(organization, member),
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 401)

    def test_status_update_denied_without_membership(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        outsider = self._create_user("outsider@example.com")
        self.db.commit()

        self._authenticate(outsider)

        response = self.client.patch(
            self._status_url(organization, member),
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 403)

    def test_status_update_denied_for_suspended_organization(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        self.db.commit()

        organization.status = OrganizationStatus.SUSPENDED
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            self._status_url(organization, member),
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 403)

    def test_status_update_cannot_target_another_organization(self) -> None:
        organization = self._create_organization("Acme")
        other_organization = self._create_organization("Globex")

        owner, _ = self._create_owner(organization)
        outsider_membership = self._create_membership(
            self._create_user("outsider@example.com"),
            other_organization,
        )
        self.db.commit()

        self._authenticate(owner)

        response = self.client.patch(
            self._status_url(organization, outsider_membership),
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 404)

        stored = self._reload_membership(outsider_membership.id)
        self.assertEqual(stored.status, OrganizationMembershipStatus.ACTIVE)

    def test_status_update_reports_the_refreshed_member(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        reviewer_role = self._create_custom_role(organization, "Reviewer")
        member = self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        self.db.commit()

        self._authenticate(owner)

        self.client.patch(
            self._role_url(organization, member),
            json={"role_id": str(reviewer_role.id)},
        )

        response = self.client.patch(
            self._status_url(organization, member),
            json={"status": "suspended"},
        )

        self.assertEqual(response.status_code, 200)

        payload = response.json()["member"]

        self.assertEqual(payload["role_name"], "Reviewer")
        self.assertEqual(payload["membership_status"], "suspended")


if __name__ == "__main__":
    unittest.main()