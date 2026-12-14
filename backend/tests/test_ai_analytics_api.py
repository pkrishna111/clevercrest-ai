"""Comprehensive test suite for Owner-only AI Analytics V1."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from unittest.mock import patch
import uuid

from sqlalchemy import text

from app.models.ai_usage_event import (
    AICostStatus,
    AIOperationType,
    AIUsageEvent,
    AIUsageSource,
    AIUsageStatus,
)
from app.models.chunk_embedding import ChunkEmbedding
from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.conversation import Conversation
from app.models.department import Department, DepartmentMembership, DepartmentStatus
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.document_chunk import DocumentChunk
from app.models.document_review import ReviewStatus
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembershipRole
from app.services.ai_pricing import calculate_estimated_cost
from app.services.ai_usage_service import record_ai_usage_event
from app.services.conversation_service import ConversationService
from app.services.embedding import (
    DeterministicTestEmbeddingProvider,
    EmbeddingService,
)
from app.services.rag import (
    DeterministicTestLLMProvider,
    reset_llm_provider_cache,
    set_llm_provider_override,
)
from app.services.rag.base import LLMGenerationRequest, LLMGenerationResponse
from app.services.rag.exceptions import LLMRateLimitError, LLMTimeoutError
from app.services.vector_store import (
    InMemoryTestVectorStore,
    VectorIndexService,
    reset_vector_store_cache,
    set_vector_store_override,
)
from app.schemas.conversation import ConversationCreate
from tests.members_test_support import (
    OrganizationApiTestCase,
    TestSessionLocal,
)


class _ScriptedLLMProvider(DeterministicTestLLMProvider):
    """Flexible test LLM stub returning custom provider/model/usage/error responses."""

    def __init__(
        self,
        *,
        provider_name: str = "openrouter",
        model_name: str = "meta-llama/llama-3.1-8b-instruct",
        usage: dict | None = None,
        provider_request_id: str | None = None,
        latency_ms: int | None = 42,
        default_answer: str = "Document retention is 7 years [1].",
        raise_exc: BaseException | None = None,
    ) -> None:
        super().__init__(model_name=model_name)
        self._provider_name = provider_name
        self.custom_usage = usage
        self.custom_request_id = provider_request_id
        self.custom_latency_ms = latency_ms
        self.default_answer = default_answer
        self.raise_exc = raise_exc

    @property
    def provider_name(self) -> str:
        return self._provider_name

    def generate(self, request: LLMGenerationRequest) -> LLMGenerationResponse:
        self.recorded_requests.append(request)
        if self.raise_exc is not None:
            raise self.raise_exc
        res = super().generate(request)
        return LLMGenerationResponse(
            content=res.content,
            model_name=self.model_name,
            token_usage=self.custom_usage if self.custom_usage is not None else {},
            finish_reason=res.finish_reason,
            provider_name=self._provider_name,
            provider_request_id=self.custom_request_id,
            latency_ms=self.custom_latency_ms,
        )


class TestAIAnalyticsAPI(OrganizationApiTestCase):
    """Security, tenant isolation, accounting, and integration tests for AI Analytics."""

    def _clear_test_data(self) -> None:
        db = TestSessionLocal()
        try:
            db.execute(text("DELETE FROM ai_usage_events"))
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
        self.embedding_provider = DeterministicTestEmbeddingProvider(dimensions=384)
        self.embedding_service = EmbeddingService(provider=self.embedding_provider)
        self.test_store = InMemoryTestVectorStore(expected_dimensions=384)
        set_vector_store_override(self.test_store)
        self.index_service = VectorIndexService(vector_store=self.test_store)

        self.llm_provider = DeterministicTestLLMProvider(model_name="test-deterministic-v1")
        set_llm_provider_override(self.llm_provider)

        self.org_a = self._create_organization("Analytics Alpha")
        self.owner_a, self.owner_mem_a = self._create_owner(self.org_a, "owner@alpha.test")
        self.admin_a = self._create_user("admin@alpha.test")
        self.admin_mem_a = self._create_membership(
            self.admin_a, self.org_a, "admin", legacy_role=OrganizationMembershipRole.ADMIN
        )
        self.member_a = self._create_user("member@alpha.test")
        self.member_mem_a = self._create_membership(self.member_a, self.org_a, "member")
        self.viewer_a = self._create_user("viewer@alpha.test")
        self.viewer_mem_a = self._create_membership(
            self.viewer_a, self.org_a, "viewer", legacy_role=OrganizationMembershipRole.VIEWER
        )

        self.org_b = self._create_organization("Analytics Beta")
        self.owner_b, _ = self._create_owner(self.org_b, "owner@beta.test")

        self.dept_eng = Department(
            organization_id=self.org_a.id,
            name="Engineering",
            status=DepartmentStatus.ACTIVE,
        )
        self.dept_fin = Department(
            organization_id=self.org_a.id,
            name="Finance",
            status=DepartmentStatus.ACTIVE,
        )
        self.db.add_all([self.dept_eng, self.dept_fin])
        self.db.flush()

        self.db.add(
            DepartmentMembership(
                organization_membership_id=self.member_mem_a.id,
                department_id=self.dept_eng.id,
                is_primary=True,
            )
        )
        self.db.commit()

    def tearDown(self) -> None:
        reset_vector_store_cache()
        reset_llm_provider_cache()
        super().tearDown()

    def _create_grounded_corpus(self, organization: Organization, creator_id: uuid.UUID, text_chunk: str) -> None:
        db = TestSessionLocal()
        try:
            col = Collection(
                id=uuid.uuid4(),
                organization_id=organization.id,
                name="Policies",
                owner_id=creator_id,
                description="Org policies",
                visibility=CollectionVisibility.PUBLIC.value,
                status=CollectionStatus.ACTIVE.value,
            )
            db.add(col)
            db.flush()

            doc = Document(
                id=uuid.uuid4(),
                organization_id=organization.id,
                collection_id=col.id,
                created_by_user_id=creator_id,
                name="Policy Handbook",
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
                file_name="Policy.txt",
                file_size_bytes=len(text_chunk.encode("utf-8")),
                file_type="txt",
                mime_type="text/plain",
                checksum=hashlib.sha256(text_chunk.encode("utf-8")).hexdigest(),
                uploaded_by=creator_id,
                approval_status=ReviewStatus.PUBLISHED.value,
            )
            db.add(ver)
            db.flush()

            doc.current_version_id = ver.id
            doc.published_version_id = ver.id
            doc.active_knowledge_version_id = ver.id

            chunk = DocumentChunk(
                id=uuid.uuid4(),
                document_id=doc.id,
                document_version_id=ver.id,
                organization_id=organization.id,
                collection_id=col.id,
                chunk_index=0,
                content=text_chunk,
                char_count=len(text_chunk),
                token_count=len(text_chunk.split()),
                provenance={"page_start": 1},
                checksum=hashlib.sha256(text_chunk.encode("utf-8")).hexdigest(),
            )
            db.add(chunk)
            db.flush()

            vec = self.embedding_provider.embed_text(text_chunk).vector
            db.add(
                ChunkEmbedding(
                    id=uuid.uuid4(),
                    chunk_id=chunk.id,
                    document_id=doc.id,
                    document_version_id=ver.id,
                    organization_id=organization.id,
                    provider=self.embedding_provider.provider_name,
                    model_name=self.embedding_provider.model_name,
                    dimensions=len(vec),
                    embedding_vector=vec,
                    content_checksum=hashlib.sha256(text_chunk.encode("utf-8")).hexdigest(),
                )
            )
            db.commit()

            self.index_service.index_version(db, organization.id, ver.id)
        finally:
            db.close()

    # ------------------------------------------------------------------
    # 1. Owner-only RBAC & Multi-Tenancy
    # ------------------------------------------------------------------

    def test_owner_only_rbac_and_custom_role_denial(self) -> None:
        endpoints = [
            f"/organizations/{self.org_a.id}/ai-analytics/overview",
            f"/organizations/{self.org_a.id}/ai-analytics/trends",
            f"/organizations/{self.org_a.id}/ai-analytics/departments",
            f"/organizations/{self.org_a.id}/ai-analytics/models",
            f"/organizations/{self.org_a.id}/ai-analytics/users",
            f"/organizations/{self.org_a.id}/ai-analytics/activity",
            f"/organizations/{self.org_a.id}/ai-analytics/operations",
        ]

        # Unauthenticated -> 401
        self.client.cookies.clear()
        for ep in endpoints:
            self.assertEqual(self.client.get(ep).status_code, 401)

        # Admin, Member, Viewer -> 403
        for actor in (self.admin_a, self.member_a, self.viewer_a):
            self._authenticate(actor)
            for ep in endpoints:
                self.assertEqual(self.client.get(ep).status_code, 403, f"{actor.email} on {ep}")

        # Custom role holding organization.manage + audit_logs.view -> STILL 403
        priv_user = self._create_user("privcustom@alpha.test")
        priv_role = self._create_custom_role(
            self.org_a,
            "Governance Director",
            ["organization.manage", "audit_logs.view", "organization.view"],
        )
        from app.models.organization_membership import (
            OrganizationMembership,
            OrganizationMembershipStatus,
        )

        self.db.add(
            OrganizationMembership(
                user_id=priv_user.id,
                organization_id=self.org_a.id,
                status=OrganizationMembershipStatus.ACTIVE,
                role=OrganizationMembershipRole.OWNER,
                organization_role_id=priv_role.id,
            )
        )
        # Custom role holding legacy OWNER enum + organization.view -> STILL 403
        spoof_user = self._create_user("spoofowner@alpha.test")
        spoof_role = self._create_custom_role(self.org_a, "Delegated Owner", ["organization.view"])
        self.db.add(
            OrganizationMembership(
                user_id=spoof_user.id,
                organization_id=self.org_a.id,
                status=OrganizationMembershipStatus.ACTIVE,
                role=OrganizationMembershipRole.OWNER,
                organization_role_id=spoof_role.id,
            )
        )
        self.db.commit()

        for non_system_owner in (priv_user, spoof_user):
            self._authenticate(non_system_owner)
            for ep in endpoints:
                self.assertEqual(self.client.get(ep).status_code, 403)

        # Real system Owner -> 200 across all 6 endpoints
        self._authenticate(self.owner_a)
        for ep in endpoints:
            self.assertEqual(self.client.get(ep).status_code, 200)

    def test_cross_tenant_isolation_across_all_endpoints(self) -> None:
        record_ai_usage_event(
            caller_db=self.db,
            organization_id=self.org_a.id,
            user_id=self.member_a.id,
            operation_type=AIOperationType.RAG_QUERY,
            status_value=AIUsageStatus.SUCCESS,
            provider="openrouter",
            model_name="meta-llama/llama-3.1-8b-instruct",
            token_usage={"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500},
            latency_ms=120,
        )

        # Org B Owner cannot query Org A's URL AND sees 0 events in Org B
        self._authenticate(self.owner_b)
        self.assertEqual(
            self.client.get(f"/organizations/{self.org_a.id}/ai-analytics/overview").status_code,
            403,
        )

        ov_b = self.client.get(f"/organizations/{self.org_b.id}/ai-analytics/overview").json()
        self.assertEqual(ov_b["totalRequests"], 0)
        self.assertIsNone(ov_b["totalTokens"])
        self.assertIsNone(ov_b["estimatedCostUsd"])

        self.assertEqual(
            self.client.get(f"/organizations/{self.org_b.id}/ai-analytics/trends").json()["buckets"],
            [],
        )
        self.assertEqual(
            self.client.get(f"/organizations/{self.org_b.id}/ai-analytics/departments").json()["departments"],
            [],
        )
        self.assertEqual(
            self.client.get(f"/organizations/{self.org_b.id}/ai-analytics/models").json()["models"],
            [],
        )
        self.assertEqual(
            self.client.get(f"/organizations/{self.org_b.id}/ai-analytics/users").json()["users"],
            [],
        )
        self.assertEqual(
            self.client.get(f"/organizations/{self.org_b.id}/ai-analytics/activity").json()["total"],
            0,
        )
        ops_b = self.client.get(f"/organizations/{self.org_b.id}/ai-analytics/operations").json()
        self.assertEqual(ops_b["operations"], [])
        self.assertEqual(ops_b["totalRequests"], 0)

    # ------------------------------------------------------------------
    # 2. Pricing, Coverage & Token Normalization
    # ------------------------------------------------------------------

    def test_pricing_accuracy_free_tiers_unpriced_and_missing_usage(self) -> None:
        # Verified OpenRouter paid: $0.02/1M input + $0.04/1M output
        cost_paid = calculate_estimated_cost(
            provider="openrouter",
            model_name="meta-llama/llama-3.1-8b-instruct",
            input_tokens=1_000_000,
            output_tokens=500_000,
            usage_source=AIUsageSource.PROVIDER_REPORTED,
        )
        self.assertEqual(cost_paid.cost_status, AICostStatus.ESTIMATED)
        self.assertEqual(cost_paid.estimated_cost_usd, Decimal("0.040000"))

        # Record 4 distinct scenarios via ledger service
        # A: OpenRouter verified paid model with tokens
        record_ai_usage_event(
            caller_db=self.db,
            organization_id=self.org_a.id,
            user_id=self.member_a.id,
            operation_type=AIOperationType.RAG_QUERY,
            status_value=AIUsageStatus.SUCCESS,
            provider="openrouter",
            model_name="meta-llama/llama-3.1-8b-instruct",
            token_usage={"prompt_tokens": 500_000, "completion_tokens": 250_000, "total_tokens": 750_000},
            latency_ms=210,
        )
        # B: OpenRouter verified free tier
        record_ai_usage_event(
            caller_db=self.db,
            organization_id=self.org_a.id,
            user_id=self.member_a.id,
            operation_type=AIOperationType.RAG_QUERY,
            status_value=AIUsageStatus.SUCCESS,
            provider="openrouter",
            model_name="meta-llama/llama-3.1-8b-instruct:free",
            token_usage={"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
            latency_ms=95,
        )
        # C: Groq model without verified published schedule -> cost unavailable, tokens preserved
        record_ai_usage_event(
            caller_db=self.db,
            organization_id=self.org_a.id,
            user_id=self.owner_a.id,
            operation_type=AIOperationType.CHAT_GROUNDED,
            status_value=AIUsageStatus.SUCCESS,
            provider="groq",
            model_name="llama-3.3-70b-versatile",
            token_usage={"prompt_tokens": 200, "completion_tokens": 100, "total_tokens": 300},
            latency_ms=140,
        )
        # D: Partial/missing usage -> usage_source unavailable, no zero-filling
        record_ai_usage_event(
            caller_db=self.db,
            organization_id=self.org_a.id,
            user_id=self.owner_a.id,
            operation_type=AIOperationType.RAG_QUERY,
            status_value=AIUsageStatus.SUCCESS,
            provider="openrouter",
            model_name="meta-llama/llama-3.1-8b-instruct",
            token_usage={"prompt_tokens": 120},
            latency_ms=180,
        )

        self._authenticate(self.owner_a)
        ov = self.client.get(f"/organizations/{self.org_a.id}/ai-analytics/overview").json()

        self.assertEqual(ov["totalRequests"], 4)
        self.assertEqual(ov["coverage"]["usageKnownCount"], 3)
        self.assertEqual(ov["coverage"]["usageUnavailableCount"], 1)
        self.assertEqual(ov["coverage"]["costEstimatedCount"], 1)
        self.assertEqual(ov["coverage"]["costFreeCount"], 1)
        self.assertEqual(ov["coverage"]["costUnavailableCount"], 2)
        self.assertEqual(ov["coverage"]["costKnownCount"], 2)
        # 500k * 0.02/1M = 0.01; 250k * 0.04/1M = 0.01 => $0.02 total (only priced + free events sum)
        self.assertEqual(Decimal(str(ov["estimatedCostUsd"])), Decimal("0.020000"))

        models_res = self.client.get(f"/organizations/{self.org_a.id}/ai-analytics/models").json()
        groq_row = next(m for m in models_res["models"] if m["provider"] == "groq")
        self.assertIsNone(groq_row["estimatedCostUsd"])
        self.assertEqual(groq_row["totalTokens"], 300)

    # ------------------------------------------------------------------
    # 3. Historical Department Snapshot Integrity & Unassigned Filtering
    # ------------------------------------------------------------------

    def test_historical_department_snapshot_and_user_deletion_resilience(self) -> None:
        # Give owner_a NO primary dept and TWO secondary departments (Finance, Engineering)
        # Deterministic fallback must pick Engineering (alphabetical before Finance)
        dept_z = Department(
            organization_id=self.org_a.id,
            name="Zeta Ops",
            status=DepartmentStatus.ACTIVE,
        )
        self.db.add(dept_z)
        self.db.flush()
        self.db.add(
            DepartmentMembership(
                organization_membership_id=self.owner_mem_a.id,
                department_id=dept_z.id,
                is_primary=False,
            )
        )
        self.db.add(
            DepartmentMembership(
                organization_membership_id=self.owner_mem_a.id,
                department_id=self.dept_fin.id,
                is_primary=False,
            )
        )
        self.db.commit()

        ev1 = record_ai_usage_event(
            caller_db=self.db,
            organization_id=self.org_a.id,
            user_id=self.owner_a.id,
            operation_type=AIOperationType.RAG_QUERY,
            status_value=AIUsageStatus.SUCCESS,
            provider="test",
            model_name="test-deterministic-v1",
        )
        self.assertIsNotNone(ev1)
        self.assertEqual(ev1.department_id, self.dept_fin.id)
        self.assertEqual(ev1.department_name_snapshot, "Finance")

        # Viewer has NO department -> unassigned event
        ev_unassigned = record_ai_usage_event(
            caller_db=self.db,
            organization_id=self.org_a.id,
            user_id=self.viewer_a.id,
            operation_type=AIOperationType.RAG_QUERY,
            status_value=AIUsageStatus.SUCCESS,
            provider="test",
            model_name="test-deterministic-v1",
        )
        self.assertIsNotNone(ev_unassigned)
        self.assertIsNone(ev_unassigned.department_id)

        # Rename & delete Finance department AFTER event creation -> snapshot string preserved!
        self.db.execute(
            text("DELETE FROM department_memberships WHERE department_id = :did"),
            {"did": str(self.dept_fin.id)},
        )
        self.db.execute(
            text("DELETE FROM departments WHERE id = :did"),
            {"did": str(self.dept_fin.id)},
        )
        self.db.commit()

        # Delete viewer user AFTER event -> event kept with user_id=NULL -> "Removed User"
        self.db.execute(
            text("DELETE FROM organization_memberships WHERE user_id = :uid"),
            {"uid": str(self.viewer_a.id)},
        )
        self.db.execute(
            text("DELETE FROM users WHERE id = :uid"),
            {"uid": str(self.viewer_a.id)},
        )
        self.db.commit()

        self._authenticate(self.owner_a)
        depts = self.client.get(f"/organizations/{self.org_a.id}/ai-analytics/departments").json()
        dept_names = {d["departmentName"] for d in depts["departments"]}
        self.assertIn("Finance", dept_names)
        self.assertIn("Unassigned", dept_names)

        # Filter specifically by department_id=unassigned
        act_unassigned = self.client.get(
            f"/organizations/{self.org_a.id}/ai-analytics/activity",
            params={"department_id": "unassigned"},
        ).json()
        self.assertEqual(act_unassigned["total"], 1)
        self.assertEqual(act_unassigned["items"][0]["userName"], "Removed User")
        self.assertEqual(act_unassigned["items"][0]["departmentName"], "Unassigned")

    # ------------------------------------------------------------------
    # 4. Real RAG / Chat Integration, Internal Titles, Idempotency & No-LLM Paths
    # ------------------------------------------------------------------

    def test_chat_rag_title_idempotency_and_zero_llm_paths(self) -> None:
        secret_doc_chunk = "Confidential project aurora codename secret-8812-omega."
        self._create_grounded_corpus(self.org_a, self.owner_a.id, secret_doc_chunk)

        stub = _ScriptedLLMProvider(
            provider_name="openrouter",
            model_name="meta-llama/llama-3.1-8b-instruct",
            usage={"prompt_tokens": 1000, "completion_tokens": 250, "total_tokens": 1250},
            provider_request_id="or-req-xyz-123",
            latency_ms=65,
            default_answer="Project aurora policy requires documented sign-off [1].",
        )
        set_llm_provider_override(stub)

        # 1. Create a default "New Conversation" and send a grounded chat turn
        self._authenticate(self.member_a)
        conv_res = self.client.post(f"/organizations/{self.org_a.id}/conversations", json={})
        self.assertEqual(conv_res.status_code, 201)
        conv_id = conv_res.json()["id"]

        idem_key = f"turn-{uuid.uuid4().hex[:8]}"
        chat_res = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{conv_id}/chat",
            json={"message": "What does project aurora policy require?"},
            headers={"Idempotency-Key": idem_key},
        )
        self.assertEqual(chat_res.status_code, 200)

        # Replay exact same idempotency key -> MUST NOT record duplicate LLM usage events
        replay_res = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{conv_id}/chat",
            json={"message": "What does project aurora policy require?"},
            headers={"Idempotency-Key": idem_key},
        )
        self.assertEqual(replay_res.status_code, 200)

        # 2. Direct RAG query WITH zero hits & allow_general_knowledge=False -> HTTP 200, ZERO LLM events
        empty_col = Collection(
            id=uuid.uuid4(),
            organization_id=self.org_a.id,
            name="Empty Archive Shelf",
            owner_id=self.owner_a.id,
            description="Empty public collection",
            visibility=CollectionVisibility.PUBLIC.value,
            status=CollectionStatus.ACTIVE.value,
        )
        self.db.add(empty_col)
        self.db.commit()

        no_llm_res = self.client.post(
            f"/organizations/{self.org_a.id}/rag/query",
            json={
                "question": "What is the lunch menu in Mars colony zero-hit query?",
                "collection_id": str(empty_col.id),
                "allow_general_knowledge": False,
            },
        )
        self.assertEqual(no_llm_res.status_code, 200)
        self.assertEqual(no_llm_res.json()["response_mode"], "insufficient_knowledge")

        # 3. Direct RAG query with general knowledge fallback -> rag_query
        rag_res = self.client.post(
            f"/organizations/{self.org_a.id}/rag/query",
            json={"question": "What does project aurora policy require?"},
        )
        self.assertEqual(rag_res.status_code, 200)

        # Inspect Owner analytics
        self._authenticate(self.owner_a)
        ov = self.client.get(f"/organizations/{self.org_a.id}/ai-analytics/overview").json()
        # Expect: 1 chat_grounded + 1 conversation_title + 1 rag_query = 3 events (NO duplicate from replay!)
        self.assertEqual(ov["totalRequests"], 3)
        self.assertEqual(ov["userFacingRequests"], 2)
        self.assertEqual(ov["internalRequests"], 1)
        self.assertEqual(ov["testRequests"], 0)
        self.assertEqual(ov["totalTokens"], 3750)

        act = self.client.get(f"/organizations/{self.org_a.id}/ai-analytics/activity").json()
        ops = {item["operationType"] for item in act["items"]}
        self.assertEqual(
            ops,
            {
                AIOperationType.CHAT_GROUNDED,
                AIOperationType.CONVERSATION_TITLE,
                AIOperationType.RAG_QUERY,
            },
        )

        op_res = self.client.get(f"/organizations/{self.org_a.id}/ai-analytics/operations")
        self.assertEqual(op_res.status_code, 200)
        op_body = op_res.json()
        self.assertEqual(op_body["totalRequests"], 3)
        by_op = {row["operationType"]: row for row in op_body["operations"]}
        self.assertEqual(by_op[AIOperationType.CHAT_GROUNDED]["requestCount"], 1)
        self.assertFalse(by_op[AIOperationType.CHAT_GROUNDED]["isInternal"])
        self.assertEqual(by_op[AIOperationType.RAG_QUERY]["requestCount"], 1)
        self.assertFalse(by_op[AIOperationType.RAG_QUERY]["isInternal"])
        self.assertEqual(by_op[AIOperationType.CONVERSATION_TITLE]["requestCount"], 1)
        self.assertTrue(by_op[AIOperationType.CONVERSATION_TITLE]["isInternal"])

        # Filtered /operations must match filter criteria accurately
        filtered_op = self.client.get(
            f"/organizations/{self.org_a.id}/ai-analytics/operations",
            params={"operation_type": AIOperationType.RAG_QUERY},
        ).json()
        self.assertEqual(filtered_op["totalRequests"], 1)
        self.assertEqual(len(filtered_op["operations"]), 1)
        self.assertEqual(filtered_op["operations"][0]["operationType"], AIOperationType.RAG_QUERY)

        # Metadata-only guarantee: NO secret prompt/chunk/answer strings anywhere in JSON output
        serialized = json.dumps([ov, act]).lower()
        self.assertNotIn("secret-8812-omega", serialized)
        self.assertNotIn("documented sign-off", serialized)
        self.assertNotIn("project aurora", serialized)

    # ------------------------------------------------------------------
    # 5. Failed Provider Calls & Failure Isolation
    # ------------------------------------------------------------------

    def test_failed_llm_call_recorded_and_analytics_failure_never_breaks_chat(self) -> None:
        self._create_grounded_corpus(
            self.org_a,
            self.owner_a.id,
            "All vendor invoices require finance sign-off.",
        )

        failing_stub = _ScriptedLLMProvider(
            provider_name="groq",
            model_name="llama-3.3-70b-versatile",
            raise_exc=LLMRateLimitError("429 quota exceeded"),
        )
        set_llm_provider_override(failing_stub)

        self._authenticate(self.member_a)
        conv = ConversationService(self.db).create_conversation(
            organization_id=self.org_a.id,
            user_id=self.member_a.id,
            data=ConversationCreate(title="Invoice Checks"),
        )
        self.db.commit()

        fail_res = self.client.post(
            f"/organizations/{self.org_a.id}/conversations/{conv.id}/chat",
            json={"message": "What do vendor invoices require?"},
        )
        self.assertEqual(fail_res.status_code, 429)

        # Now restore working provider, and break analytics DB session creation completely
        working_stub = _ScriptedLLMProvider(
            provider_name="test",
            model_name="test-deterministic-v1",
            usage=None,
        )
        set_llm_provider_override(working_stub)

        with patch(
            "app.services.ai_usage_service._create_isolated_session",
            side_effect=RuntimeError("Simulated analytics database outage"),
        ):
            ok_chat = self.client.post(
                f"/organizations/{self.org_a.id}/conversations/{conv.id}/chat",
                json={"message": "What do vendor invoices require?"},
            )
            self.assertEqual(ok_chat.status_code, 200)

            ok_rag = self.client.post(
                f"/organizations/{self.org_a.id}/rag/query",
                json={"question": "What do vendor invoices require?"},
            )
            self.assertEqual(ok_rag.status_code, 200)

        # Verify failed attempt was recorded while outage didn't break chat or record garbage
        self._authenticate(self.owner_a)
        ov = self.client.get(f"/organizations/{self.org_a.id}/ai-analytics/overview").json()
        self.assertEqual(ov["totalRequests"], 1)
        self.assertEqual(ov["failedRequests"], 1)

        act = self.client.get(f"/organizations/{self.org_a.id}/ai-analytics/activity").json()
        self.assertEqual(act["items"][0]["status"], "failed")
        self.assertEqual(act["items"][0]["errorCode"], "llm_rate_limit")

    def test_invalid_filters_return_422(self) -> None:
        self._authenticate(self.owner_a)
        res_date = self.client.get(
            f"/organizations/{self.org_a.id}/ai-analytics/overview",
            params={"start_date": "2026-12-10", "end_date": "2026-12-01"},
        )
        self.assertEqual(res_date.status_code, 422)

        res_dept = self.client.get(
            f"/organizations/{self.org_a.id}/ai-analytics/overview",
            params={"department_id": "not-a-uuid"},
        )
        self.assertEqual(res_dept.status_code, 422)
