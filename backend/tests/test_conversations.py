"""Comprehensive automated test suite for Module 16 — Conversations.

Verifies:
1. Unauthenticated requests are rejected with HTTP 401.
2. Missing organization membership or missing `documents.view` rejected with HTTP 403.
3. Multi-tenant isolation: cannot access foreign organization conversations.
4. Private ownership isolation: User cannot see, retrieve, rename, or delete another
   user's conversations within the same organization (HTTP 404 non-disclosure policy).
5. Listing conversations returns only caller's own conversations, ordered by `updated_at` DESC.
6. Pagination support (`skip`, `limit`, `total`).
7. Title defaulting, trimming, and validation (empty/whitespace fallback on create,
   validation error on empty update, length limit <= 255 chars).
8. Successful CRUD lifecycle (Create, Get, Update title, Delete).
9. Database cascade deletion on Organization and User removal.
10. Service error handling and rollback semantics.
"""

import time
import unittest
import uuid
from unittest.mock import MagicMock

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from app.models.conversation import Conversation, DEFAULT_CONVERSATION_TITLE, MAX_CONVERSATION_TITLE_LENGTH
from app.models.organization import Organization
from app.models.organization_membership import (
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.user import User
from app.services.conversation_service import ConversationService
from tests.members_test_support import (
    OrganizationApiTestCase,
    TestSessionLocal,
)


class TestConversationsApi(OrganizationApiTestCase):
    """API & Service test suite for Module 16 Conversations."""

    def _clear_test_data(self) -> None:
        """Wipe messages and conversations before organizations and users."""
        db = TestSessionLocal()
        try:
            db.execute(text("DELETE FROM chat_turn_idempotency"))
            db.execute(text("DELETE FROM messages"))
            db.execute(text("DELETE FROM conversations"))
            db.commit()
        finally:
            db.close()
        super()._clear_test_data()

    def setUp(self) -> None:
        super().setUp()
        # Create Org A
        self.org_a = self._create_organization("Org Alpha")
        self.user_1, self.mem_1 = self._create_owner(self.org_a, "user1@alpha.com")
        self.user_2 = self._create_user("user2@alpha.com")
        self.mem_2 = self._create_membership(self.user_2, self.org_a, "member")

        # Create Org B
        self.org_b = self._create_organization("Org Beta")
        self.user_b, self.mem_b = self._create_owner(self.org_b, "userb@beta.com")

        self.db.commit()

    # -------------------------------------------------------------------------
    # 1. Authentication
    # -------------------------------------------------------------------------

    def test_unauthenticated_requests_return_401(self):
        """Endpoints reject unauthenticated requests with HTTP 401."""
        self.client.cookies.clear()
        org_id = str(self.org_a.id)
        dummy_conv_id = str(uuid.uuid4())

        res_create = self.client.post(f"/organizations/{org_id}/conversations", json={})
        self.assertEqual(res_create.status_code, 401)

        res_list = self.client.get(f"/organizations/{org_id}/conversations")
        self.assertEqual(res_list.status_code, 401)

        res_get = self.client.get(f"/organizations/{org_id}/conversations/{dummy_conv_id}")
        self.assertEqual(res_get.status_code, 401)

        res_patch = self.client.patch(
            f"/organizations/{org_id}/conversations/{dummy_conv_id}",
            json={"title": "Updated Title"},
        )
        self.assertEqual(res_patch.status_code, 401)

        res_delete = self.client.delete(f"/organizations/{org_id}/conversations/{dummy_conv_id}")
        self.assertEqual(res_delete.status_code, 401)

    # -------------------------------------------------------------------------
    # 2. Authorization & Membership
    # -------------------------------------------------------------------------

    def test_non_member_cannot_access_conversations(self):
        """User who is not a member of the organization receives HTTP 403."""
        self._authenticate(self.user_b)  # Member of Org B, NOT Org A
        org_id = str(self.org_a.id)

        res = self.client.get(f"/organizations/{org_id}/conversations")
        self.assertEqual(res.status_code, 403)

        res_create = self.client.post(f"/organizations/{org_id}/conversations", json={})
        self.assertEqual(res_create.status_code, 403)

    def test_member_without_documents_view_permission_rejected(self):
        """A user whose role lacks documents.view permission receives HTTP 403."""
        # Create a custom role with no permissions
        custom_role = self._create_custom_role(
            self.org_a,
            "Restricted Role",
            permission_names=[],
        )
        restricted_user = self._create_user("restricted@alpha.com")
        self._create_membership(
            restricted_user,
            self.org_a,
            role_name="restricted",
            permission_names=[],
        )
        # Update membership organization_role_id
        from app.models.organization_membership import OrganizationMembership
        mem = self.db.query(OrganizationMembership).filter_by(
            user_id=restricted_user.id, organization_id=self.org_a.id
        ).one()
        mem.organization_role_id = custom_role.id
        self.db.commit()

        self._authenticate(restricted_user)
        org_id = str(self.org_a.id)

        res = self.client.get(f"/organizations/{org_id}/conversations")
        self.assertEqual(res.status_code, 403)

    # -------------------------------------------------------------------------
    # 3. Multi-Tenant Isolation
    # -------------------------------------------------------------------------

    def test_cross_tenant_isolation(self):
        """Conversations created in Org A cannot be accessed from Org B."""
        self._authenticate(self.user_1)
        res = self.client.post(
            f"/organizations/{self.org_a.id}/conversations",
            json={"title": "Alpha Strategy"},
        )
        self.assertEqual(res.status_code, 201)
        conv_id = res.json()["id"]

        # Authenticate as Org B owner and try to access via Org B route
        self._authenticate(self.user_b)
        res_get = self.client.get(f"/organizations/{self.org_b.id}/conversations/{conv_id}")
        self.assertEqual(res_get.status_code, 404)

        # Try to access via Org A route with User B
        res_get_a = self.client.get(f"/organizations/{self.org_a.id}/conversations/{conv_id}")
        self.assertEqual(res_get_a.status_code, 403)

    # -------------------------------------------------------------------------
    # 4. Private Ownership Isolation & Non-Disclosure (404)
    # -------------------------------------------------------------------------

    def test_private_ownership_isolation_and_non_disclosure(self):
        """User 2 cannot see, retrieve, rename, or delete User 1's conversation.
        Must return 404 (non-disclosure) rather than 403.
        """
        # User 1 creates a private conversation
        self._authenticate(self.user_1)
        res = self.client.post(
            f"/organizations/{self.org_a.id}/conversations",
            json={"title": "User 1 Secret Discussion"},
        )
        self.assertEqual(res.status_code, 201)
        conv_id = res.json()["id"]

        # User 2 logs in (same organization)
        self._authenticate(self.user_2)

        # User 2 lists conversations: should be empty
        res_list = self.client.get(f"/organizations/{self.org_a.id}/conversations")
        self.assertEqual(res_list.status_code, 200)
        self.assertEqual(res_list.json()["total"], 0)
        self.assertEqual(len(res_list.json()["conversations"]), 0)

        # User 2 tries to GET User 1's conversation -> 404 Not Found
        res_get = self.client.get(f"/organizations/{self.org_a.id}/conversations/{conv_id}")
        self.assertEqual(res_get.status_code, 404)
        self.assertIn("not found", res_get.json()["detail"].lower())

        # User 2 tries to PATCH User 1's conversation -> 404 Not Found
        res_patch = self.client.patch(
            f"/organizations/{self.org_a.id}/conversations/{conv_id}",
            json={"title": "Compromised Title"},
        )
        self.assertEqual(res_patch.status_code, 404)

        # User 2 tries to DELETE User 1's conversation -> 404 Not Found
        res_delete = self.client.delete(f"/organizations/{self.org_a.id}/conversations/{conv_id}")
        self.assertEqual(res_delete.status_code, 404)

        # Verify User 1's conversation still exists and title is unchanged
        self._authenticate(self.user_1)
        res_check = self.client.get(f"/organizations/{self.org_a.id}/conversations/{conv_id}")
        self.assertEqual(res_check.status_code, 200)
        self.assertEqual(res_check.json()["title"], "User 1 Secret Discussion")

    # -------------------------------------------------------------------------
    # 5. Title Validation & Normalization
    # -------------------------------------------------------------------------

    def test_title_defaults_and_whitespace_trimming_on_create(self):
        """Missing or whitespace-only title defaults to 'New Conversation', while valid titles are trimmed."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)

        # 1. Omitted title
        res1 = self.client.post(f"/organizations/{org_id}/conversations", json={})
        self.assertEqual(res1.status_code, 201)
        self.assertEqual(res1.json()["title"], DEFAULT_CONVERSATION_TITLE)

        # 2. None title
        res2 = self.client.post(f"/organizations/{org_id}/conversations", json={"title": None})
        self.assertEqual(res2.status_code, 201)
        self.assertEqual(res2.json()["title"], DEFAULT_CONVERSATION_TITLE)

        # 3. Whitespace-only title
        res3 = self.client.post(f"/organizations/{org_id}/conversations", json={"title": "   \n\t  "})
        self.assertEqual(res3.status_code, 201)
        self.assertEqual(res3.json()["title"], DEFAULT_CONVERSATION_TITLE)

        # 4. Valid title with surrounding whitespace
        res4 = self.client.post(
            f"/organizations/{org_id}/conversations",
            json={"title": "   Q3 Financial Performance Review   "},
        )
        self.assertEqual(res4.status_code, 201)
        self.assertEqual(res4.json()["title"], "Q3 Financial Performance Review")

    def test_title_length_validation(self):
        """Titles exceeding 255 characters are rejected with 422."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)

        too_long = "A" * (MAX_CONVERSATION_TITLE_LENGTH + 1)
        res = self.client.post(f"/organizations/{org_id}/conversations", json={"title": too_long})
        self.assertEqual(res.status_code, 422)

        # Create valid conversation, then attempt patch with too long title
        valid = self.client.post(f"/organizations/{org_id}/conversations", json={"title": "Valid"})
        conv_id = valid.json()["id"]

        res_patch = self.client.patch(
            f"/organizations/{org_id}/conversations/{conv_id}",
            json={"title": too_long},
        )
        self.assertEqual(res_patch.status_code, 422)

    def test_title_empty_update_rejected(self):
        """Updating title with empty or whitespace-only string is rejected with 422."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)

        conv = self.client.post(f"/organizations/{org_id}/conversations", json={"title": "Original"}).json()
        conv_id = conv["id"]

        # Empty string
        res1 = self.client.patch(f"/organizations/{org_id}/conversations/{conv_id}", json={"title": ""})
        self.assertEqual(res1.status_code, 422)

        # Whitespace-only string
        res2 = self.client.patch(f"/organizations/{org_id}/conversations/{conv_id}", json={"title": "    "})
        self.assertEqual(res2.status_code, 422)

    # -------------------------------------------------------------------------
    # 6. CRUD Lifecycle
    # -------------------------------------------------------------------------

    def test_conversation_full_crud_lifecycle(self):
        """Create, Read, Update, and Delete work seamlessly."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)

        # Create
        create_res = self.client.post(
            f"/organizations/{org_id}/conversations",
            json={"title": "Project Alpha Inception"},
        )
        self.assertEqual(create_res.status_code, 201)
        created_data = create_res.json()
        conv_id = created_data["id"]
        self.assertEqual(created_data["title"], "Project Alpha Inception")
        self.assertEqual(created_data["organization_id"], org_id)
        self.assertEqual(created_data["user_id"], str(self.user_1.id))
        self.assertIsNotNone(created_data["created_at"])
        self.assertIsNotNone(created_data["updated_at"])

        # Read single
        get_res = self.client.get(f"/organizations/{org_id}/conversations/{conv_id}")
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json()["id"], conv_id)
        self.assertEqual(get_res.json()["title"], "Project Alpha Inception")

        # Update title
        patch_res = self.client.patch(
            f"/organizations/{org_id}/conversations/{conv_id}",
            json={"title": "Project Alpha Roadmap (Revised)"},
        )
        self.assertEqual(patch_res.status_code, 200)
        self.assertEqual(patch_res.json()["title"], "Project Alpha Roadmap (Revised)")
        self.assertGreaterEqual(patch_res.json()["updated_at"], created_data["updated_at"])

        # Delete
        del_res = self.client.delete(f"/organizations/{org_id}/conversations/{conv_id}")
        self.assertEqual(del_res.status_code, 204)

        # Verify not found
        get_again = self.client.get(f"/organizations/{org_id}/conversations/{conv_id}")
        self.assertEqual(get_again.status_code, 404)

    # -------------------------------------------------------------------------
    # 7. Pagination and Ordering
    # -------------------------------------------------------------------------

    def test_pagination_and_ordering(self):
        """Conversations are ordered by updated_at DESC and correctly paginated."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)

        # Create 5 conversations
        created_ids = []
        for i in range(5):
            res = self.client.post(
                f"/organizations/{org_id}/conversations",
                json={"title": f"Conversation {i+1}"},
            )
            self.assertEqual(res.status_code, 201)
            created_ids.append(res.json()["id"])
            # Small delay to ensure distinct updated_at timestamps
            time.sleep(0.01)

        # List first page (limit=2, skip=0)
        page1 = self.client.get(f"/organizations/{org_id}/conversations?skip=0&limit=2").json()
        self.assertEqual(page1["total"], 5)
        self.assertEqual(len(page1["conversations"]), 2)
        self.assertEqual(page1["skip"], 0)
        self.assertEqual(page1["limit"], 2)
        # Most recent should be Conversation 5
        self.assertEqual(page1["conversations"][0]["id"], created_ids[4])
        self.assertEqual(page1["conversations"][1]["id"], created_ids[3])

        # List second page (limit=2, skip=2)
        page2 = self.client.get(f"/organizations/{org_id}/conversations?skip=2&limit=2").json()
        self.assertEqual(page2["total"], 5)
        self.assertEqual(len(page2["conversations"]), 2)
        self.assertEqual(page2["conversations"][0]["id"], created_ids[2])
        self.assertEqual(page2["conversations"][1]["id"], created_ids[1])

        # List third page (limit=2, skip=4)
        page3 = self.client.get(f"/organizations/{org_id}/conversations?skip=4&limit=2").json()
        self.assertEqual(len(page3["conversations"]), 1)
        self.assertEqual(page3["conversations"][0]["id"], created_ids[0])

        # Now touch Conversation 1 with a patch
        time.sleep(0.02)
        self.client.patch(
            f"/organizations/{org_id}/conversations/{created_ids[0]}",
            json={"title": "Conversation 1 Bumped"},
        )

        # Now Conversation 1 should be at the very top of the list!
        refreshed_page1 = self.client.get(f"/organizations/{org_id}/conversations?skip=0&limit=1").json()
        self.assertEqual(refreshed_page1["conversations"][0]["id"], created_ids[0])
        self.assertEqual(refreshed_page1["conversations"][0]["title"], "Conversation 1 Bumped")

    # -------------------------------------------------------------------------
    # 8. Database Cascades
    # -------------------------------------------------------------------------

    def test_cascade_delete_on_organization_removal(self):
        """Deleting an organization removes all its conversations via DB cascade."""
        self._authenticate(self.user_1)
        res = self.client.post(
            f"/organizations/{self.org_a.id}/conversations",
            json={"title": "Cascade Org Test"},
        )
        conv_id = uuid.UUID(res.json()["id"])

        # Directly delete org in DB session
        db = TestSessionLocal()
        try:
            org = db.get(Organization, self.org_a.id)
            db.delete(org)
            db.commit()

            # Verify conversation was deleted by cascade
            conv = db.get(Conversation, conv_id)
            self.assertIsNone(conv)
        finally:
            db.close()

    def test_cascade_delete_on_user_removal(self):
        """Deleting a user removes all their conversations via DB cascade."""
        self._authenticate(self.user_2)
        res = self.client.post(
            f"/organizations/{self.org_a.id}/conversations",
            json={"title": "Cascade User Test"},
        )
        conv_id = uuid.UUID(res.json()["id"])

        # Directly delete user in DB session
        db = TestSessionLocal()
        try:
            user = db.get(User, self.user_2.id)
            db.delete(user)
            db.commit()

            # Verify conversation was deleted by cascade
            conv = db.get(Conversation, conv_id)
            self.assertIsNone(conv)
        finally:
            db.close()

    # -------------------------------------------------------------------------
    # 9. Service Error Rollback Semantics
    # -------------------------------------------------------------------------

    def test_service_rollback_on_commit_failure(self):
        """ConversationService rolls back transaction and raises HTTPException 500 if db.commit() raises an error."""
        from fastapi import HTTPException
        from app.schemas.conversation import ConversationCreate

        mock_db = MagicMock()
        mock_db.scalar.return_value = MagicMock()
        mock_db.commit.side_effect = SQLAlchemyError("Simulated DB write failure")

        service = ConversationService(db=mock_db)

        with self.assertRaises(HTTPException) as ctx:
            service.create_conversation(
                organization_id=self.org_a.id,
                user_id=self.user_1.id,
                data=ConversationCreate(title="Rollback Test"),
            )

        self.assertEqual(ctx.exception.status_code, 500)
        self.assertIn("failed to create conversation", ctx.exception.detail.lower())
        mock_db.rollback.assert_called_once()


if __name__ == "__main__":
    unittest.main()
