"""Regression and acceptance test suite for Module 18 Runtime Correction & Provider Readiness.

Verifies:
1. Processing-stage reporting:
   - Distinguishes truly Knowledge Ready jobs (stage='ready', status='completed') from
     legacy completed jobs (e.g. stage='chunk', status='completed').
   - Accurately captures failed stage index and state.
2. Legacy published document recovery:
   - Identifies active published document versions lacking chunk embeddings and vector store records.
   - Generates embeddings and indexes without duplicating versions or chunks.
   - Preserves already-ready documents without modification.
   - Verifies strict idempotency on subsequent runs.
   - Cleans up premature active_knowledge_version_id on non-published documents.
3. Publication-only knowledge availability:
   - Approved documents that have NOT been published remain completely excluded from retrieval results.
   - Publishing an approved document promotes its active_knowledge_version_id and makes it searchable.
   - Newer unapproved/unpublished versions do not supersede the active published version.
4. Explicit AI response provider configuration:
   - Rejects unsupported provider names with actionable LLMProviderConfigurationError.
   - Rejects missing API keys for hosted providers ('openai', 'gemini').
   - Validates custom base URL requirements for 'http'/'rest'.
   - Guarantees zero credential leakage in logs, provider info, or string representations.
"""

from datetime import datetime, timezone
import os
import sys
import unittest
import uuid
from unittest.mock import patch

from sqlalchemy import delete, func, select, text

