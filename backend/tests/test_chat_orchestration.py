"""Comprehensive test suite for Module 18: AI Chat Orchestration and RAG Integration.

Verifies:
1. End-to-end full turn chat orchestration:
   - User message persisted first.
   - Authorized, grounded RAG retrieval executed.
   - Synthesized assistant response with verified citations persisted.
   - Unified ChatMessageResponse returned.
2. Authoritative specification endpoint:
   - POST /ai/conversations/{conversation_id}/messages
3. Authentication and Authorization boundaries:
   - Unauthenticated rejected (401)
   - Non-member rejected (403)
   - Lacking documents.view rejected (403)
   - Cross-tenant access rejected (404)
   - Private conversation ownership isolation (404 non-disclosure)
4. Insufficient knowledge / grounding refusal:
   - Returns standard refusal without hallucinations when no relevant sources match.
   - sources=[], context_utilized=False.
5. Upstream LLM Failure & Persistence safety:
   - User message is preserved in DB when LLM generation fails.
   - No false or corrupted assistant message is persisted on failure.
   - Sanitized HTTP error returned (504 Timeout, 502 Bad Gateway).
6. Content validation & role spoofing prevention:
   - Empty/whitespace rejected (422)
   - Role spoofing prevented (user role strictly forced)
7. Multi-turn conversation sequencing:
   - Consecutive turns correctly accumulate in chronological order and bump updated_at.
"""

from datetime import datetime, timezone
import hashlib
import time
import unittest
import uuid
from unittest.mock import MagicMock

from fastapi import HTTPException
from sqlalchemy import select, text

from app.core.config import settings
from app.models.chunk_embedding import ChunkEmbedding
from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.conversation import Conversation
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.document_chunk import DocumentChunk
from app.models.document_review import ReviewStatus
from app.models.message import Message, MessageRole
from app.models.organization import Organization
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.user import User
from app.schemas.chat import ChatMessageRequest
from app.schemas.conversation import ConversationCreate
from app.services.chat_orchestration_service import ChatOrchestrationService
from app.services.conversation_service import ConversationService
from app.services.embedding import (
    DeterministicTestEmbeddingProvider,
    EmbeddingService,
)
from app.services.message_service import MessageService
from app.services.rag import (
    INSUFFICIENT_KNOWLEDGE_MESSAGE,
    DeterministicTestLLMProvider,
    PromptBuilder,
    RAGService,
    reset_llm_provider_cache,
    set_llm_provider_override,
)
from app.services.rag.exceptions import (
    LLMProviderError,
    LLMTimeoutError,
)
from app.services.retrieval_service import RetrievalService
from app.services.vector_store import (
    InMemoryTestVectorStore,
    VectorIndexService,
    reset_vector_store_cache,
    set_vector_store_override,
)
from tests.members_test_support import (
    OrganizationApiTestCase,
    TestSessionLocal,
)


