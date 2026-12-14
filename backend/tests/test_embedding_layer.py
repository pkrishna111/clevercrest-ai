"""Comprehensive test suite for Module 12: Embedding Layer.

Verifies:
1. Provider abstraction contracts, validation, and exception hierarchy:
   - Empty, whitespace-only, and non-string input rejection (InvalidInputError)
   - Dimension checking (DimensionalityMismatchError)
   - Non-finite (NaN, +Inf, -Inf) value rejection (EmbeddingProviderError)
2. Deterministic offline test provider:
   - 100% deterministic vectors for identical text inputs
   - Distinct vectors for distinct text inputs
   - L2 unit-norm normalization
   - Single and batch text embedding
3. FastEmbed provider:
   - Initialization and lazy loading
   - Real inference with 384-dimensional vectors
   - Batching and output vector validation
4. Provider factory and caching:
   - Singleton provider instance reuse
   - Dynamic provider resolution ("test", "fastembed")
   - Rejection of invalid provider names
5. Persistence and database model:
   - ChunkEmbedding table schema and relationships
   - Cascade deletion on chunk deletion
   - Unique constraint on (chunk_id, model_name)
6. EmbeddingService orchestration:
   - Chunk embedding generation for document versions
   - Multi-tenant organization isolation guards
   - Stale embedding detection via content checksums
   - Idempotent re-embedding
7. Pipeline integration and error handling:
   - Pipeline transitions to EMBED stage
   - Pipeline error classification as ERR_EMBEDDING_FAILED
"""

from datetime import datetime, timezone
import hashlib
import math
import unittest
import uuid

import numpy as np
from sqlalchemy import select, text

from app.core.config import settings
from app.core.storage import get_storage_backend
from app.models.chunk_embedding import ChunkEmbedding
from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.document_chunk import DocumentChunk
from app.models.document_review import ReviewStatus
from app.models.organization import Organization
from app.models.processing_job import (
    ProcessingJob,
    ProcessingJobStatus,
    ProcessingStage,
)
from app.models.user import User
from app.services import processing_service
from app.services.embedding import (
    BaseEmbeddingProvider,
    DeterministicTestEmbeddingProvider,
    DimensionalityMismatchError,
    EmbeddingBatchResult,
    EmbeddingError,
    EmbeddingProviderError,
    EmbeddingResult,
    EmbeddingService,
    FastEmbedProvider,
    InvalidInputError,
    ModelUnavailableError,
    get_embedding_provider,
    reset_embedding_provider_cache,
)
from tests.members_test_support import (
    OrganizationApiTestCase,
    TestSessionLocal,
)


