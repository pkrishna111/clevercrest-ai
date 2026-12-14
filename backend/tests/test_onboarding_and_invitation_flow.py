"""Integration tests for the corrected user onboarding, invitation acceptance, and RBAC authorization flow.

Verifies:
1. Public invitation details endpoint (/organizations/invitations/details?token=...)
2. Invitation-aware registration: user is created without creating a duplicate organization
3. Email matching and token validity enforcement during registration
4. Full acceptance lifecycle: email verification, login, invitation acceptance, and member discovery
5. RBAC boundaries: verified distinction between Owner and invited Member on departments and organization management
"""

import os
import sys
import unittest
import uuid
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

# Ensure tests directory is on sys.path when executed directly
TESTS_DIR = os.path.dirname(__file__)
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

from members_test_support import (
    SEND_INVITATION_EMAIL,
    OrganizationApiTestCase,
    TestSessionLocal,
)

from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User

SEND_VERIFICATION_MOCK = "app.api.routes.auth.email_service.send_verification_email"


def _token_from(mock_send) -> str:
    """Extract the raw acceptance token from the mocked invitation email."""
    url = mock_send.call_args.kwargs["invitation_url"]
    return parse_qs(urlparse(url).query)["token"][0]


class OnboardingAndInvitationFlowTests(OrganizationApiTestCase):
    def _issue_invitation(
        self,
        organization,
        role,
        email="invitee@example.com",
        actor=None,
    ):
        if actor is None:
            actor, _ = self._create_owner(
                organization, email=f"owner_{uuid.uuid4().hex[:6]}@example.com"
            )
        self._authenticate(actor)

        with self._capture_invitation_email() as mock_send:
            response = self.client.post(
                f"/organizations/{organization.id}/invitations",
                json={"email": email, "role_id": str(role.id)},
            )

        self.assertEqual(response.status_code, 201)
        raw_token = _token_from(mock_send)
        return raw_token, actor

    def test_public_invitation_details_endpoint(self) -> None:
        org = self._create_organization("Acme Corp")
        member_role = self._ensure_system_role(org, "member")
        self.db.commit()

        raw_token, owner = self._issue_invitation(
            org, member_role, "colleague@example.com"
        )

        # Unauthenticated client calls details endpoint
        self.client.cookies.clear()
        response = self.client.get(
            f"/organizations/invitations/details?token={raw_token}"
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["organization_name"], "Acme Corp")
        self.assertEqual(data["email"], "colleague@example.com")
        self.assertEqual(data["role_name"], "member")
        self.assertTrue(data["role_is_system"])

        # Invalid token returns 400
        bad_res = self.client.get("/organizations/invitations/details?token=invalid_token_12345")
        self.assertEqual(bad_res.status_code, 400)

    def test_registration_with_invitation_token_does_not_create_organization(self) -> None:
        org = self._create_organization("Acme Corp")
        member_role = self._ensure_system_role(org, "member")
        self.db.commit()

        initial_org_count = self.db.query(Organization).count()
        raw_token, _ = self._issue_invitation(
            org, member_role, "newuser@example.com"
        )

        # Register with invitation token without organization_name
        self.client.cookies.clear()
        with patch(SEND_VERIFICATION_MOCK):
            response = self.client.post(
                "/auth/register",
                json={
                    "first_name": "New",
                    "last_name": "User",
                    "email": "newuser@example.com",
                    "password": "Password123!",
                    "invitation_token": raw_token,
                },
            )

        self.assertEqual(response.status_code, 201)

        # Check DB directly
        db = TestSessionLocal()
        new_user = db.query(User).filter_by(email="newuser@example.com").one()
        user_id = new_user.id

        # CRITICAL ASSERTIONS:
        # 1. No extra organization was created
        current_org_count = db.query(Organization).count()
        self.assertEqual(current_org_count, initial_org_count)

        # 2. No membership exists yet (they must verify email & accept)
        membership_count = (
            db.query(OrganizationMembership)
            .filter_by(user_id=user_id)
            .count()
        )
        self.assertEqual(membership_count, 0)
        db.close()

    def test_registration_with_mismatched_email_rejected(self) -> None:
        org = self._create_organization("Acme Corp")
        member_role = self._ensure_system_role(org, "member")
        self.db.commit()

        raw_token, _ = self._issue_invitation(
            org, member_role, "intended@example.com"
        )

        self.client.cookies.clear()
        response = self.client.post(
            "/auth/register",
            json={
                "first_name": "Wrong",
                "last_name": "Person",
                "email": "wrongperson@example.com",
                "password": "Password123!",
                "invitation_token": raw_token,
            },
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("This invitation was issued to a different email address", response.json()["detail"])

    def test_registration_with_invalid_invitation_token_rejected(self) -> None:
        self.client.cookies.clear()
        response = self.client.post(
            "/auth/register",
            json={
                "first_name": "Random",
                "last_name": "Person",
                "email": "random@example.com",
                "password": "Password123!",
                "invitation_token": "nonexistent_token_value",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Invalid or expired invitation link", response.json()["detail"])

    def test_full_acceptance_and_rbac_boundaries(self) -> None:
        # 1. Create org Acme and Owner
        org = self._create_organization("Acme Corp")
        owner, _ = self._create_owner(org, email="acme_owner@example.com")
        member_role = self._ensure_system_role(org, "member")
        self.db.commit()

        # 2. Owner invites a new user with 'member' role
        raw_token, _ = self._issue_invitation(
            org, member_role, "member_user@example.com", actor=owner
        )

        # 3. User registers with invitation_token
        self.client.cookies.clear()
        with patch(SEND_VERIFICATION_MOCK):
            reg_res = self.client.post(
                "/auth/register",
                json={
                    "first_name": "Member",
                    "last_name": "User",
                    "email": "member_user@example.com",
                    "password": "Password123!",
                    "invitation_token": raw_token,
                },
            )
        self.assertEqual(reg_res.status_code, 201)

        # 4. User verifies email
        db = TestSessionLocal()
        user = db.query(User).filter_by(email="member_user@example.com").one()
        user.is_email_verified = True
        db.commit()
        db.close()

        # 5. User logs in
        login_res = self.client.post(
            "/auth/login",
            json={"email": "member_user@example.com", "password": "Password123!"},
        )
        self.assertEqual(login_res.status_code, 200)

        # 6. User accepts invitation
        accept_res = self.client.post(
            "/organizations/invitations/accept",
            json={"token": raw_token},
        )
        self.assertEqual(accept_res.status_code, 200)
        accept_data = accept_res.json()
        self.assertEqual(accept_data["organization_name"], "Acme Corp")
        self.assertEqual(accept_data["role_name"], "member")

        # 7. Member can list organizations and sees Acme Corp as Member
        orgs_res = self.client.get("/organizations")
        self.assertEqual(orgs_res.status_code, 200)
        user_orgs = orgs_res.json()["organizations"]
        self.assertEqual(len(user_orgs), 1)
        self.assertEqual(user_orgs[0]["name"], "Acme Corp")
        self.assertEqual(user_orgs[0]["role_name"], "member")

        # 8. Owner views member list: member_user appears!
        self._authenticate(owner)
        members_res = self.client.get(f"/organizations/{org.id}/members")
        self.assertEqual(members_res.status_code, 200)
        member_emails = [m["email"] for m in members_res.json()["members"]]
        self.assertIn("member_user@example.com", member_emails)

        # 9. Verify RBAC for Owner:
        # Owner can view departments
        dept_list = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(dept_list.status_code, 200)

        # Owner can create department (departments.manage)
        dept_create = self.client.post(
            f"/organizations/{org.id}/departments",
            json={"name": "Engineering", "description": "Core tech team"},
        )
        self.assertEqual(dept_create.status_code, 201)

        # Owner can update organization profile (organization.manage)
        org_patch = self.client.patch(
            f"/organizations/{org.id}",
            json={"description": "Updated Acme Corp Description"},
        )
        self.assertEqual(org_patch.status_code, 200)

        # 10. Verify RBAC for Member User:
        member_user_db = self.db.query(User).filter_by(email="member_user@example.com").one()
        self._authenticate(member_user_db)

        # Member CAN view departments (departments.view)
        member_dept_list = self.client.get(f"/organizations/{org.id}/departments")
        self.assertEqual(member_dept_list.status_code, 200)
        self.assertEqual(len(member_dept_list.json()["departments"]), 1)
        self.assertEqual(member_dept_list.json()["departments"][0]["name"], "Engineering")

        # Member CANNOT create departments (403 Forbidden - requires departments.manage)
        member_dept_create = self.client.post(
            f"/organizations/{org.id}/departments",
            json={"name": "Forbidden Dept", "description": "Should fail"},
        )
        self.assertEqual(member_dept_create.status_code, 403)

        # Member CANNOT update organization profile (403 Forbidden - requires organization.manage)
        member_org_patch = self.client.patch(
            f"/organizations/{org.id}",
            json={"description": "Hacked Description"},
        )
        self.assertEqual(member_org_patch.status_code, 403)

        # Member CANNOT suspend organization (403 Forbidden - requires Owner)
        member_org_suspend = self.client.patch(
            f"/organizations/{org.id}/status",
            json={"status": "suspended"},
        )
        self.assertEqual(member_org_suspend.status_code, 403)

    def test_authenticated_pending_invitation_discovery_and_acceptance_by_id(self) -> None:
        """Verified user can discover pending invitations addressed to their email and accept by ID."""
        org = self._create_organization("Discovery Corp")
        admin_role = self._ensure_system_role(org, "admin")
        self.db.commit()

        raw_token, owner = self._issue_invitation(
            org, admin_role, "pending_admin@example.com"
        )

        # Create user account and verify email
        user = self._create_user(email="pending_admin@example.com")
        self.db.commit()
        self._authenticate(user)

        # 1. Discover pending invitations
        pending_res = self.client.get("/organizations/invitations/my-pending")
        self.assertEqual(pending_res.status_code, 200)
        pending_list = pending_res.json()["invitations"]
        self.assertEqual(len(pending_list), 1)
        invitation_info = pending_list[0]
        self.assertEqual(invitation_info["organization_name"], "Discovery Corp")
        self.assertEqual(invitation_info["role_name"], "admin")
        self.assertEqual(invitation_info["invited_by_email"], owner.email)

        invitation_id = invitation_info["id"]

        # 2. Accept by ID endpoint
        accept_res = self.client.post(
            f"/organizations/invitations/{invitation_id}/accept"
        )
        self.assertEqual(accept_res.status_code, 200)
        self.assertEqual(accept_res.json()["role_name"], "admin")
        self.assertEqual(accept_res.json()["organization_name"], "Discovery Corp")

        # 3. Pending list is now empty
        empty_res = self.client.get("/organizations/invitations/my-pending")
        self.assertEqual(empty_res.status_code, 200)
        self.assertEqual(len(empty_res.json()["invitations"]), 0)

        # 4. User is an active Admin in Discovery Corp
        orgs_res = self.client.get("/organizations")
        self.assertEqual(orgs_res.status_code, 200)
        self.assertEqual(len(orgs_res.json()["organizations"]), 1)
        self.assertEqual(orgs_res.json()["organizations"][0]["role_name"], "admin")

    def test_accept_invitation_by_id_via_accept_endpoint_body(self) -> None:
        """Accept endpoint /organizations/invitations/accept accepts invitation_id in payload."""
        org = self._create_organization("Payload Corp")
        member_role = self._ensure_system_role(org, "member")
        self.db.commit()

        raw_token, owner = self._issue_invitation(
            org, member_role, "body_accept@example.com"
        )

        user = self._create_user(email="body_accept@example.com")
        self.db.commit()
        self._authenticate(user)

        pending_res = self.client.get("/organizations/invitations/my-pending")
        inv_id = pending_res.json()["invitations"][0]["id"]

        accept_res = self.client.post(
            "/organizations/invitations/accept",
            json={"invitation_id": inv_id},
        )
        self.assertEqual(accept_res.status_code, 200)
        self.assertEqual(accept_res.json()["role_name"], "member")


if __name__ == "__main__":
    unittest.main()

