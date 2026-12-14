"""Tests for the organization invitations API.

The endpoints under test are:

    POST /organizations/{organization_id}/invitations
    GET  /organizations/{organization_id}/invitations
    POST /organizations/{organization_id}/invitations/{id}/revoke
    POST /organizations/invitations/accept

Acceptance is the only organization-independent endpoint in the module: the
person accepting is by definition not yet a member of the inviting organization,
so it authenticates with `get_current_user` alone and takes the organization from
the invitation row.

Delivery is always intercepted. The raw token exists only in the emailed URL, so
capturing that call is both how these tests stay offline and how they obtain a
token to act with without ever reading it back out of the database.
"""

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

try:
    from tests.members_test_support import (
        SEND_INVITATION_EMAIL,
        OrganizationApiTestCase,
        TestSessionLocal,
    )
except ImportError:
    from members_test_support import (
        SEND_INVITATION_EMAIL,
        OrganizationApiTestCase,
        TestSessionLocal,
    )

from app.core.config import settings
from app.core.tokens import hash_token
from app.models.organization import OrganizationStatus
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import OrganizationMembershipStatus
from app.models.user import User
from app.services.email_service import EmailServiceError


def _token_from(mock_send) -> str:
    """Pull the raw acceptance token out of the captured email call."""
    url = mock_send.call_args.kwargs["invitation_url"]

    return parse_qs(urlparse(url).query)["token"][0]


class InvitationTestCase(OrganizationApiTestCase):
    def _invitations_url(self, organization) -> str:
        return f"/organizations/{organization.id}/invitations"

    def _revoke_url(self, organization, invitation) -> str:
        invitation_id = (
            invitation.id
            if hasattr(invitation, "id")
            else invitation["id"]
        )

        return f"/organizations/{organization.id}/invitations/{invitation_id}/revoke"

    def _manager(self, organization, email: str = "admin@example.com"):
        """A member holding `members.manage` but not the owner role.

        Idempotent per test: several cases call `_issue` more than once, and a
        second manager with the same address would trip the global unique index
        on `users.email` before the assertion under test ever ran.
        """
        existing = self.db.query(User).filter_by(email=email).one_or_none()

        if existing is not None:
            return existing

        manager = self._create_user(email)

        self._create_membership(
            manager,
            organization,
            role_name="admin",
            permission_names=["members.view", "members.manage"],
        )
        self.db.commit()

        return manager

    def _issue(
        self,
        organization,
        role,
        email: str = "invitee@example.com",
        actor=None,
        expires_in_days: int | None = None,
    ):
        """Create an invitation through the API and return the raw token."""
        actor = actor or self._manager(organization)
        self._authenticate(actor)

        payload = {"email": email, "role_id": str(role.id)}

        if expires_in_days is not None:
            payload["expires_in_days"] = expires_in_days

        with self._capture_invitation_email() as mock_send:
            response = self.client.post(
                self._invitations_url(organization),
                json=payload,
            )

        token = None

        if response.status_code == 201:
            token = _token_from(mock_send)

        return response, token

    def _invitee(self, email: str = "invitee@example.com"):
        """A verified, registered user who is not yet in the organization."""
        existing = self.db.query(User).filter_by(email=email).one_or_none()

        if existing is not None:
            return existing

        user = self._create_user(email)
        self.db.commit()

        return user

    def _backdate_expiry(self, invitation_id, days: int = -1) -> None:
        """Move an invitation's expiry into the past, bypassing the API.

        Expiry is a write-only field from the client's point of view, so the
        only way to test the rejected case is to reach past the API.
        """
        db = TestSessionLocal()

        try:
            invitation = db.get(OrganizationInvitation, invitation_id)
            invitation.expires_at = datetime.now(timezone.utc) + timedelta(days=days)
            db.commit()
        finally:
            db.close()

    def _accept(self, token: str, user):
        self._authenticate(user)

        return self.client.post(
            "/organizations/invitations/accept",
            json={"token": token},
        )