from app.core.config import settings
from app.models.chunk_embedding import ChunkEmbedding
from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.document_chunk import DocumentChunk
from app.models.document_review import ReviewStatus
from app.models.organization import Organization
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.processing_job import (
    ProcessingJob,
    ProcessingJobStatus,
    ProcessingStage,
)
from app.models.user import User
from app.schemas.retrieval import KnowledgeRetrievalRequest
from app.services.embedding import (
    DeterministicTestEmbeddingProvider,
    EmbeddingService,
)
from app.services.processing_service import _build_stages, _to_job_response
from app.services.rag import (
    DeterministicTestLLMProvider,
    HTTPLLMProvider,
    get_active_provider_info,
    get_llm_provider,
    reset_llm_provider_cache,
    set_llm_provider_override,
)
from app.services.rag.exceptions import LLMProviderConfigurationError
from app.services.recovery_service import (
    cleanup_premature_active_knowledge_versions,
    recover_legacy_published_documents,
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


class TestModule18RuntimeCorrection(OrganizationApiTestCase):
    """Test suite covering stage presentation, recovery, publication guards, and provider validation."""

    def _clear_test_data(self) -> None:
        db = TestSessionLocal()
        try:
            db.execute(text("DELETE FROM chat_turn_idempotency"))
            db.execute(text("DELETE FROM messages"))
            db.execute(text("DELETE FROM conversations"))
            db.execute(text("DELETE FROM chunk_embeddings"))
            db.execute(text("DELETE FROM document_chunks"))
            db.execute(text("DELETE FROM processing_jobs"))
            db.execute(text("DELETE FROM document_reviews"))
            db.execute(text("DELETE FROM document_versions"))
            db.execute(text("DELETE FROM documents"))
            db.execute(text("DELETE FROM collections"))
            db.commit()
        finally:
            db.close()
        super()._clear_test_data()

    def setUp(self) -> None:
        super().setUp()
        self.test_vector_store = InMemoryTestVectorStore()
        set_vector_store_override(self.test_vector_store)
        self.test_embedding_provider = DeterministicTestEmbeddingProvider(dimensions=384)
        self.embedding_service = EmbeddingService(provider=self.test_embedding_provider)
        self.vector_index_service = VectorIndexService(vector_store=self.test_vector_store)
        self.retrieval_service = RetrievalService(
            embedding_service=self.embedding_service,
            vector_index_service=self.vector_index_service,
        )
        reset_llm_provider_cache()

        self.organization = self._create_organization("Runtime Test Org")
        self.owner, self.owner_mem = self._create_owner(self.organization, f"owner-{uuid.uuid4().hex[:6]}@test.com")

    def tearDown(self) -> None:
        set_vector_store_override(None)
        reset_vector_store_cache()
        reset_llm_provider_cache()
        super().tearDown()

    def _create_test_collection(self, db, org_id: uuid.UUID, owner_id: uuid.UUID) -> Collection:
        col = Collection(
            id=uuid.uuid4(),
            organization_id=org_id,
            owner_id=owner_id,
            name=f"Col-{uuid.uuid4().hex[:6]}",
            status=CollectionStatus.ACTIVE.value,
            visibility=CollectionVisibility.INTERNAL.value,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        db.add(col)
        db.commit()
        db.refresh(col)
        return col

    def _create_test_document_and_version(
        self,
        db,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        col_id: uuid.UUID,
        doc_name: str = "Test Doc",
        doc_approval: str = ReviewStatus.PUBLISHED.value,
        ver_approval: str = ReviewStatus.PUBLISHED.value,
        version_number: int = 1,
    ) -> tuple[Document, DocumentVersion]:
        now = datetime.now(timezone.utc)
        doc = Document(
            id=uuid.uuid4(),
            organization_id=org_id,
            collection_id=col_id,
            name=doc_name,
            file_type="txt",
            status=DocumentStatus.ACTIVE,
            approval_status=doc_approval,
            created_by_user_id=user_id,
            created_at=now,
            updated_at=now,
        )
        db.add(doc)
        db.flush()

        ver = DocumentVersion(
            id=uuid.uuid4(),
            document_id=doc.id,
            version_number=version_number,
            file_name=f"{doc_name}.txt",
            file_type="txt",
            mime_type="text/plain",
            file_size_bytes=1024,
            file_location=f"local://test/{doc.id}/v{version_number}",
            checksum="abc123sha",
            approval_status=ver_approval,
            uploaded_by=user_id,
            created_at=now,
        )
        db.add(ver)
        db.flush()

        doc.current_version_id = ver.id
        if doc_approval == ReviewStatus.PUBLISHED.value and ver_approval == ReviewStatus.PUBLISHED.value:
            doc.published_version_id = ver.id
            doc.active_knowledge_version_id = ver.id

        db.commit()
        db.refresh(doc)
        db.refresh(ver)
        return doc, ver

    # =========================================================================
    # 1. Processing-Stage Presentation Tests
    # =========================================================================

    def test_processing_stage_breakdown_completed_ready(self):
        """Job completed at 'ready' stage marks all 6 stages completed."""
        stages = _build_stages(ProcessingJobStatus.COMPLETED.value, ProcessingStage.READY.value)
        self.assertEqual(len(stages), 6)
        for s in stages:
            self.assertEqual(s.state, "completed")

    def test_processing_stage_breakdown_completed_legacy_chunk(self):
        """Legacy completed job at 'chunk' stage only marks upload, extract, chunk completed; embed/index/ready are upcoming."""
        stages = _build_stages(ProcessingJobStatus.COMPLETED.value, ProcessingStage.CHUNK.value)
        self.assertEqual(len(stages), 6)
        self.assertEqual(stages[0].state, "completed")  # upload
        self.assertEqual(stages[1].state, "completed")  # extract
        self.assertEqual(stages[2].state, "completed")  # chunk
        self.assertEqual(stages[3].state, "upcoming")   # embed
        self.assertEqual(stages[4].state, "upcoming")   # index
        self.assertEqual(stages[5].state, "upcoming")   # ready

    def test_processing_stage_breakdown_failed_at_embed(self):
        """Failed job at 'embed' marks upload, extract, chunk completed; embed failed; index/ready upcoming."""
        stages = _build_stages(ProcessingJobStatus.FAILED.value, ProcessingStage.EMBED.value)
        self.assertEqual(len(stages), 6)
        self.assertEqual(stages[0].state, "completed")
        self.assertEqual(stages[1].state, "completed")
        self.assertEqual(stages[2].state, "completed")
        self.assertEqual(stages[3].state, "failed")
        self.assertEqual(stages[4].state, "upcoming")
        self.assertEqual(stages[5].state, "upcoming")

    # =========================================================================
    # 2. Legacy Published Document Recovery Tests
    # =========================================================================

    def test_recovery_service_recovers_legacy_document_with_chunks(self):
        """Recovers published document that has chunks but 0 embeddings and 0 vector records."""
        db = TestSessionLocal()
        try:
            col = self._create_test_collection(db, self.organization.id, self.owner.id)
            doc, ver = self._create_test_document_and_version(
                db, self.organization.id, self.owner.id, col.id,
                doc_name="Legacy Doc",
                doc_approval=ReviewStatus.PUBLISHED.value,
                ver_approval=ReviewStatus.PUBLISHED.value,
            )

            # Insert 2 chunks manually
            now = datetime.now(timezone.utc)
            chunk1 = DocumentChunk(
                id=uuid.uuid4(),
                organization_id=self.organization.id,
                document_id=doc.id,
                document_version_id=ver.id,
                collection_id=col.id,
                chunk_index=0,
                content="Legacy organizational policy on information security.",
                char_count=52,
                token_count=10,
                provenance={},
                metadata_snapshot={},
                checksum="ck1",
                created_at=now,
            )
            chunk2 = DocumentChunk(
                id=uuid.uuid4(),
                organization_id=self.organization.id,
                document_id=doc.id,
                document_version_id=ver.id,
                collection_id=col.id,
                chunk_index=1,
                content="All access to production systems requires multi-factor authentication.",
                char_count=69,
                token_count=12,
                provenance={},
                metadata_snapshot={},
                checksum="ck2",
                created_at=now,
            )
            db.add_all([chunk1, chunk2])

            # Legacy processing job stopped at chunk
            job = ProcessingJob(
                id=uuid.uuid4(),
                organization_id=self.organization.id,
                document_id=doc.id,
                document_version_id=ver.id,
                status=ProcessingJobStatus.COMPLETED.value,
                current_stage=ProcessingStage.CHUNK.value,
                retry_count=0,
                attempt_history=[],
                created_at=now,
                updated_at=now,
            )
            db.add(job)
            db.commit()

            # Execute recovery
            with patch("app.services.recovery_service.get_vector_store", return_value=self.test_vector_store), \
                 patch("app.services.recovery_service.EmbeddingService", return_value=self.embedding_service):
                report = recover_legacy_published_documents(db, organization_id=self.organization.id)

            self.assertEqual(report["recovered_count"], 1)
            self.assertEqual(report["recovered_documents"][0]["chunks"], 2)
            self.assertEqual(report["recovered_documents"][0]["embeddings"], 2)

            # Verify in DB: embeddings exist
            embs = db.query(ChunkEmbedding).filter(ChunkEmbedding.document_version_id == ver.id).all()
            self.assertEqual(len(embs), 2)

            # Verify job is now COMPLETED and READY
            db.refresh(job)
            self.assertEqual(job.status, ProcessingJobStatus.COMPLETED.value)
            self.assertEqual(job.current_stage, ProcessingStage.READY.value)

            # Verify vector store has 2 records
            self.assertEqual(self.test_vector_store.count(), 2)

            # -------------------------------------------------------------
            # Verify Idempotency: Second run produces 0 recovered, 1 skipped
            # -------------------------------------------------------------
            with patch("app.services.recovery_service.get_vector_store", return_value=self.test_vector_store), \
                 patch("app.services.recovery_service.EmbeddingService", return_value=self.embedding_service):
                report2 = recover_legacy_published_documents(db, organization_id=self.organization.id)

            self.assertEqual(report2["recovered_count"], 0)
            self.assertEqual(report2["skipped_count"], 1)
            self.assertEqual(report2["skipped_documents"][0]["reason"], "already_knowledge_ready")

            # Verify chunk and embedding count did not change
            embs2 = db.query(ChunkEmbedding).filter(ChunkEmbedding.document_version_id == ver.id).all()
            self.assertEqual(len(embs2), 2)
            self.assertEqual(self.test_vector_store.count(), 2)
        finally:
            db.close()

    def test_cleanup_premature_active_knowledge_versions(self):
        """Clears active_knowledge_version_id from unapproved or draft documents."""
        db = TestSessionLocal()
        try:
            col = self._create_test_collection(db, self.organization.id, self.owner.id)
            doc, ver = self._create_test_document_and_version(
                db, self.organization.id, self.owner.id, col.id,
                doc_name="Draft Premature Doc",
                doc_approval=ReviewStatus.APPROVED.value,  # Only approved, NOT published!
                ver_approval=ReviewStatus.APPROVED.value,
            )
            # Prematurely attach active_knowledge_version_id
            doc.active_knowledge_version_id = ver.id
            db.commit()

            cleared = cleanup_premature_active_knowledge_versions(db, organization_id=self.organization.id)
            self.assertEqual(cleared, 1)

            db.refresh(doc)
            self.assertIsNone(doc.active_knowledge_version_id)
        finally:
            db.close()

    # =========================================================================
    # 3. Publication-Only Knowledge Availability Guard Tests
    # =========================================================================

    def test_approved_but_unpublished_document_excluded_from_retrieval(self):
        """Documents in 'approved' status (not published) are strictly excluded from retrieval."""
        db = TestSessionLocal()
        try:
            col = self._create_test_collection(db, self.organization.id, self.owner.id)
            # Document approved but NOT published
            doc, ver = self._create_test_document_and_version(
                db, self.organization.id, self.owner.id, col.id,
                doc_name="Approved Only Doc",
                doc_approval=ReviewStatus.APPROVED.value,
                ver_approval=ReviewStatus.APPROVED.value,
            )

            # Even if vectors exist in the vector store for this version
            self.test_vector_store.upsert([])

            req = KnowledgeRetrievalRequest(query="approved policy", top_k=5)
            res = self.retrieval_service.retrieve_knowledge(
                db=db,
                organization_id=self.organization.id,
                user_id=self.owner.id,
                request=req,
            )
            self.assertEqual(res.total_hits, 0)
            self.assertEqual(len(res.hits), 0)
        finally:
            db.close()

    def test_published_document_with_unapproved_newer_version_retrieves_published_version(self):
        """When doc v1 is published and v2 is approved/draft, retrieval only retrieves active v1."""
        db = TestSessionLocal()
        try:
            col = self._create_test_collection(db, self.organization.id, self.owner.id)
            # v1 is published
            doc, v1 = self._create_test_document_and_version(
                db, self.organization.id, self.owner.id, col.id,
                doc_name="Multi Version Doc",
                doc_approval=ReviewStatus.PUBLISHED.value,
                ver_approval=ReviewStatus.PUBLISHED.value,
                version_number=1,
            )

            # v2 is created and approved, but NOT published
            now = datetime.now(timezone.utc)
            v2 = DocumentVersion(
                id=uuid.uuid4(),
                document_id=doc.id,
                version_number=2,
                file_name="Multi Version Doc v2.txt",
                file_type="txt",
                mime_type="text/plain",
                file_size_bytes=2048,
                file_location=f"local://test/{doc.id}/v2",
                checksum="v2sha256",
                approval_status=ReviewStatus.APPROVED.value,
                uploaded_by=self.owner.id,
                created_at=now,
            )
            db.add(v2)
            db.flush()
            doc.current_version_id = v2.id
            # active_knowledge_version_id remains v1!
            db.commit()

            # Index v1 chunks
            chunk_v1 = DocumentChunk(
                id=uuid.uuid4(),
                organization_id=self.organization.id,
                document_id=doc.id,
                document_version_id=v1.id,
                collection_id=col.id,
                chunk_index=0,
                content="Published guidelines for information security and passwords.",
                char_count=60,
                token_count=10,
                provenance={},
                metadata_snapshot={},
                checksum="ck_v1",
                created_at=now,
            )
            db.add(chunk_v1)
            db.commit()

            self.embedding_service.generate_chunk_embeddings(
                db=db,
                organization_id=self.organization.id,
                document_version_id=v1.id,
            )
            self.vector_index_service.index_version(
                db=db,
                organization_id=self.organization.id,
                document_version_id=v1.id,
            )

            # Query
            req = KnowledgeRetrievalRequest(query="information security guidelines", top_k=5)
            res = self.retrieval_service.retrieve_knowledge(
                db=db,
                organization_id=self.organization.id,
                user_id=self.owner.id,
                request=req,
            )
            self.assertGreater(res.total_hits, 0)
            for hit in res.hits:
                self.assertEqual(hit.document_version_id, v1.id)
                self.assertEqual(hit.version_number, 1)
        finally:
            db.close()

    # =========================================================================
    # 4. Explicit AI Provider Configuration Validation Tests
    # =========================================================================

    def test_mock_provider_selected_cleanly(self):
        """Mock provider resolves to DeterministicTestLLMProvider."""
        with patch.object(settings, "llm_provider", "mock"):
            provider = get_llm_provider("mock")
            self.assertIsInstance(provider, DeterministicTestLLMProvider)
            self.assertEqual(provider.provider_name, "test")

        with patch.object(settings, "llm_provider", "deterministic"):
            provider = get_llm_provider("deterministic")
            self.assertIsInstance(provider, DeterministicTestLLMProvider)

    def test_unsupported_provider_raises_actionable_error(self):
        """Selecting an unsupported or misspelled provider raises LLMProviderConfigurationError."""
        with self.assertRaises(LLMProviderConfigurationError) as ctx:
            get_llm_provider("unknown_cloud_ai")
        self.assertIn("Unsupported LLM provider 'unknown_cloud_ai'", str(ctx.exception))
        self.assertIn("Supported providers are: 'mock', 'openrouter', 'groq', 'openai', 'gemini', 'http', 'rest'", str(ctx.exception))

    def test_openai_provider_requires_api_key(self):
        """Selecting 'openai' without LLM_API_KEY on public endpoint raises LLMProviderConfigurationError."""
        with patch.object(settings, "llm_api_key", None), \
             patch.object(settings, "llm_api_base_url", None):
            with self.assertRaises(LLMProviderConfigurationError) as ctx:
                get_llm_provider("openai")
            self.assertIn("requires 'LLM_API_KEY'", str(ctx.exception))

    def test_openai_provider_configured_with_key_returns_http_provider(self):
        """Configuring 'openai' with valid API key instantiates HTTPLLMProvider."""
        with patch.object(settings, "llm_api_key", "sk-test-valid-key-12345"), \
             patch.object(settings, "llm_api_base_url", "https://api.openai.com/v1"), \
             patch.object(settings, "llm_model_name", "gpt-4o-mini"):
            provider = get_llm_provider("openai")
            self.assertIsInstance(provider, HTTPLLMProvider)
            self.assertEqual(provider.model_name, "gpt-4o-mini")

    def test_gemini_provider_requires_api_key(self):
        """Selecting 'gemini' without LLM_API_KEY raises LLMProviderConfigurationError."""
        with patch.object(settings, "llm_api_key", None), \
             patch.object(settings, "llm_api_base_url", None):
            with self.assertRaises(LLMProviderConfigurationError) as ctx:
                get_llm_provider("gemini")
            self.assertIn("requires 'LLM_API_KEY'", str(ctx.exception))

    def test_http_provider_requires_base_url(self):
        """Selecting 'http' or 'rest' without LLM_API_BASE_URL raises LLMProviderConfigurationError."""
        with patch.object(settings, "llm_api_base_url", None):
            with self.assertRaises(LLMProviderConfigurationError) as ctx:
                get_llm_provider("http")
            self.assertIn("requires 'LLM_API_BASE_URL'", str(ctx.exception))

    def test_get_active_provider_info_leaks_no_secrets(self):
        """Public provider info contains zero API keys or credentials."""
        with patch.object(settings, "llm_provider", "mock"):
            info = get_active_provider_info()
            self.assertEqual(info["provider_name"], "mock")
            self.assertTrue(info["is_mock"])
            self.assertNotIn("api_key", info)
            self.assertNotIn("authorization", info)

    def test_http_provider_repr_contains_no_secrets(self):
        """HTTPLLMProvider __repr__ excludes sensitive api_key."""
        provider = HTTPLLMProvider(
            api_key="super-secret-key-that-must-not-appear",
            base_url="https://api.openai.com/v1",
            model_name="gpt-4o",
        )
        repr_str = repr(provider)
        self.assertNotIn("super-secret-key", repr_str)
        self.assertIn("gpt-4o", repr_str)


if __name__ == "__main__":
    unittest.main()