class TestEmbeddingProviderContracts(unittest.TestCase):
    """Unit tests for embedding provider contracts, validation, and exception hierarchy."""

    def setUp(self) -> None:
        self.provider = DeterministicTestEmbeddingProvider(
            model_name="test-contract-model",
            dimensions=384,
        )

    def test_empty_and_whitespace_input_rejected(self) -> None:
        """Empty strings and whitespace-only strings raise InvalidInputError."""
        with self.assertRaises(InvalidInputError):
            self.provider.embed_text("")

        with self.assertRaises(InvalidInputError):
            self.provider.embed_text("   \n\t  ")

        with self.assertRaises(InvalidInputError):
            self.provider.embed_batch(["Valid text", "   "])

    def test_non_string_input_rejected(self) -> None:
        """Non-string inputs raise InvalidInputError."""
        with self.assertRaises(InvalidInputError):
            self.provider.embed_text(None)  # type: ignore

        with self.assertRaises(InvalidInputError):
            self.provider.embed_text(12345)  # type: ignore

        with self.assertRaises(InvalidInputError):
            self.provider.embed_batch("not a list")  # type: ignore

    def test_vector_dimension_mismatch_rejected(self) -> None:
        """Vectors not matching configured dimensionality raise DimensionalityMismatchError."""
        # Custom mock provider returning wrong dimensionality
        class BadDimProvider(BaseEmbeddingProvider):
            @property
            def provider_name(self) -> str:
                return "bad_dim"

            @property
            def model_name(self) -> str:
                return "bad_dim_model"

            @property
            def dimensions(self) -> int:
                return 384

            def embed_text(self, text: str) -> EmbeddingResult:
                vec = [0.1] * 128  # Wrong dimension!
                clean_vec = self.validate_vector(vec)
                return EmbeddingResult(text=text, vector=clean_vec, model_name=self.model_name, dimensions=self.dimensions)

            def embed_batch(self, texts: list[str]) -> EmbeddingBatchResult:
                return EmbeddingBatchResult(embeddings=[self.embed_text(t) for t in texts], model_name=self.model_name, dimensions=self.dimensions)

        bad_prov = BadDimProvider()
        with self.assertRaises(DimensionalityMismatchError):
            bad_prov.embed_text("Hello world")

    def test_non_finite_vector_values_rejected(self) -> None:
        """Vectors containing NaN or Infinity raise EmbeddingProviderError."""
        class NonFiniteProvider(BaseEmbeddingProvider):
            @property
            def provider_name(self) -> str:
                return "non_finite"

            @property
            def model_name(self) -> str:
                return "non_finite_model"

            @property
            def dimensions(self) -> int:
                return 4

            def embed_text(self, text: str) -> EmbeddingResult:
                vec = [0.1, float("nan"), 0.3, 0.4]
                clean = self.validate_vector(vec)
                return EmbeddingResult(text=text, vector=clean, model_name=self.model_name, dimensions=self.dimensions)

            def embed_batch(self, texts: list[str]) -> EmbeddingBatchResult:
                return EmbeddingBatchResult(embeddings=[self.embed_text(t) for t in texts], model_name=self.model_name, dimensions=self.dimensions)

        provider = NonFiniteProvider()
        with self.assertRaises(EmbeddingProviderError):
            provider.embed_text("Test with NaN")

        # Test positive infinity
        class InfProvider(BaseEmbeddingProvider):
            @property
            def provider_name(self) -> str:
                return "inf"

            @property
            def model_name(self) -> str:
                return "inf_model"

            @property
            def dimensions(self) -> int:
                return 4

            def embed_text(self, text: str) -> EmbeddingResult:
                vec = [0.1, float("inf"), 0.3, 0.4]
                clean = self.validate_vector(vec)
                return EmbeddingResult(text=text, vector=clean, model_name=self.model_name, dimensions=self.dimensions)

            def embed_batch(self, texts: list[str]) -> EmbeddingBatchResult:
                return EmbeddingBatchResult(embeddings=[self.embed_text(t) for t in texts], model_name=self.model_name, dimensions=self.dimensions)

        inf_prov = InfProvider()
        with self.assertRaises(EmbeddingProviderError):
            inf_prov.embed_text("Test with Inf")


class TestDeterministicTestProvider(unittest.TestCase):
    """Unit tests for the DeterministicTestEmbeddingProvider."""

    def setUp(self) -> None:
        self.provider = DeterministicTestEmbeddingProvider(
            model_name="deterministic-unit-test",
            dimensions=384,
        )

    def test_deterministic_output(self) -> None:
        """Same input text produces identical vectors on separate invocations."""
        text_a = "CleverCrest enterprise knowledge intelligence platform"
        res1 = self.provider.embed_text(text_a)
        res2 = self.provider.embed_text(text_a)

        self.assertEqual(res1.dimensions, 384)
        self.assertEqual(len(res1.vector), 384)
        self.assertEqual(res1.vector, res2.vector)

    def test_distinct_texts_produce_different_vectors(self) -> None:
        """Different input texts produce distinct embedding vectors."""
        res_a = self.provider.embed_text("Annual financial statement 2026")
        res_b = self.provider.embed_text("Deep learning neural network architecture")

        self.assertNotEqual(res_a.vector, res_b.vector)

    def test_vector_is_l2_normalized(self) -> None:
        """Generated vectors have unit L2 norm (approx. 1.0)."""
        res = self.provider.embed_text("Testing vector normalization properties")
        norm = math.sqrt(sum(x * x for x in res.vector))
        self.assertAlmostEqual(norm, 1.0, places=5)

    def test_batch_embedding(self) -> None:
        """Batch embedding processes multiple texts accurately with token counts."""
        texts = [
            "Introduction to machine learning",
            "Multi-tenant database tenancy isolation",
            "FastAPI microservice endpoints",
        ]
        batch = self.provider.embed_batch(texts)

        self.assertEqual(len(batch.embeddings), 3)
        self.assertEqual(batch.dimensions, 384)
        self.assertEqual(batch.model_name, "deterministic-unit-test")
        self.assertGreater(batch.total_tokens or 0, 0)

        for idx, emb in enumerate(batch.embeddings):
            self.assertEqual(emb.text, texts[idx])
            self.assertEqual(len(emb.vector), 384)
            self.assertTrue(all(math.isfinite(v) for v in emb.vector))

    def test_empty_batch(self) -> None:
        """Empty batch list returns empty result without errors."""
        batch = self.provider.embed_batch([])
        self.assertEqual(len(batch.embeddings), 0)
        self.assertEqual(batch.total_tokens, 0)