class InvitationCreationTests(InvitationTestCase):
    def test_owner_can_create_invitation(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        self._authenticate(owner)

        with self._capture_invitation_email() as mock_send:
            response = self.client.post(
                self._invitations_url(organization),
                json={
                    "email": "Invitee@Example.com",
                    "role_id": str(viewer_role.id),
                },
            )

        self.assertEqual(response.status_code, 201)

        payload = response.json()

        self.assertIn("invitation", payload)
        self.assertEqual(payload["invitation"]["email"], "invitee@example.com")
        self.assertEqual(payload["invitation"]["role_name"], "viewer")
        self.assertEqual(payload["invitation"]["role_id"], str(viewer_role.id))
        self.assertEqual(payload["invitation"]["state"], "pending")
        self.assertIsNone(payload["invitation"]["accepted_at"])
        self.assertIsNone(payload["invitation"]["revoked_at"])

        # The invitation email is delivered through the existing Gmail SMTP
        # service, addressed to the normalized address.
        self.assertEqual(mock_send.call_count, 1)
        self.assertEqual(
            mock_send.call_args.kwargs["recipient"],
            "invitee@example.com",
        )
        self.assertEqual(
            mock_send.call_args.kwargs["organization_name"],
            organization.name,
        )

    def test_invitation_can_offer_a_custom_role(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        reviewer_role = self._create_custom_role(
            organization,
            "Reviewer",
            ["documents.review"],
        )
        self.db.commit()

        response, _ = self._issue(organization, reviewer_role)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["invitation"]["role_name"], "Reviewer")
        self.assertFalse(response.json()["invitation"]["role_is_system"])

    def test_invitation_rejects_role_from_another_organization(self) -> None:
        organization = self._create_organization("Acme")
        other_organization = self._create_organization("Globex")

        self._create_owner(organization)
        foreign_role = self._create_custom_role(other_organization, "Foreign")
        self.db.commit()

        response, _ = self._issue(organization, foreign_role)

        self.assertEqual(response.status_code, 404)

    def test_invitation_rejects_unknown_role(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        self.db.commit()

        self._authenticate(self._manager(organization))

        response = self.client.post(
            self._invitations_url(organization),
            json={
                "email": "invitee@example.com",
                "role_id": "1b3f0d1a-0000-4000-8000-000000000000",
            },
        )

        self.assertEqual(response.status_code, 404)

    def test_invitation_rejects_invalid_email(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        self._authenticate(self._manager(organization))

        invalid_addresses = [
            "not-an-email",
            "a@",
            "@b.com",
            "a b@example.com",
            "a@b",
            "a@@b.com",
            "",
        ]

        # Delivery is stubbed even though every address below is invalid, so a
        # validator regression surfaces as a 422 rather than a real SMTP attempt.
        with self._capture_invitation_email():
            for invalid in invalid_addresses:
                with self.subTest(email=invalid):
                    response = self.client.post(
                        self._invitations_url(organization),
                        json={
                            "email": invalid,
                            "role_id": str(viewer_role.id),
                        },
                    )

                    self.assertEqual(response.status_code, 422)

    def test_invitation_rejects_unknown_field(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        self._authenticate(self._manager(organization))

        # `role` is the deprecated invitation enum. It is not part of this
        # contract, so sending it must not silently set an authoritative role.
        response = self.client.post(
            self._invitations_url(organization),
            json={
                "email": "invitee@example.com",
                "role_id": str(viewer_role.id),
                "role": "admin",
            },
        )

        self.assertEqual(response.status_code, 422)

    def test_invitation_token_is_stored_hashed_and_never_returned(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        response, token = self._issue(organization, viewer_role, actor=owner)

        self.assertEqual(response.status_code, 201)
        self.assertTrue(token)

        stored = self._reload_invitation(response.json()["invitation"]["id"])

        # Only the hash is persisted, and the raw token is not echoed back.
        self.assertEqual(stored.token_hash, hash_token(token))
        self.assertNotEqual(stored.token_hash, token)
        self.assertNotIn(token, response.text)

    def test_invitation_expiration_is_bounded_by_configuration(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        # A caller may shorten an invitation but never extend it past the
        # configured maximum.
        response, _ = self._issue(
            organization,
            viewer_role,
            expires_in_days=3650,
        )

        self.assertEqual(response.status_code, 201)

        stored = self._reload_invitation(response.json()["invitation"]["id"])

        configured = settings.invitation_token_expire_days
        self.assertLessEqual(
            stored.expires_at,
            stored.created_at + timedelta(days=configured, hours=1),
        )

    def test_invitation_rejects_non_positive_expiration(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        self._authenticate(self._manager(organization))

        for invalid in (0, -1):
            with self.subTest(days=invalid):
                response = self.client.post(
                    self._invitations_url(organization),
                    json={
                        "email": "invitee@example.com",
                        "role_id": str(viewer_role.id),
                        "expires_in_days": invalid,
                    },
                )

                self.assertEqual(response.status_code, 422)

    def test_duplicate_live_invitation_is_a_conflict(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        first, _ = self._issue(organization, viewer_role)
        self.assertEqual(first.status_code, 201)

        second, _ = self._issue(organization, viewer_role)

        self.assertEqual(second.status_code, 409)

    def test_duplicate_message_does_not_disclose_registration_status(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        first, _ = self._issue(organization, viewer_role)
        self.assertEqual(first.status_code, 201)

        second, _ = self._issue(organization, viewer_role)

        detail = second.json()["detail"].lower()

        # The same conflict is reported whether or not the address has an
        # account, so the endpoint cannot be used to enumerate users.
        self.assertNotIn("registered", detail)
        self.assertNotIn("account", detail)
        self.assertNotIn("user", detail)

    def test_invitation_is_allowed_again_after_revocation(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        first, _ = self._issue(organization, viewer_role, actor=owner)

        self._authenticate(owner)
        revoked = self.client.post(
            self._revoke_url(organization, first.json()["invitation"]),
        )
        self.assertEqual(revoked.status_code, 200)

        second, _ = self._issue(organization, viewer_role, actor=owner)

        self.assertEqual(second.status_code, 201)

    def test_invitation_after_acceptance_reports_the_existing_membership(
        self,
    ) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")

        invitee = self._invitee()
        _, token = self._issue(
            organization,
            viewer_role,
            email=invitee.email,
            actor=owner,
        )

        accepted = self._accept(token, invitee)
        self.assertEqual(accepted.status_code, 200)

        # The recipient is now an active member, so a further invitation for
        # the same address is refused for that reason rather than as a duplicate.
        again, _ = self._issue(
            organization,
            viewer_role,
            email=invitee.email,
            actor=owner,
        )

        self.assertEqual(again.status_code, 409)
        self.assertIn("already an active member", again.json()["detail"])

    def test_invitation_rejects_existing_active_member(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        self._create_membership(
            self._create_user("member@example.com"),
            organization,
        )
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        response, _ = self._issue(
            organization,
            viewer_role,
            email="member@example.com",
        )

        self.assertEqual(response.status_code, 409)

    def test_invitation_is_allowed_for_a_suspended_member(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        self._create_membership(
            self._create_user("suspended@example.com"),
            organization,
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        response, _ = self._issue(
            organization,
            viewer_role,
            email="suspended@example.com",
        )

        self.assertEqual(response.status_code, 201)

    def test_invitation_email_failure_returns_503(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        self._authenticate(owner)

        with patch(SEND_INVITATION_EMAIL) as mock_send:
            mock_send.side_effect = EmailServiceError("smtp down")

            response = self.client.post(
                self._invitations_url(organization),
                json={
                    "email": "invitee@example.com",
                    "role_id": str(viewer_role.id),
                },
            )

        self.assertEqual(response.status_code, 503)

        # The attempt is recorded so the administrator can see and revoke it,
        # exactly as registration records an account whose email never went out.
        listed = self.client.get(self._invitations_url(organization))

        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()["invitations"]), 1)

    def test_non_owner_manager_cannot_invite_as_owner(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        owner_role = self._ensure_system_role(organization, "owner")
        manager = self._manager(organization)

        response, _ = self._issue(
            organization,
            owner_role,
            actor=manager,
        )

        self.assertEqual(response.status_code, 403)

    def test_owner_can_invite_as_owner(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        owner_role = self._ensure_system_role(organization, "owner")

        response, _ = self._issue(organization, owner_role, actor=owner)

        self.assertEqual(response.status_code, 201)

    def test_invitation_requires_members_manage(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")

        actor = self._create_user("viewer@example.com")
        self._create_membership(
            actor,
            organization,
            role_name="viewer",
            permission_names=["members.view"],
        )
        self.db.commit()

        self._authenticate(actor)

        response = self.client.post(
            self._invitations_url(organization),
            json={
                "email": "invitee@example.com",
                "role_id": str(viewer_role.id),
            },
        )

        self.assertEqual(response.status_code, 403)

    def test_invitation_requires_authentication(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        self.client.cookies.clear()

        response = self.client.post(
            self._invitations_url(organization),
            json={
                "email": "invitee@example.com",
                "role_id": str(viewer_role.id),
            },
        )

        self.assertEqual(response.status_code, 401)

    def test_invitation_denied_without_membership(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        outsider = self._create_user("outsider@example.com")
        self.db.commit()

        self._authenticate(outsider)

        response = self.client.post(
            self._invitations_url(organization),
            json={
                "email": "invitee@example.com",
                "role_id": str(viewer_role.id),
            },
        )

        self.assertEqual(response.status_code, 403)

    def test_invitation_denied_for_suspended_membership(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")

        actor = self._create_user("suspended@example.com")
        self._create_membership(
            actor,
            organization,
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        self.db.commit()

        self._authenticate(actor)

        response = self.client.post(
            self._invitations_url(organization),
            json={
                "email": "invitee@example.com",
                "role_id": str(viewer_role.id),
            },
        )

        self.assertEqual(response.status_code, 403)

    def test_invitation_denied_for_removed_membership(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")

        actor = self._create_user("removed@example.com")
        self._create_membership(
            actor,
            organization,
            membership_status=OrganizationMembershipStatus.REMOVED,
        )
        self.db.commit()

        self._authenticate(actor)

        response = self.client.post(
            self._invitations_url(organization),
            json={
                "email": "invitee@example.com",
                "role_id": str(viewer_role.id),
            },
        )

        self.assertEqual(response.status_code, 403)

    def test_invitation_denied_for_inactive_organization(self) -> None:
        organization = self._create_organization(
            "Acme",
            organization_status=OrganizationStatus.INACTIVE,
        )
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        self._authenticate(owner)

        response = self.client.post(
            self._invitations_url(organization),
            json={
                "email": "invitee@example.com",
                "role_id": str(viewer_role.id),
            },
        )

        self.assertEqual(response.status_code, 403)

    def test_invitation_denied_for_suspended_organization(self) -> None:
        organization = self._create_organization(
            "Acme",
            organization_status=OrganizationStatus.SUSPENDED,
        )
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        self._authenticate(owner)

        response = self.client.post(
            self._invitations_url(organization),
            json={
                "email": "invitee@example.com",
                "role_id": str(viewer_role.id),
            },
        )

        self.assertEqual(response.status_code, 403)


class InvitationListingTests(InvitationTestCase):
    def test_invitation_list_reports_every_state(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        pending, _ = self._issue(organization, viewer_role, actor=owner)
        self.assertEqual(pending.status_code, 201)

        revoked, _ = self._issue(
            organization,
            viewer_role,
            email="revoked@example.com",
            actor=owner,
        )
        self._authenticate(owner)
        self.client.post(
            self._revoke_url(organization, revoked.json()["invitation"]),
        )

        expired, _ = self._issue(
            organization,
            viewer_role,
            email="expired@example.com",
            actor=owner,
        )
        self._backdate_expiry(expired.json()["invitation"]["id"])

        accepted, token = self._issue(
            organization,
            viewer_role,
            email="accepted@example.com",
            actor=owner,
        )
        invitee = self._create_user("accepted@example.com")
        self.db.commit()
        self._accept(token, invitee)

        self._authenticate(owner)

        response = self.client.get(self._invitations_url(organization))

        self.assertEqual(response.status_code, 200)

        states = {
            invitation["email"]: invitation["state"]
            for invitation in response.json()["invitations"]
        }

        self.assertEqual(
            states,
            {
                "invitee@example.com": "pending",
                "revoked@example.com": "revoked",
                "expired@example.com": "expired",
                "accepted@example.com": "accepted",
            },
        )

    def test_invitation_list_exposes_the_inviter(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        self._issue(organization, viewer_role, actor=owner)

        self._authenticate(owner)

        response = self.client.get(self._invitations_url(organization))

        invitation = response.json()["invitations"][0]

        self.assertEqual(invitation["invited_by_email"], "owner@example.com")
        self.assertEqual(invitation["invited_by_user_id"], str(owner.id))

    def test_invitation_list_excludes_other_organizations(self) -> None:
        organization = self._create_organization("Acme")
        other_organization = self._create_organization("Globex")

        owner, _ = self._create_owner(organization)
        other_owner, _ = self._create_owner(
            other_organization,
            email="other-owner@example.com",
        )

        viewer_role = self._ensure_system_role(organization, "viewer")
        other_viewer_role = self._ensure_system_role(other_organization, "viewer")

        self._issue(organization, viewer_role, actor=owner)
        self._issue(
            other_organization,
            other_viewer_role,
            actor=other_owner,
        )

        self._authenticate(owner)

        response = self.client.get(self._invitations_url(organization))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [invitation["email"] for invitation in response.json()["invitations"]],
            ["invitee@example.com"],
        )

    def test_invitation_list_requires_members_manage(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)

        actor = self._create_user("viewer@example.com")
        self._create_membership(
            actor,
            organization,
            role_name="viewer",
            permission_names=["members.view"],
        )
        self.db.commit()

        self._authenticate(actor)

        response = self.client.get(self._invitations_url(organization))

        self.assertEqual(response.status_code, 403)

    def test_invitation_list_denied_without_membership(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        outsider = self._create_user("outsider@example.com")
        self.db.commit()

        self._authenticate(outsider)

        response = self.client.get(self._invitations_url(organization))

        self.assertEqual(response.status_code, 403)


class InvitationRevocationTests(InvitationTestCase):
    def test_manager_can_revoke_invitation(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")

        created, _ = self._issue(organization, viewer_role)
        self.assertEqual(created.status_code, 201)

        self._authenticate(self._manager(organization, email="revoker@example.com"))

        response = self.client.post(
            self._revoke_url(organization, created.json()["invitation"]),
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["invitation"]["state"], "revoked")
        self.assertIsNotNone(response.json()["invitation"]["revoked_at"])

        stored = self._reload_invitation(created.json()["invitation"]["id"])
        self.assertIsNotNone(stored.revoked_at)
        self.assertIsNone(stored.accepted_at)

    def test_revocation_does_not_delete_the_row(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")

        created, _ = self._issue(organization, viewer_role, actor=owner)

        self._authenticate(owner)
        self.client.post(
            self._revoke_url(organization, created.json()["invitation"]),
        )

        # Revocation stamps a timestamp; the attempt stays auditable.
        self.assertIsNotNone(
            self._reload_invitation(created.json()["invitation"]["id"])
        )

    def test_revoking_an_accepted_invitation_is_a_conflict(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")

        created, token = self._issue(organization, viewer_role, actor=owner)

        invitee = self._create_user("invitee@example.com")
        self.db.commit()
        self._accept(token, invitee)

        self._authenticate(owner)

        response = self.client.post(
            self._revoke_url(organization, created.json()["invitation"]),
        )

        self.assertEqual(response.status_code, 409)

    def test_revoke_unknown_invitation_returns_404(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        self.db.commit()

        self._authenticate(self._manager(organization))

        response = self.client.post(
            f"/organizations/{organization.id}"
            "/invitations/1b3f0d1a-0000-4000-8000-000000000000/revoke",
        )

        self.assertEqual(response.status_code, 404)

    def test_cannot_revoke_an_invitation_of_another_organization(self) -> None:
        organization = self._create_organization("Acme")
        other_organization = self._create_organization("Globex")

        owner, _ = self._create_owner(organization)
        other_owner, _ = self._create_owner(
            other_organization,
            email="other-owner@example.com",
        )

        viewer_role = self._ensure_system_role(organization, "viewer")
        other_viewer_role = self._ensure_system_role(other_organization, "viewer")

        foreign, _ = self._issue(
            other_organization,
            other_viewer_role,
            actor=other_owner,
        )
        self.assertEqual(foreign.status_code, 201)

        self._authenticate(owner)

        response = self.client.post(
            self._revoke_url(organization, foreign.json()["invitation"]),
        )

        self.assertEqual(response.status_code, 404)

        stored = self._reload_invitation(foreign.json()["invitation"]["id"])
        self.assertIsNone(stored.revoked_at)

    def test_revoke_requires_members_manage(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")

        created, _ = self._issue(organization, viewer_role, actor=owner)

        actor = self._create_user("viewer@example.com")
        self._create_membership(
            actor,
            organization,
            role_name="viewer",
            permission_names=["members.view"],
        )
        self.db.commit()

        self._authenticate(actor)

        response = self.client.post(
            self._revoke_url(organization, created.json()["invitation"]),
        )

        self.assertEqual(response.status_code, 403)

    def test_revoke_requires_authentication(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")

        created, _ = self._issue(organization, viewer_role)

        self.client.cookies.clear()

        response = self.client.post(
            self._revoke_url(organization, created.json()["invitation"]),
        )

        self.assertEqual(response.status_code, 401)


class InvitationAcceptanceTests(InvitationTestCase):
    def test_accepting_creates_an_active_membership(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        created, token = self._issue(organization, viewer_role, actor=owner)
        self.assertEqual(created.status_code, 201)

        invitee = self._invitee()

        response = self._accept(token, invitee)

        self.assertEqual(response.status_code, 200)

        payload = response.json()

        self.assertEqual(payload["organization_id"], str(organization.id))
        self.assertEqual(payload["organization_name"], organization.name)
        self.assertEqual(payload["role_name"], "viewer")
        self.assertEqual(payload["membership_status"], "active")
        self.assertFalse(payload["membership_reactivated"])
        self.assertEqual(self._count_memberships(invitee.id, organization.id), 1)

        invitation = self._reload_invitation(created.json()["invitation"]["id"])
        self.assertIsNotNone(invitation.accepted_at)

    def test_accepting_assigns_the_invited_custom_role(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        reviewer_role = self._create_custom_role(
            organization,
            "Reviewer",
            ["documents.review"],
        )
        self.db.commit()

        _, token = self._issue(organization, reviewer_role, actor=owner)

        response = self._accept(token, self._invitee())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["role_name"], "Reviewer")
        self.assertEqual(response.json()["role_id"], str(reviewer_role.id))

    def test_accepting_reactivates_a_removed_membership(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")

        invitee = self._invitee()
        removed = self._create_membership(
            invitee,
            organization,
            membership_status=OrganizationMembershipStatus.REMOVED,
        )
        self.db.commit()

        original_created_at = removed.created_at

        _, token = self._issue(
            organization,
            viewer_role,
            email=invitee.email,
            actor=owner,
        )

        response = self._accept(token, invitee)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["membership_reactivated"])
        self.assertEqual(response.json()["membership_status"], "active")

        # The unique (user_id, organization_id) constraint means the original
        # row is revived rather than duplicated, keeping its original join date.
        self.assertEqual(self._count_memberships(invitee.id, organization.id), 1)
        self.assertEqual(
            response.json()["joined_at"],
            original_created_at.isoformat(),
        )

    def test_accepting_reactivates_a_suspended_membership(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")

        invitee = self._invitee()
        suspended = self._create_membership(
            invitee,
            organization,
            membership_status=OrganizationMembershipStatus.SUSPENDED,
        )
        self.db.commit()

        _, token = self._issue(
            organization,
            viewer_role,
            email=invitee.email,
            actor=owner,
        )

        response = self._accept(token, invitee)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["membership_reactivated"])
        self.assertEqual(
            self._reload_membership(suspended.id).status,
            OrganizationMembershipStatus.ACTIVE,
        )

    def test_accepting_creates_membership_only_in_the_inviting_organization(
        self,
    ) -> None:
        organization = self._create_organization("Acme")
        other_organization = self._create_organization("Globex")

        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        _, token = self._issue(organization, viewer_role, actor=owner)

        invitee = self._invitee()
        self._accept(token, invitee)

        # The user belongs to exactly one organization afterwards.
        self.assertEqual(self._count_memberships(invitee.id, organization.id), 1)
        self.assertEqual(
            self._count_memberships(invitee.id, other_organization.id),
            0,
        )

    def test_accepting_preserves_membership_of_another_organization(self) -> None:
        organization = self._create_organization("Acme")
        other_organization = self._create_organization("Globex")

        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")

        invitee = self._invitee()
        other_membership = self._create_membership(invitee, other_organization)
        self.db.commit()

        _, token = self._issue(
            organization,
            viewer_role,
            email=invitee.email,
            actor=owner,
        )

        response = self._accept(token, invitee)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["membership_reactivated"])

        # The pre-existing membership elsewhere is untouched.
        stored_other = self._reload_membership(other_membership.id)
        self.assertEqual(stored_other.status, OrganizationMembershipStatus.ACTIVE)
        self.assertEqual(
            self._count_memberships(invitee.id, other_organization.id),
            1,
        )

    def test_accept_rejects_invalid_token(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        self.db.commit()

        response = self._accept("not-a-real-token", self._invitee())

        self.assertEqual(response.status_code, 400)

    def test_accept_rejects_empty_token(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        self.db.commit()

        self._authenticate(self._invitee())

        response = self.client.post(
            "/organizations/invitations/accept",
            json={"token": ""},
        )

        self.assertEqual(response.status_code, 422)

    def test_accept_rejects_expired_token(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        created, token = self._issue(organization, viewer_role, actor=owner)
        self._backdate_expiry(created.json()["invitation"]["id"])

        invitee = self._invitee()

        response = self._accept(token, invitee)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(self._count_memberships(invitee.id, organization.id), 0)

    def test_accept_rejects_revoked_token(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        created, token = self._issue(organization, viewer_role, actor=owner)

        self._authenticate(owner)
        self.client.post(
            self._revoke_url(organization, created.json()["invitation"]),
        )

        invitee = self._invitee()

        response = self._accept(token, invitee)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(self._count_memberships(invitee.id, organization.id), 0)

    def test_accept_rejects_already_accepted_token(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        _, token = self._issue(organization, viewer_role, actor=owner)

        invitee = self._invitee()

        first = self._accept(token, invitee)
        self.assertEqual(first.status_code, 200)

        second = self._accept(token, invitee)

        # The row lock in `get_invitation_by_token` serialises acceptances, so a
        # replay is refused rather than creating a second membership.
        self.assertEqual(second.status_code, 400)
        self.assertIn("already been accepted", second.json()["detail"])
        self.assertEqual(self._count_memberships(invitee.id, organization.id), 1)

    def test_accept_rejects_email_mismatch(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        _, token = self._issue(organization, viewer_role, actor=owner)

        stranger = self._invitee("stranger@example.com")

        response = self._accept(token, stranger)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(self._count_memberships(stranger.id, organization.id), 0)

    def test_accept_requires_authentication(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        viewer_role = self._ensure_system_role(organization, "viewer")
        self.db.commit()

        _, token = self._issue(organization, viewer_role, actor=owner)

        self.client.cookies.clear()

        response = self.client.post(
            "/organizations/invitations/accept",
            json={"token": token},
        )

        self.assertEqual(response.status_code, 401)

    def test_accept_rejects_unknown_field(self) -> None:
        organization = self._create_organization("Acme")
        self._create_owner(organization)
        self.db.commit()

        self._authenticate(self._invitee())

        response = self.client.post(
            "/organizations/invitations/accept",
            json={"token": "abc", "organization_id": str(organization.id)},
        )

        self.assertEqual(response.status_code, 422)


class InvitationRoleDeletionTests(InvitationTestCase):
    """A role still offered by an invitation must not be deletable.

    `organization_invitations.organization_role_id` is an `ON DELETE CASCADE`
    foreign key, so without this guard deleting the role would silently destroy
    pending invitations along with their tokens.
    """

    def test_role_with_a_pending_invitation_cannot_be_deleted(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        reviewer_role = self._create_custom_role(organization, "Reviewer")
        self.db.commit()

        created, _ = self._issue(organization, reviewer_role, actor=owner)
        self.assertEqual(created.status_code, 201)

        self._authenticate(owner)

        response = self.client.delete(
            f"/organizations/{organization.id}/roles/{reviewer_role.id}",
        )

        self.assertEqual(response.status_code, 409)

        listed = self.client.get(self._invitations_url(organization))
        self.assertEqual(
            len(listed.json()["invitations"]),
            1,
        )

    def test_role_becomes_deletable_after_the_invitation_is_revoked(self) -> None:
        organization = self._create_organization("Acme")
        owner, _ = self._create_owner(organization)
        reviewer_role = self._create_custom_role(organization, "Reviewer")
        self.db.commit()

        created, _ = self._issue(organization, reviewer_role, actor=owner)

        self._authenticate(owner)
        self.client.post(
            self._revoke_url(organization, created.json()["invitation"]),
        )

        response = self.client.delete(
            f"/organizations/{organization.id}/roles/{reviewer_role.id}",
        )

        self.assertEqual(response.status_code, 200)


if __name__ == "__main__":
    unittest.main()