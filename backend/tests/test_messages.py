"""Comprehensive automated test suite for Module 17 — Messages.

Verifies:
1. Unauthenticated requests are rejected with HTTP 401.
2. Missing organization membership or missing `documents.view` rejected with HTTP 403.
3. Multi-tenant isolation: cannot access messages in foreign organization conversations.
4. Private ownership isolation & non-disclosure: User cannot see, retrieve, or post
   messages in another user's conversation (HTTP 404 non-disclosure policy).
5. Cross-conversation isolation: message ID queried under wrong conversation ID returns 404.
6. Role spoofing prevention: user messages are strictly assigned role='user' regardless of request payload.
7. Content validation: empty, whitespace-only, and oversized (>50000 chars) content rejected with 422.
8. Chronological ordering (created_at ASC, id ASC) and pagination (skip, limit, total).
9. Assistant messages with grounded source citations persistence and retrieval.
10. Conversation updated_at timestamp is bumped when a message is added.
11. Database cascade deletion: deleting a conversation cascades to all its messages.
12. Service error handling and rollback semantics on database failure.
"""

from datetime import datetime, timezone
import time
import unittest
import uuid
from unittest.mock import MagicMock

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.models.conversation import Conversation
from app.models.message import (
    MAX_MESSAGE_CONTENT_LENGTH,
    Message,
    MessageRole,
)
from app.models.organization_membership import OrganizationMembership
from app.schemas.message import MessageCreate
from app.services.conversation_service import ConversationService
from app.services.message_service import MessageService
from tests.members_test_support import (
    OrganizationApiTestCase,
    TestSessionLocal,
)