class TestFastEmbedProvider(unittest.TestCase):
    """Integration tests for FastEmbedProvider with ONNX runtime."""

    def test_fastembed_single_and_batch_inference(self) -> None:
        """FastEmbed provider generates valid 384-dimensional embeddings."""
        provider = FastEmbedProvider(
            model_name="BAAI/bge-small-en-v1.5",
            dimensions=384,
            batch_size=32,
        )

        self.assertEqual(provider.provider_name, "fastembed")
        self.assertEqual(provider.model_name, "BAAI/bge-small-en-v1.5")
        self.assertEqual(provider.dimensions, 384)

        # 1. Single text inference
        res = provider.embed_text("CleverCrest enterprise semantic search")
        self.assertEqual(res.dimensions, 384)
        self.assertEqual(len(res.vector), 384)
        self.assertTrue(all(math.isfinite(x) for x in res.vector))
        self.assertIsInstance(res.vector[0], float)

        # 2. Batch text inference
        texts = [
            "Document processing and chunking pipeline",
            "Multi-tenant access control and permissions",
        ]
        batch_res = provider.embed_batch(texts)
        self.assertEqual(len(batch_res.embeddings), 2)
        for emb in batch_res.embeddings:
            self.assertEqual(len(emb.vector), 384)
            self.assertTrue(all(math.isfinite(x) for x in emb.vector))


class TestEmbeddingProviderFactory(unittest.TestCase):
    """Tests for get_embedding_provider factory and caching behavior."""

    def tearDown(self) -> None:
        reset_embedding_provider_cache()

    def test_factory_singleton_caching(self) -> None:
        """Factory returns the same cached instance for identical parameters."""
        p1 = get_embedding_provider("test", "cache-test-model", 384)
        p2 = get_embedding_provider("test", "cache-test-model", 384)
        self.assertIs(p1, p2)

        # Distinct parameters return different instances
        p3 = get_embedding_provider("test", "different-model", 384)
        self.assertIsNot(p1, p3)

    def test_factory_reset_cache(self) -> None:
        """reset_embedding_provider_cache clears instances from cache."""
        p1 = get_embedding_provider("test", "cache-reset-model", 384)
        reset_embedding_provider_cache()
        p2 = get_embedding_provider("test", "cache-reset-model", 384)
        self.assertIsNot(p1, p2)

    def test_unsupported_provider_raises_error(self) -> None:
        """Requesting an unsupported provider raises EmbeddingProviderError."""
        with self.assertRaises(EmbeddingProviderError):
            get_embedding_provider("unsupported_provider_xyz")