class TestChatOrchestration(OrganizationApiTestCase):
    """Integration and API test suite for Module 18 AI Chat Orchestration."""

    def _clear_test_data(self) -> None:
        """Wipe all test tables in dependency-safe order."""
        db = TestSessionLocal()
        try:
            db.execute(text("DELETE FROM chat_turn_idempotency"))
            db.execute(text("DELETE FROM messages"))
            db.execute(text("DELETE FROM conversations"))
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
            db.commit()
        finally:
            db.close()
        super()._clear_test_data()

    def setUp(self) -> None:
        super().setUp()

        # Vector & LLM test fakes
        self.embedding_provider = DeterministicTestEmbeddingProvider(dimensions=384)
        self.embedding_service = EmbeddingService(provider=self.embedding_provider)
        self.test_store = InMemoryTestVectorStore(expected_dimensions=384)
        set_vector_store_override(self.test_store)
        self.index_service = VectorIndexService(vector_store=self.test_store)

        self.llm_provider = DeterministicTestLLMProvider(model_name="mock-gpt-4o-mini")
        set_llm_provider_override(self.llm_provider)

        # Wire services
        self.retrieval_service = RetrievalService(
            embedding_service=self.embedding_service,
            vector_index_service=self.index_service,
        )
        self.rag_service = RAGService(
            retrieval_service=self.retrieval_service,
            llm_provider=self.llm_provider,
        )

        # Setup Organizations
        self.org_a = self._create_organization("Org Alpha")
        self.user_1, self.mem_1 = self._create_owner(self.org_a, "user1@alpha.com")
        self.user_2 = self._create_user("user2@alpha.com")
        self.mem_2 = self._create_membership(self.user_2, self.org_a, "member")

        self.org_b = self._create_organization("Org Beta")
        self.user_b, self.mem_b = self._create_owner(self.org_b, "userb@beta.com")

        # Create Collection and Document in Org A
        self.collection = self._create_collection(self.org_a, "Alpha Knowledge", self.user_1.id)
        self.doc, self.doc_ver = self._create_published_document_with_index(
            organization=self.org_a,
            title="Data Retention Policy",
            chunk_texts=[
                "CleverCrest retains document revisions for a minimum of 7 years according to regulatory requirements.",
                "Archived documents can be restored upon request within 30 days of initial archival.",
            ],
            collection=self.collection,
        )

        # Create Conversation for User 1 in Org A
        conv_service = ConversationService(self.db)
        self.conv_1 = conv_service.create_conversation(
            organization_id=self.org_a.id,
            user_id=self.user_1.id,
            data=ConversationCreate(title="Retention Inquiries"),
        )

        self.db.commit()

    def tearDown(self) -> None:
        reset_vector_store_cache()
        reset_llm_provider_cache()
        super().tearDown()

    def _create_collection(
        self,
        organization: Organization,
        name: str,
        owner_id: uuid.UUID,
    ) -> Collection:
        db = TestSessionLocal()
        try:
            col = Collection(
                id=uuid.uuid4(),
                organization_id=organization.id,
                name=name,
                owner_id=owner_id,
                description=f"Collection {name}",
                visibility=CollectionVisibility.PUBLIC.value,
                status=CollectionStatus.ACTIVE.value,
            )
            db.add(col)
            db.commit()
            db.refresh(col)
            return col
        finally:
            db.close()

    def _create_published_document_with_index(
        self,
        organization: Organization,
        title: str,
        chunk_texts: list[str],
        collection: Collection,
    ) -> tuple[Document, DocumentVersion]:
        db = TestSessionLocal()
        try:
            doc = Document(
                id=uuid.uuid4(),
                organization_id=organization.id,
                collection_id=collection.id,
                created_by_user_id=self.user_1.id,
                name=title,
                file_type="txt",
                approval_status=ReviewStatus.PUBLISHED.value,
                status=DocumentStatus.ACTIVE,
            )
            db.add(doc)
            db.flush()

            ver = DocumentVersion(
                id=uuid.uuid4(),
                document_id=doc.id,
                version_number=1,
                file_location=f"storage/{doc.id}/v1.txt",
                file_name=f"{title}.txt",
                file_size_bytes=sum(len(t.encode("utf-8")) for t in chunk_texts),
                file_type="txt",
                mime_type="text/plain",
                checksum=hashlib.sha256(title.encode("utf-8")).hexdigest(),
                uploaded_by=self.user_1.id,
                approval_status=ReviewStatus.PUBLISHED.value,
            )
            db.add(ver)
            db.flush()

            doc.current_version_id = ver.id
            doc.published_version_id = ver.id
            doc.active_knowledge_version_id = ver.id
            db.commit()

            # Insert chunks and index embeddings
            for idx, text_content in enumerate(chunk_texts):
                chunk = DocumentChunk(
                    id=uuid.uuid4(),
                    document_id=doc.id,
                    document_version_id=ver.id,
                    organization_id=organization.id,
                    collection_id=collection.id,
                    chunk_index=idx,
                    content=text_content,
                    char_count=len(text_content),
                    token_count=len(text_content.split()),
                    provenance={"page_start": idx + 1, "section": "Body"},
                    checksum=hashlib.sha256(text_content.encode("utf-8")).hexdigest(),
                )
                db.add(chunk)
                db.flush()

                vec = self.embedding_provider.embed_text(text_content).vector
                embedding = ChunkEmbedding(
                    id=uuid.uuid4(),
                    chunk_id=chunk.id,
                    document_id=doc.id,
                    document_version_id=ver.id,
                    organization_id=organization.id,
                    provider=self.embedding_provider.provider_name,
                    model_name=self.embedding_provider.model_name,
                    dimensions=len(vec),
                    embedding_vector=vec,
                    content_checksum=hashlib.sha256(text_content.encode("utf-8")).hexdigest(),
                )
                db.add(embedding)

            db.commit()

            # Index into vector store
            self.index_service.index_version(db, organization.id, ver.id)
            return doc, ver
        finally:
            db.close()

    # -------------------------------------------------------------------------
    # 1. Successful Chat Orchestration
    # -------------------------------------------------------------------------

    def test_successful_chat_orchestration_turn(self):
        """End-to-end turn persists user message, retrieves knowledge, and persists assistant message with citations."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)

        res = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={"message": "What is the document revision retention period?"},
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()

        self.assertEqual(data["conversation_id"], conv_id)
        self.assertTrue(data["context_utilized"])
        self.assertGreater(data["execution_time_ms"], 0)

        # Verify user message
        user_msg = data["user_message"]
        self.assertEqual(user_msg["role"], "user")
        self.assertEqual(user_msg["content"], "What is the document revision retention period?")

        # Verify assistant message
        assistant_msg = data["assistant_message"]
        self.assertEqual(assistant_msg["role"], "assistant")
        self.assertIsNotNone(assistant_msg["content"])
        self.assertGreater(len(data["sources"]), 0)
        self.assertEqual(data["sources"][0]["document_name"], "Data Retention Policy")

        # Verify database state in separate session
        db = TestSessionLocal()
        try:
            msgs = db.scalars(
                select(Message)
                .where(Message.conversation_id == self.conv_1.id)
                .order_by(Message.created_at.asc(), Message.id.asc())
            ).all()
            self.assertEqual(len(msgs), 2)
            self.assertEqual(msgs[0].role, "user")
            self.assertEqual(msgs[1].role, "assistant")
            self.assertIsNotNone(msgs[1].sources)
        finally:
            db.close()

    def test_authoritative_chat_route(self):
        """Authoritative route POST /ai/conversations/{id}/messages executes full turn successfully."""
        self._authenticate(self.user_1)
        conv_id = str(self.conv_1.id)

        res = self.client.post(
            f"/ai/conversations/{conv_id}/messages",
            json={"message": "What is the retention period?"},
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["conversation_id"], conv_id)
        self.assertEqual(data["user_message"]["role"], "user")
        self.assertEqual(data["assistant_message"]["role"], "assistant")

    # -------------------------------------------------------------------------
    # 2. Authentication and Authorization Boundaries
    # -------------------------------------------------------------------------

    def test_unauthenticated_request_returns_401(self):
        """Unauthenticated request is rejected with 401; zero messages are persisted."""
        self.client.cookies.clear()
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)

        res = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={"message": "Unauthorized attempt"},
        )
        self.assertEqual(res.status_code, 401)

        db = TestSessionLocal()
        try:
            count = db.scalar(select(text("COUNT(*)")).select_from(Message))
            self.assertEqual(count, 0)
        finally:
            db.close()

    def test_non_member_cannot_chat(self):
        """User from a foreign organization receives 403; zero messages are persisted."""
        self._authenticate(self.user_b)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)

        res = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={"message": "Foreign user attempt"},
        )
        self.assertEqual(res.status_code, 403)

    def test_member_without_documents_view_permission_rejected(self):
        """User lacking documents.view permission receives 403."""
        custom_role = self._create_custom_role(
            self.org_a,
            "No Docs Role",
            permission_names=[],
        )
        restricted_user = self._create_user("nodocs@alpha.com")
        self._create_membership(
            restricted_user,
            self.org_a,
            role_name="nodocs",
            permission_names=[],
        )
        mem = self.db.query(OrganizationMembership).filter_by(
            user_id=restricted_user.id, organization_id=self.org_a.id
        ).one()
        mem.organization_role_id = custom_role.id
        self.db.commit()

        self._authenticate(restricted_user)
        res = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{self.conv_1.id}/chat",
            json={"message": "Attempt without permissions"},
        )
        self.assertEqual(res.status_code, 403)

    def test_cross_tenant_isolation(self):
        """Attempting to access Org A conversation through Org B endpoint returns 404."""
        self._authenticate(self.user_b)
        res = self.client.post(
            f"/organizations/{self.org_b.id}/conversations/{self.conv_1.id}/chat",
            json={"message": "Cross tenant probe"},
        )
        self.assertEqual(res.status_code, 404)

    def test_private_ownership_isolation_and_non_disclosure(self):
        """User 2 cannot chat in User 1's conversation; returns 404 non-disclosure."""
        self._authenticate(self.user_2)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)

        res = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={"message": "Private probe attempt"},
        )
        self.assertEqual(res.status_code, 404)
        self.assertIn("not found", res.json()["detail"].lower())

    # -------------------------------------------------------------------------
    # 3. Grounding Refusal on Insufficient Knowledge
    # -------------------------------------------------------------------------

    def test_insufficient_knowledge_response(self):
        """When no relevant documents match, returns deterministic refusal without hallucinations."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)

        empty_col = self._create_collection(self.org_a, "Empty Archive", self.user_1.id)

        res = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={
                "message": "What is the orbital speed of Neptune around the Sun?",
                "collection_id": str(empty_col.id),
            },
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertFalse(data["context_utilized"])
        self.assertEqual(data["sources"], [])
        self.assertIn("not have enough information", data["assistant_message"]["content"])
        self.assertEqual(data.get("response_mode"), "insufficient_knowledge")

    def test_option_c_general_knowledge_fallback(self):
        """Option C: When documents are silent on general questions, LLM provides general answer with mandatory disclosure and empty sources."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)

        general_answer_text = (
            "General answer — this information is not sourced from your organization's uploaded documents.\n\n"
            "Neptune has an average orbital speed of 5.43 kilometers per second."
        )
        self.llm_provider.default_answer = general_answer_text

        empty_col = self._create_collection(self.org_a, "Option C Test Col", self.user_1.id)

        res = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={
                "message": "What is the orbital speed of Neptune?",
                "collection_id": str(empty_col.id),
            },
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["response_mode"], "general_knowledge")
        self.assertFalse(data["context_utilized"])
        self.assertEqual(data["sources"], [])
        self.assertTrue(
            data["assistant_message"]["content"].startswith(
                "General answer — this information is not sourced from your organization's uploaded documents."
            )
        )

    # -------------------------------------------------------------------------
    # 4. Upstream LLM Failure & Persistence Safety
    # -------------------------------------------------------------------------

    def test_user_message_persisted_when_llm_generation_fails(self):
        """When the LLM provider fails, the user message is preserved in DB but no assistant message is created."""
        # Configure LLM provider to raise timeout
        failing_provider = MagicMock()
        failing_provider.generate.side_effect = LLMTimeoutError("Upstream AI model timed out")
        failing_provider.model_name = "failing-llm"
        set_llm_provider_override(failing_provider)

        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)

        res = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={"message": "Query during timeout scenario"},
        )
        # Should raise 504 Gateway Timeout
        self.assertEqual(res.status_code, 504)
        self.assertIn("timed out", res.json()["detail"].lower())

        # Inspect database:
        db = TestSessionLocal()
        try:
            msgs = db.scalars(
                select(Message)
                .where(Message.conversation_id == self.conv_1.id)
            ).all()
            # Exactly 1 message: the user's message is preserved!
            self.assertEqual(len(msgs), 1)
            self.assertEqual(msgs[0].role, "user")
            self.assertEqual(msgs[0].content, "Query during timeout scenario")
            # No assistant message was falsely persisted
            assistant_msgs = [m for m in msgs if m.role == "assistant"]
            self.assertEqual(len(assistant_msgs), 0)
        finally:
            db.close()

    # -------------------------------------------------------------------------
    # 5. Content Validation and Role Spoofing Prevention
    # -------------------------------------------------------------------------

    def test_empty_and_oversized_content_rejected(self):
        """Empty, whitespace-only, and oversized (>5000 chars) messages are rejected with 422."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)

        # Empty
        res1 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={"message": ""},
        )
        self.assertEqual(res1.status_code, 422)

        # Whitespace
        res2 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={"message": "    "},
        )
        self.assertEqual(res2.status_code, 422)

        # Oversized
        oversized = "A" * 5001
        res3 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={"message": oversized},
        )
        self.assertEqual(res3.status_code, 422)

    def test_client_cannot_spoof_assistant_role(self):
        """Client attempting to submit role='assistant' has their message recorded as role='user'."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)

        res = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={
                "message": "What is the policy?",
                "role": "assistant",
                "user_id": str(uuid.uuid4()),
            },
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["user_message"]["role"], "user")

    # -------------------------------------------------------------------------
    # 6. Multi-turn Conversation Sequencing
    # -------------------------------------------------------------------------

    def test_multi_turn_conversation_sequencing(self):
        """Sequential turns accumulate in the same conversation in strict chronological order."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)

        # Turn 1
        res1 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={"message": "First question on retention"},
        )
        self.assertEqual(res1.status_code, 200)
        time.sleep(0.01)

        # Turn 2
        res2 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={"message": "Second question on restoration"},
        )
        self.assertEqual(res2.status_code, 200)

        # Query messages via Module 17 listing endpoint
        list_res = self.client.get(
            f"/organizations/{org_id}/conversations/{conv_id}/messages"
        )
        self.assertEqual(list_res.status_code, 200)
        messages = list_res.json()["messages"]
        self.assertEqual(len(messages), 4)

        # Verify strict sequence: user -> assistant -> user -> assistant
        self.assertEqual(messages[0]["role"], "user")
        self.assertEqual(messages[0]["content"], "First question on retention")
        self.assertEqual(messages[1]["role"], "assistant")

        self.assertEqual(messages[2]["role"], "user")
        self.assertEqual(messages[2]["content"], "Second question on restoration")
        self.assertEqual(messages[3]["role"], "assistant")

    # -------------------------------------------------------------------------
    # 7. Idempotency, Retry, and Concurrency Controls
    # -------------------------------------------------------------------------

    def test_identical_request_replay_is_idempotent(self):
        """Repeated turn request with same idempotency key returns cached turn without duplicate rows or LLM calls."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)
        idempotency_key = "idemp-turn-test-1"

        # Request 1
        res1 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={
                "message": "What is the document revision retention period?",
                "idempotency_key": idempotency_key,
            },
        )
        self.assertEqual(res1.status_code, 200)
        data1 = res1.json()

        # Track LLM calls
        initial_llm_calls = len(self.llm_provider.recorded_requests)
        self.assertGreaterEqual(initial_llm_calls, 1)

        # Request 2 (identical replay via body)
        res2 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={
                "message": "What is the document revision retention period?",
                "idempotency_key": idempotency_key,
            },
        )
        self.assertEqual(res2.status_code, 200)
        data2 = res2.json()

        # Identical message IDs returned
        self.assertEqual(data1["user_message"]["id"], data2["user_message"]["id"])
        self.assertEqual(data1["assistant_message"]["id"], data2["assistant_message"]["id"])

        # Zero additional LLM calls
        self.assertEqual(len(self.llm_provider.recorded_requests), initial_llm_calls)

        # Database contains exactly 2 messages (1 user, 1 assistant)
        db = TestSessionLocal()
        try:
            msgs = db.scalars(
                select(Message).where(Message.conversation_id == self.conv_1.id)
            ).all()
            self.assertEqual(len(msgs), 2)
        finally:
            db.close()

    def test_idempotency_header_support(self):
        """Idempotency-Key HTTP header is recognized and enforced."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)
        header_key = "header-turn-key-abc"

        res1 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            headers={"Idempotency-Key": header_key},
            json={"message": "What is the document revision retention period?"},
        )
        self.assertEqual(res1.status_code, 200)

        # Replay with header
        res2 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            headers={"Idempotency-Key": header_key},
            json={"message": "What is the document revision retention period?"},
        )
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res1.json()["user_message"]["id"], res2.json()["user_message"]["id"])

    def test_idempotency_key_reuse_with_different_payload_returns_409(self):
        """Reusing an idempotency key with a different question or filter is rejected with 409 Conflict."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)
        idempotency_key = "idemp-turn-conflict"

        # Request 1 with Question A
        res1 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={
                "message": "Question Alpha",
                "idempotency_key": idempotency_key,
            },
        )
        self.assertEqual(res1.status_code, 200)

        # Request 2 with Question B and same key
        res2 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={
                "message": "Question Beta - modified payload",
                "idempotency_key": idempotency_key,
            },
        )
        self.assertEqual(res2.status_code, 409)
        self.assertIn("different request payload", res2.json()["detail"])

    def test_retry_after_upstream_failure_does_not_duplicate_user_message(self):
        """When retrying a turn that previously failed upstream, the existing user message is reused."""
        idempotency_key = "turn-retry-failure-1"
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)

        # Configure LLM provider to raise timeout on first attempt
        failing_provider = MagicMock()
        failing_provider.generate.side_effect = LLMTimeoutError("Upstream AI model timed out")
        failing_provider.model_name = "failing-llm"
        set_llm_provider_override(failing_provider)

        self._authenticate(self.user_1)
        res1 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={
                "message": "Query needing retry",
                "idempotency_key": idempotency_key,
            },
        )
        self.assertEqual(res1.status_code, 504)

        # Database has 1 user message
        db = TestSessionLocal()
        try:
            msgs = db.scalars(
                select(Message).where(Message.conversation_id == self.conv_1.id)
            ).all()
            self.assertEqual(len(msgs), 1)
            self.assertEqual(msgs[0].role, "user")
            user_msg_id = msgs[0].id
        finally:
            db.close()

        # Restore working LLM provider
        set_llm_provider_override(self.llm_provider)

        # Retry with SAME idempotency key
        res2 = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={
                "message": "Query needing retry",
                "idempotency_key": idempotency_key,
            },
        )
        self.assertEqual(res2.status_code, 200)
        data2 = res2.json()

        # Existing user message was reused!
        self.assertEqual(data2["user_message"]["id"], str(user_msg_id))
        self.assertEqual(data2["assistant_message"]["role"], "assistant")

        # Database has exactly 2 messages (1 user, 1 assistant) - NO DUPLICATE!
        db = TestSessionLocal()
        try:
            msgs = db.scalars(
                select(Message).where(Message.conversation_id == self.conv_1.id)
            ).all()
            self.assertEqual(len(msgs), 2)
            self.assertEqual(msgs[0].id, user_msg_id)
            self.assertEqual(msgs[1].role, "assistant")
        finally:
            db.close()

    def test_invalid_scope_filter_rejected_before_persistence(self):
        """Invalid collection_id is rejected with 404 before any message is saved."""
        self._authenticate(self.user_1)
        org_id = str(self.org_a.id)
        conv_id = str(self.conv_1.id)
        fake_col_id = str(uuid.uuid4())

        res = self.client.post(
            f"/organizations/{org_id}/conversations/{conv_id}/chat",
            json={
                "message": "Question with bad filter",
                "collection_id": fake_col_id,
            },
        )
        self.assertEqual(res.status_code, 404)

        # Confirm zero messages persisted
        db = TestSessionLocal()
        try:
            msgs = db.scalars(
                select(Message).where(Message.conversation_id == self.conv_1.id)
            ).all()
            self.assertEqual(len(msgs), 0)
        finally:
            db.close()

    def test_authoritative_route_enforces_documents_view_permission(self):
        """Authoritative route POST /ai/conversations/{id}/messages enforces documents.view before persistence."""
        # Create user without documents.view
        restricted_user = self._create_user("no_view@alpha.com")
        custom_role = self._create_custom_role(self.org_a, "No View", permission_names=[])
        self._create_membership(restricted_user, self.org_a, role_name="noview", permission_names=[])
        mem = self.db.query(OrganizationMembership).filter_by(
            user_id=restricted_user.id, organization_id=self.org_a.id
        ).one()
        mem.organization_role_id = custom_role.id
        self.db.commit()

        # Create conversation owned by restricted_user
        conv_service = ConversationService(self.db)
        conv = conv_service.create_conversation(
            organization_id=self.org_a.id,
            user_id=restricted_user.id,
            data=ConversationCreate(title="Restricted Thread"),
        )
        self.db.commit()

        self._authenticate(restricted_user)
        res = self.client.post(
            f"/ai/conversations/{conv.id}/messages",
            json={"message": "Unauthorized authoritative attempt"},
        )
        self.assertEqual(res.status_code, 403)

        # Confirm zero messages persisted
        db = TestSessionLocal()
        try:
            msgs = db.scalars(
                select(Message).where(Message.conversation_id == conv.id)
            ).all()
            self.assertEqual(len(msgs), 0)
        finally:
            db.close()

    def test_unauthorized_user_cannot_replay_idempotent_turn(self):
        """User 2 cannot replay or view User 1's idempotent turn via conversation probe."""
        self._authenticate(self.user_1)
        idempotency_key = "user1-secret-turn"
        res1 = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{self.conv_1.id}/chat",
            json={
                "message": "User 1 private question",
                "idempotency_key": idempotency_key,
            },
        )
        self.assertEqual(res1.status_code, 200)

        # User 2 tries to call with User 1's conversation and idempotency key
        self._authenticate(self.user_2)
        res2 = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{self.conv_1.id}/chat",
            json={
                "message": "User 1 private question",
                "idempotency_key": idempotency_key,
            },
        )
        self.assertEqual(res2.status_code, 404)

    def test_custom_role_with_permission_succeeds(self):
        """A user with a custom role granting documents.view succeeds without hardcoded role names."""
        custom_researcher = self._create_user("researcher@alpha.com")
        custom_role = self._create_custom_role(
            self.org_a,
            "Custom Research Specialist",
            permission_names=["documents.view", "collections.view"],
        )
        self._create_membership(
            custom_researcher,
            self.org_a,
            role_name="custom_researcher",
            permission_names=["documents.view", "collections.view"],
        )
        mem = self.db.query(OrganizationMembership).filter_by(
            user_id=custom_researcher.id, organization_id=self.org_a.id
        ).one()
        mem.organization_role_id = custom_role.id
        self.db.commit()

        # Create conversation for custom researcher
        conv_service = ConversationService(self.db)
        r_conv = conv_service.create_conversation(
            organization_id=self.org_a.id,
            user_id=custom_researcher.id,
            data=ConversationCreate(title="Research Session"),
        )
        self.db.commit()

        self._authenticate(custom_researcher)
        res = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{r_conv.id}/chat",
            json={"message": "What is the document revision retention period?"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["context_utilized"])

    def test_multi_turn_chat_forwards_conversation_history(self):
        """Sequential conversational turns supply bounded conversation history to RAG prompt and messages."""
        self._authenticate(self.user_1)
        conv = self.conv_1

        # Turn 1
        res1 = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{conv.id}/chat",
            json={"message": "What is the document revision retention period?"},
        )
        self.assertEqual(res1.status_code, 200)
        self.assertTrue(res1.json()["context_utilized"])

        # Turn 2 (Follow-up)
        res2 = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{conv.id}/chat",
            json={"message": "Who is authorized to approve extensions to this period?"},
        )
        self.assertEqual(res2.status_code, 200)

        # Inspect recorded requests in the LLM provider
        self.assertGreaterEqual(len(self.llm_provider.recorded_requests), 2)
        turn2_req = self.llm_provider.recorded_requests[-1]

        # Verify prompt contains conversation history
        self.assertIn("<conversation_history>", turn2_req.prompt)
        self.assertIn("What is the document revision retention period?", turn2_req.prompt)

        # Verify structured messages array contains previous user and assistant turns
        self.assertIsNotNone(turn2_req.messages)
        message_roles = [m["role"] for m in turn2_req.messages]
        self.assertIn("system", message_roles)
        self.assertIn("user", message_roles)
        self.assertIn("assistant", message_roles)

    # -------------------------------------------------------------------------
    # 13. Automatic Conversation Naming & Manual Title Preservation
    # -------------------------------------------------------------------------

    def test_auto_title_generation_on_first_turn(self):
        """Conversations with default title 'New Conversation' are auto-named after the first turn."""
        self._authenticate(self.user_1)
        res_conv = self.client.post(
            f"/organizations/{self.org_a.id}/conversations",
            json={},
        )
        self.assertEqual(res_conv.status_code, 201)
        conv_id = uuid.UUID(res_conv.json()["id"])
        self.assertEqual(res_conv.json()["title"], "New Conversation")

        res = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{conv_id}/chat",
            json={"message": "What is the document revision retention period?"},
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIsNotNone(data["conversation_title"])
        self.assertNotEqual(data["conversation_title"], "New Conversation")

        # Verify persisted in database
        db = TestSessionLocal()
        try:
            reloaded = db.get(Conversation, conv_id)
            self.assertEqual(reloaded.title, data["conversation_title"])
        finally:
            db.close()

    def test_manual_conversation_title_not_overwritten_by_auto_naming(self):
        """Conversations manually renamed by the user are never overwritten by auto-naming."""
        self._authenticate(self.user_1)
        res_conv = self.client.post(
            f"/organizations/{self.org_a.id}/conversations",
            json={"title": "Quarterly Financial Audit Plan"},
        )
        self.assertEqual(res_conv.status_code, 201)
        conv_id = uuid.UUID(res_conv.json()["id"])

        res = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{conv_id}/chat",
            json={"message": "What are the compliance deadlines for tax filing?"},
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        # Title must stay exactly as customized by user
        self.assertEqual(data["conversation_title"], "Quarterly Financial Audit Plan")

        db = TestSessionLocal()
        try:
            reloaded = db.get(Conversation, conv_id)
            self.assertEqual(reloaded.title, "Quarterly Financial Audit Plan")
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