class TestMessagesApi(OrganizationApiTestCase):
    """API & Service test suite for Module 17 Messages."""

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

        # Create conversation for User 1 in Org A
        conv_service = ConversationService(self.db)
        from app.schemas.conversation import ConversationCreate
        self.conv_1 = conv_service.create_conversation(
            organization_id=self.org_a.id,
            user_id=self.user_1.id,
            data=ConversationCreate(title="User 1 Main Discussion"),
        )

        self.db.commit()

    # -------------------------------------------------------------------------
    # 1. Authentication
    # -------------------------------------------------------------------------

    def test_unauthenticated_requests_return_401(self):
        """Endpoints reject unauthenticated requests with HTTP 401."""
        self.client.cookies.clear()
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)
        dummy_msg_id = str(uuid.uuid4())

        res_post = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/messages",
            json={"content": "Hello CleverCrest"},
        )
        self.assertEqual(res_post.status_code, 401)

        res_list = self.client.get(
            f"/organizations/{org_id}/conversations/{conv_id}/messages"
        )
        self.assertEqual(res_list.status_code, 401)

        res_get = self.client.get(
            f"/organizations/{org_id}/conversations/{conv_id}/messages/{dummy_msg_id}"
        )
        self.assertEqual(res_get.status_code, 401)

    # -------------------------------------------------------------------------
    # 2. Authorization & Membership
    # -------------------------------------------------------------------------

    def test_non_member_cannot_access_messages(self):
        """User who is not a member of the organization receives HTTP 403."""
        self._authenticate(self.user_b)  # Member of Org B, NOT Org A
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)

        res_list = self.client.get(
            f"/organizations/{org_id}/conversations/{conv_id}/messages"
        )
        self.assertEqual(res_list.status_code, 403)

        res_post = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/messages",
            json={"content": "Attempt by outsider"},
        )
        self.assertEqual(res_post.status_code, 403)

    def test_member_without_documents_view_permission_rejected(self):
        """A user whose role lacks documents.view permission receives HTTP 403."""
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
        mem = self.db.query(OrganizationMembership).filter_by(
            user_id=restricted_user.id, organization_id=self.org_a.id
        ).one()
        mem.organization_role_id = custom_role.id
        self.db.commit()

        self._authenticate(restricted_user)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)

        res = self.client.get(
            f"/organizations/{org_id}/conversations/{conv_id}/messages"
        )
        self.assertEqual(res.status_code, 403)

    # -------------------------------------------------------------------------
    # 3. Multi-Tenant Isolation
    # -------------------------------------------------------------------------

    def test_cross_tenant_message_isolation(self):
        """Accessing Org A conversation messages via Org B endpoint returns 404."""
        self._authenticate(self.user_b)
        conv_id = str(self.conv_1.id)

        # User B queries their own Org B, referencing User 1's Org A conversation
        res = self.client.get(
            f"/organizations/{self.org_b.id}/conversations/{conv_id}/messages"
        )
        self.assertEqual(res.status_code, 404)

    # -------------------------------------------------------------------------
    # 4. Private Ownership Isolation & Non-Disclosure (404)
    # -------------------------------------------------------------------------

    def test_private_ownership_isolation_and_non_disclosure(self):
        """User 2 cannot see, retrieve, or post messages in User 1's conversation (404)."""
        # User 1 posts a message
        self._authenticate(self.user_1)
        res_create = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{self.conv_1.id}/messages",
            json={"content": "Confidential internal report query"},
        )
        self.assertEqual(res_create.status_code, 201)
        msg_id = res_create.json()["id"]

        # User 2 logs in (member of same org)
        self._authenticate(self.user_2)

        # Attempt to list messages in User 1's conversation -> 404 Not Found
        res_list = self.client.get(
            f"/organizations/{self.org_a.id}/conversations/{self.conv_1.id}/messages"
        )
        self.assertEqual(res_list.status_code, 404)
        self.assertIn("not found", res_list.json()["detail"].lower())

        # Attempt to post a message in User 1's conversation -> 404 Not Found
        res_post = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{self.conv_1.id}/messages",
            json={"content": "Malicious injected query"},
        )
        self.assertEqual(res_post.status_code, 404)

        # Attempt to get the single message -> 404 Not Found
        res_get = self.client.get(
            f"/organizations/{self.org_a.id}/conversations/{self.conv_1.id}/messages/{msg_id}"
        )
        self.assertEqual(res_get.status_code, 404)

    # -------------------------------------------------------------------------
    # 5. Cross-Conversation Message Isolation
    # -------------------------------------------------------------------------

    def test_message_queried_under_wrong_conversation_returns_404(self):
        """A valid message ID queried under a different conversation ID returns 404."""
        self._authenticate(self.user_1)
        # Create second conversation for User 1
        conv_service = ConversationService(self.db)
        from app.schemas.conversation import ConversationCreate
        conv_2 = conv_service.create_conversation(
            organization_id=self.org_a.id,
            user_id=self.user_1.id,
            data=ConversationCreate(title="Second Discussion"),
        )
        self.db.commit()

        # Post message to conv_1
        res = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{self.conv_1.id}/messages",
            json={"content": "Message in conversation 1"},
        )
        msg_id = res.json()["id"]

        # Try to query this message using conv_2 URL
        res_cross = self.client.get(
            f"/organizations/{self.org_a.id}/conversations/{conv_2.id}/messages/{msg_id}"
        )
        self.assertEqual(res_cross.status_code, 404)
        self.assertIn("not found in this conversation", res_cross.json()["detail"].lower())

    # -------------------------------------------------------------------------
    # 6. Role Spoofing Prevention
    # -------------------------------------------------------------------------

    def test_client_cannot_spoof_message_role(self):
        """User cannot set role to 'assistant' or 'system'; server strictly sets role='user'."""
        self._authenticate(self.user_1)
        res = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{self.conv_1.id}/messages",
            json={
                "content": "Attempting role escalation",
                "role": "assistant",
                "user_id": str(uuid.uuid4()),
                "organization_id": str(uuid.uuid4()),
            },
        )
        self.assertEqual(res.status_code, 201)
        data = res.json()
        self.assertEqual(data["role"], "user")
        self.assertEqual(data["content"], "Attempting role escalation")

    # -------------------------------------------------------------------------
    # 7. Content Validation
    # -------------------------------------------------------------------------

    def test_content_validation(self):
        """Empty, whitespace-only, and oversized (>50000 chars) content is rejected with 422."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)

        # Empty string
        res1 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/messages",
            json={"content": ""},
        )
        self.assertEqual(res1.status_code, 422)

        # Whitespace-only string
        res2 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/messages",
            json={"content": "   \n\t  "},
        )
        self.assertEqual(res2.status_code, 422)

        # Whitespace trimming check
        res3 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/messages",
            json={"content": "   What is the Q3 policy?   "},
        )
        self.assertEqual(res3.status_code, 201)
        self.assertEqual(res3.json()["content"], "What is the Q3 policy?")

        # Oversized content
        oversized = "x" * (MAX_MESSAGE_CONTENT_LENGTH + 1)
        res4 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/messages",
            json={"content": oversized},
        )
        self.assertEqual(res4.status_code, 422)

    # -------------------------------------------------------------------------
    # 8. Chronological Ordering and Pagination
    # -------------------------------------------------------------------------

    def test_chronological_ordering_and_pagination(self):
        """Messages are returned in deterministic chronological order (created_at ASC) and paginated."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)

        # Post 5 messages sequentially
        created_ids = []
        for i in range(5):
            res = self.client.post(
                f"/organizations/{org_id}/conversations/{conv_id}/messages",
                json={"content": f"Message turn {i+1}"},
            )
            self.assertEqual(res.status_code, 201)
            created_ids.append(res.json()["id"])
            time.sleep(0.01)

        # List first page (limit=2, skip=0)
        p1 = self.client.get(
            f"/organizations/{org_id}/conversations/{conv_id}/messages?skip=0&limit=2"
        ).json()
        self.assertEqual(p1["total"], 5)
        self.assertEqual(len(p1["messages"]), 2)
        self.assertEqual(p1["skip"], 0)
        self.assertEqual(p1["limit"], 2)
        # Should be Message turn 1 and 2 (chronological ASC)
        self.assertEqual(p1["messages"][0]["id"], created_ids[0])
        self.assertEqual(p1["messages"][1]["id"], created_ids[1])

        # List second page (limit=2, skip=2)
        p2 = self.client.get(
            f"/organizations/{org_id}/conversations/{conv_id}/messages?skip=2&limit=2"
        ).json()
        self.assertEqual(len(p2["messages"]), 2)
        self.assertEqual(p2["messages"][0]["id"], created_ids[2])
        self.assertEqual(p2["messages"][1]["id"], created_ids[3])

        # List third page (limit=2, skip=4)
        p3 = self.client.get(
            f"/organizations/{org_id}/conversations/{conv_id}/messages?skip=4&limit=2"
        ).json()
        self.assertEqual(len(p3["messages"]), 1)
        self.assertEqual(p3["messages"][0]["id"], created_ids[4])

    # -------------------------------------------------------------------------
    # 9. Assistant Messages with Grounded Sources
    # -------------------------------------------------------------------------

    def test_assistant_message_with_sources(self):
        """Service-created assistant messages persist source citations and return them via GET."""
        service = MessageService(self.db)
        sources_payload = [
            {
                "document_id": str(uuid.uuid4()),
                "document_name": "Safety Manual 2026.pdf",
                "document_version_id": str(uuid.uuid4()),
                "version_number": 2,
                "collection_id": str(uuid.uuid4()),
                "collection_name": "Operations",
                "page_number": 14,
                "snippet": "In emergency procedures, isolate power before maintenance.",
            }
        ]

        assistant_msg = service.create_assistant_message(
            organization_id=self.org_a.id,
            conversation_id=self.conv_1.id,
            user_id=self.user_1.id,
            content="According to the Safety Manual, power must be isolated prior to maintenance.",
            sources=sources_payload,
        )

        self._authenticate(self.user_1)
        res = self.client.get(
            f"/organizations/{self.org_a.id}/conversations/{self.conv_1.id}/messages/{assistant_msg.id}"
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["role"], "assistant")
        self.assertIsNotNone(data["sources"])
        self.assertEqual(len(data["sources"]), 1)
        self.assertEqual(data["sources"][0]["document_name"], "Safety Manual 2026.pdf")
        self.assertEqual(data["sources"][0]["page_number"], 14)

    # -------------------------------------------------------------------------
    # 10. Conversation Timestamp Bump on New Message
    # -------------------------------------------------------------------------

    def test_conversation_updated_at_bumped_on_new_message(self):
        """Adding a message updates the parent conversation's updated_at timestamp."""
        original_updated_at = self.conv_1.updated_at

        time.sleep(0.02)
        self._authenticate(self.user_1)
        self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{self.conv_1.id}/messages",
            json={"content": "New activity in thread"},
        )

        db = TestSessionLocal()
        try:
            reloaded_conv = db.get(Conversation, self.conv_1.id)
            self.assertGreater(reloaded_conv.updated_at, original_updated_at)
        finally:
            db.close()

    # -------------------------------------------------------------------------
    # 11. Database Cascades
    # -------------------------------------------------------------------------

    def test_conversation_deletion_cascades_to_messages(self):
        """Deleting a conversation removes all associated messages via DB cascade."""
        self._authenticate(self.user_1)
        res = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{self.conv_1.id}/messages",
            json={"content": "Message to be cascaded"},
        )
        msg_id = uuid.UUID(res.json()["id"])

        # Delete conversation via API
        del_res = self.client.delete(
            f"/organizations/{self.org_a.id}/conversations/{self.conv_1.id}"
        )
        self.assertEqual(del_res.status_code, 204)

        # Verify message is gone from database
        db = TestSessionLocal()
        try:
            msg = db.get(Message, msg_id)
            self.assertIsNone(msg)
        finally:
            db.close()

    # -------------------------------------------------------------------------
    # 12. Service Error Rollback Semantics
    # -------------------------------------------------------------------------

    def test_service_rollback_on_commit_failure(self):
        """MessageService rolls back and raises HTTPException 500 if commit fails."""
        mock_db = MagicMock()
        mock_db.scalar.return_value = MagicMock()
        mock_db.commit.side_effect = SQLAlchemyError("Simulated DB message failure")

        service = MessageService(db=mock_db)

        with self.assertRaises(HTTPException) as ctx:
            service.create_user_message(
                organization_id=self.org_a.id,
                conversation_id=self.conv_1.id,
                user_id=self.user_1.id,
                data=MessageCreate(content="Test failure"),
            )

        self.assertEqual(ctx.exception.status_code, 500)
        self.assertIn("failed to persist message", ctx.exception.detail.lower())
        mock_db.rollback.assert_called_once()


if __name__ == "__main__":
    unittest.main()