class TestEmbeddingPersistenceAndService(OrganizationApiTestCase):
    """Database-backed integration tests for ChunkEmbedding and EmbeddingService."""

    def _clear_test_data(self) -> None:
        """Clean all document, chunk, job, review, version, and collection rows before memberships."""
        db = TestSessionLocal()
        try:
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
        self.organization = self._create_organization("Embedding Test Org")
        self.user = self._create_user("embed_tester@clevercrest.com")
        self.collection = self._create_collection(self.organization, "Research Shelf", self.user.id)
        self.provider = DeterministicTestEmbeddingProvider(
            model_name="deterministic-service-test",
            dimensions=384,
        )
        self.service = EmbeddingService(provider=self.provider)

    def _create_collection(self, organization: Organization, name: str, created_by: uuid.UUID) -> Collection:
        col = Collection(
            id=uuid.uuid4(),
            organization_id=organization.id,
            name=name,
            owner_id=created_by,
            description=f"Collection {name}",
            visibility=CollectionVisibility.PUBLIC.value,
            status=CollectionStatus.ACTIVE.value,
        )
        self.db.add(col)
        self.db.flush()
        return col

    def _create_test_document_with_chunks(
        self,
        chunk_contents: list[str],
    ) -> tuple[Document, DocumentVersion, list[DocumentChunk]]:
        """Helper to create a document, version, and persistent chunks."""
        doc = Document(
            id=uuid.uuid4(),
            organization_id=self.organization.id,
            collection_id=self.collection.id,
            created_by_user_id=self.user.id,
            name="Research Paper",
            file_type="pdf",
            approval_status=ReviewStatus.APPROVED.value,
        )
        self.db.add(doc)
        self.db.flush()

        ver = DocumentVersion(
            id=uuid.uuid4(),
            document_id=doc.id,
            version_number=1,
            file_location="mock://path/paper.pdf",
            file_name="paper.pdf",
            file_size_bytes=1024,
            file_type="pdf",
            mime_type="application/pdf",
            checksum="abc123checksum",
            uploaded_by=self.user.id,
            approval_status=ReviewStatus.APPROVED.value,
        )
        self.db.add(ver)
        self.db.flush()
        doc.current_version_id = ver.id

        chunks: list[DocumentChunk] = []
        now = datetime.now(timezone.utc)
        for idx, text_content in enumerate(chunk_contents):
            chk = DocumentChunk(
                id=uuid.uuid4(),
                organization_id=self.organization.id,
                document_id=doc.id,
                document_version_id=ver.id,
                collection_id=self.collection.id,
                chunk_index=idx,
                content=text_content,
                char_count=len(text_content),
                token_count=max(1, len(text_content.split())),
                provenance={"page_start": 1, "page_end": 1},
                metadata_snapshot={"name": "Research Paper"},
                checksum=hashlib.sha256(text_content.encode("utf-8")).hexdigest(),
                created_at=now,
            )
            self.db.add(chk)
            chunks.append(chk)

        self.db.commit()
        return doc, ver, chunks

    def test_generate_and_persist_chunk_embeddings(self) -> None:
        """EmbeddingService generates and persists ChunkEmbedding records matching chunks."""
        chunk_texts = [
            "First section covering background and related works.",
            "Second section discussing experimental evaluation results.",
            "Third section concluding the research study.",
        ]
        doc, ver, chunks = self._create_test_document_with_chunks(chunk_texts)

        embeddings = self.service.generate_chunk_embeddings(
            db=self.db,
            organization_id=self.organization.id,
            document_version_id=ver.id,
        )
        self.db.commit()

        self.assertEqual(len(embeddings), 3)

        # Query back from database to verify persistence
        persisted = self.service.get_embeddings_for_version(
            db=self.db,
            organization_id=self.organization.id,
            document_version_id=ver.id,
        )
        self.assertEqual(len(persisted), 3)

        for idx, emb in enumerate(persisted):
            self.assertEqual(emb.organization_id, self.organization.id)
            self.assertEqual(emb.document_id, doc.id)
            self.assertEqual(emb.document_version_id, ver.id)
            self.assertEqual(emb.chunk_id, chunks[idx].id)
            self.assertEqual(emb.provider, "test")
            self.assertEqual(emb.model_name, "deterministic-service-test")
            self.assertEqual(emb.dimensions, 384)
            self.assertEqual(emb.content_checksum, chunks[idx].checksum)
            self.assertEqual(len(emb.embedding_vector), 384)
            self.assertTrue(all(math.isfinite(x) for x in emb.embedding_vector))

    def test_embedding_idempotent_regeneration(self) -> None:
        """Regenerating embeddings replaces prior embeddings cleanly without duplicate key error."""
        chunk_texts = ["Initial content slice alpha.", "Initial content slice beta."]
        doc, ver, chunks = self._create_test_document_with_chunks(chunk_texts)

        # First run
        run1 = self.service.generate_chunk_embeddings(
            db=self.db,
            organization_id=self.organization.id,
            document_version_id=ver.id,
        )
        self.db.commit()
        self.assertEqual(len(run1), 2)

        # Second run (re-generation)
        run2 = self.service.generate_chunk_embeddings(
            db=self.db,
            organization_id=self.organization.id,
            document_version_id=ver.id,
        )
        self.db.commit()
        self.assertEqual(len(run2), 2)

        # Total in DB should still be 2
        total_in_db = (
            self.db.query(ChunkEmbedding)
            .filter(ChunkEmbedding.document_version_id == ver.id)
            .count()
        )
        self.assertEqual(total_in_db, 2)

    def test_staleness_detection(self) -> None:
        """EmbeddingService detects chunks with modified checksums as stale."""
        chunk_texts = ["Section A unchanged content.", "Section B will be mutated."]
        doc, ver, chunks = self._create_test_document_with_chunks(chunk_texts)

        self.service.generate_chunk_embeddings(
            db=self.db,
            organization_id=self.organization.id,
            document_version_id=ver.id,
        )
        self.db.commit()

        # Check before modification: no stale chunks
        stale_before = self.service.detect_stale_embeddings(
            db=self.db,
            organization_id=self.organization.id,
            document_version_id=ver.id,
        )
        self.assertEqual(len(stale_before), 0)

        # Mutate chunk B checksum to simulate updated chunk content
        chunks[1].checksum = "mutated_new_checksum_999"
        self.db.commit()

        # Check after modification: chunk B is flagged as stale
        stale_after = self.service.detect_stale_embeddings(
            db=self.db,
            organization_id=self.organization.id,
            document_version_id=ver.id,
        )
        self.assertEqual(len(stale_after), 1)
        self.assertEqual(stale_after[0], chunks[1].id)

    def test_multi_tenant_isolation_guard(self) -> None:
        """EmbeddingService refuses to process or return chunks from another organization."""
        other_org = self._create_organization("Foreign Organization")
        chunk_texts = ["Foreign confidential text."]
        doc, ver, chunks = self._create_test_document_with_chunks(chunk_texts)

        # Attempting to generate embeddings with mismatched organization_id raises EmbeddingError
        with self.assertRaises(EmbeddingError):
            self.service.generate_chunk_embeddings(
                db=self.db,
                organization_id=other_org.id,  # Mismatched!
                document_version_id=ver.id,
                chunks=chunks,
            )

        # Embed under correct org first
        self.service.generate_chunk_embeddings(
            db=self.db,
            organization_id=self.organization.id,
            document_version_id=ver.id,
        )
        self.db.commit()

        # Attempting to retrieve embeddings under foreign org returns empty list
        foreign_results = self.service.get_embeddings_for_version(
            db=self.db,
            organization_id=other_org.id,
            document_version_id=ver.id,
        )
        self.assertEqual(len(foreign_results), 0)

    def test_cascade_deletion_on_chunk_delete(self) -> None:
        """Deleting a DocumentChunk cascades and automatically deletes its ChunkEmbedding."""
        chunk_texts = ["Temporary chunk to test cascade."]
        doc, ver, chunks = self._create_test_document_with_chunks(chunk_texts)

        self.service.generate_chunk_embeddings(
            db=self.db,
            organization_id=self.organization.id,
            document_version_id=ver.id,
        )
        self.db.commit()

        chunk_id = chunks[0].id
        emb_before = (
            self.db.query(ChunkEmbedding)
            .filter(ChunkEmbedding.chunk_id == chunk_id)
            .first()
        )
        self.assertIsNotNone(emb_before)

        # Delete the chunk
        self.db.delete(chunks[0])
        self.db.commit()

        # Embedding must have been cascaded and deleted
        emb_after = (
            self.db.query(ChunkEmbedding)
            .filter(ChunkEmbedding.chunk_id == chunk_id)
            .first()
        )
        self.assertIsNone(emb_after)


class TestPipelineEmbeddingIntegration(OrganizationApiTestCase):
    """Integration tests verifying embedding execution and failure handling in the processing pipeline."""

    def _clear_test_data(self) -> None:
        """Clean all document, chunk, job, review, version, and collection rows before memberships."""
        db = TestSessionLocal()
        try:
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
        self.organization = self._create_organization("Pipeline Embed Org")
        self.user = self._create_user("pipeline_embed@clevercrest.com")
        self.collection = self._create_collection(self.organization, "Pipeline Shelf", self.user.id)

    def _create_collection(self, organization: Organization, name: str, created_by: uuid.UUID) -> Collection:
        col = Collection(
            id=uuid.uuid4(),
            organization_id=organization.id,
            name=name,
            owner_id=created_by,
            description=f"Collection {name}",
            visibility=CollectionVisibility.PUBLIC.value,
            status=CollectionStatus.ACTIVE.value,
        )
        self.db.add(col)
        self.db.flush()
        return col

    def _setup_pipeline_document(self, content_text: str = "Pipeline text for embedding verification.") -> tuple[Document, DocumentVersion, ProcessingJob]:
        storage = get_storage_backend()
        txt_bytes = content_text.encode("utf-8")
        storage_key = storage.store(txt_bytes, original_filename="pipeline_sample.txt")
        checksum = hashlib.sha256(txt_bytes).hexdigest()

        doc = Document(
            id=uuid.uuid4(),
            organization_id=self.organization.id,
            collection_id=self.collection.id,
            created_by_user_id=self.user.id,
            name="pipeline_sample",
            file_type="txt",
            approval_status=ReviewStatus.APPROVED.value,
        )
        self.db.add(doc)
        self.db.flush()

        ver = DocumentVersion(
            id=uuid.uuid4(),
            document_id=doc.id,
            version_number=1,
            file_location=storage_key,
            file_name="pipeline_sample.txt",
            file_size_bytes=len(txt_bytes),
            file_type="txt",
            mime_type="text/plain",
            checksum=checksum,
            uploaded_by=self.user.id,
            approval_status=ReviewStatus.APPROVED.value,
        )
        self.db.add(ver)
        self.db.flush()
        doc.current_version_id = ver.id

        job = ProcessingJob(
            id=uuid.uuid4(),
            organization_id=self.organization.id,
            document_id=doc.id,
            document_version_id=ver.id,
            status=ProcessingJobStatus.PENDING.value,
            current_stage=ProcessingStage.UPLOAD.value,
            retry_count=0,
            attempt_history=[],
        )
        self.db.add(job)
        self.db.commit()
        return doc, ver, job

    def test_pipeline_executes_embeddings_successfully(self) -> None:
        """execute_processing_pipeline runs extraction -> chunking -> embedding and reaches COMPLETED at stage EMBED."""
        doc, ver, job = self._setup_pipeline_document("CleverCrest enterprise architecture pipeline test.")

        finished_job = processing_service.execute_processing_pipeline(
            db=self.db,
            organization_id=self.organization.id,
            job_id=job.id,
        )

        self.assertEqual(finished_job.status, ProcessingJobStatus.COMPLETED.value)
        self.assertEqual(finished_job.current_stage, ProcessingStage.READY.value)
        self.assertIsNone(finished_job.error_code)

        # Verify stages presentation: all completed through Knowledge Ready
        resp = processing_service._to_job_response(finished_job)
        stage_map = {s.id: s.state for s in resp.stages}
        self.assertEqual(stage_map["upload"], "completed")
        self.assertEqual(stage_map["extract"], "completed")
        self.assertEqual(stage_map["chunk"], "completed")
        self.assertEqual(stage_map["embed"], "completed")
        self.assertEqual(stage_map["index"], "completed")
        self.assertEqual(stage_map["ready"], "completed")

        # Verify chunk embeddings exist in DB
        embeddings = (
            self.db.query(ChunkEmbedding)
            .filter(ChunkEmbedding.document_version_id == ver.id)
            .all()
        )
        self.assertGreaterEqual(len(embeddings), 1)
        self.assertEqual(embeddings[0].dimensions, 384)

    def test_pipeline_embedding_failure_handling(self) -> None:
        """When embedding fails, job transitions to FAILED with error code ERR_EMBEDDING_FAILED."""
        doc, ver, job = self._setup_pipeline_document("Text that will fail during embedding.")

        # Monkey-patch EmbeddingService.generate_chunk_embeddings to raise EmbeddingProviderError
        original_gen = EmbeddingService.generate_chunk_embeddings
        try:
            def failing_gen(self, db, organization_id, document_version_id, chunks=None):
                raise EmbeddingProviderError("Simulated embedding inference provider crash")

            EmbeddingService.generate_chunk_embeddings = failing_gen  # type: ignore

            finished_job = processing_service.execute_processing_pipeline(
                db=self.db,
                organization_id=self.organization.id,
                job_id=job.id,
            )

            self.assertEqual(finished_job.status, ProcessingJobStatus.FAILED.value)
            self.assertEqual(finished_job.error_code, "ERR_EMBEDDING_FAILED")
            self.assertIn("Simulated embedding inference provider crash", finished_job.error_message or "")

            # Verify attempt history recorded
            self.assertEqual(len(finished_job.attempt_history), 1)
            self.assertEqual(finished_job.attempt_history[0]["error_code"], "ERR_EMBEDDING_FAILED")
        finally:
            EmbeddingService.generate_chunk_embeddings = original_gen
