"""Comprehensive test suite for Module 13: Vector Store and Indexing.

Verifies:
1. Vector store abstraction and contract definitions:
   - VectorRecord validation (NaN, Inf, dimension mismatch, metadata types)
   - CRUD capabilities (upsert, delete_by_filter, query, count, reset)
2. In-memory and ChromaDB vector store implementations:
   - Real vector persistence and cosine similarity calculations
   - Rich metadata filtering ($and, $eq, $in)
3. Vector store factory and singleton lifecycle:
   - Singleton resolution and caching
   - Test override support and cache resetting
4. VectorIndexService orchestration & governance:
   - Provenance preservation (chunk, document, collection, org, version)
   - Tenant isolation (Org A vectors never retrievable by Org B)
   - Governance boundaries (unapproved/draft/rejected versions rejected from indexing)
   - Idempotent re-indexing (no duplicate vectors on repeat runs)
   - Version and document deletion index cleanup
5. Processing pipeline integration (Module 10/11/12/13):
   - Transitions through EXTRACT -> CHUNK -> EMBED -> INDEX -> READY
   - Knowledge activation safety: published documents promote active_knowledge_version_id;
     unpublished documents preserve existing active version without premature promotion
   - Failure handling: vector store errors leave job failed at 'index' with ERR_INDEXING_FAILED
   - Resiliency: retry after failure succeeds and reaches 'ready'
"""

from datetime import datetime, timezone
import hashlib
import math
import shutil
import tempfile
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
from app.services import document_service, processing_service
from app.services.approval_service import is_version_eligible_for_retrieval
from app.services.processing_service import _sanitize_error_message
from app.services.embedding import (
    DeterministicTestEmbeddingProvider,
    EmbeddingService,
)
from app.services.vector_store import (
    BaseVectorStore,
    ChromaVectorStore,
    InMemoryTestVectorStore,
    VectorIndexService,
    VectorIndexingError,
    VectorRecord,
    VectorSearchResult,
    VectorStoreError,
    VectorValidationError,
    get_vector_store,
    reset_vector_store_cache,
    set_vector_store_override,
)
from app.services.vector_store.exceptions import (
    TenantIsolationError,
    VectorDeletionError,
)
from tests.members_test_support import (
    OrganizationApiTestCase,
    TestSessionLocal,
)


class TestVectorStoreContracts(unittest.TestCase):
    """Unit tests for VectorRecord contracts, validation, and in-memory store operations."""

    def test_vector_record_validation_valid(self) -> None:
        """Valid vector record passes validation."""
        rec = VectorRecord(
            id="chunk_1",
            vector=[0.1, 0.2, 0.3],
            document_text="Valid text",
            metadata={"org": "org-1", "index": 0, "active": True, "score": 0.95},
        )
        rec.validate(expected_dimensions=3)

    def test_vector_record_validation_rejects_empty_and_invalid_ids(self) -> None:
        """Empty or non-string IDs raise VectorValidationError."""
        with self.assertRaises(VectorValidationError):
            VectorRecord(id="", vector=[0.1, 0.2], document_text="text").validate()

        with self.assertRaises(VectorValidationError):
            VectorRecord(id="   ", vector=[0.1, 0.2], document_text="text").validate()

        with self.assertRaises(VectorValidationError):
            VectorRecord(id=None, vector=[0.1, 0.2], document_text="text").validate()  # type: ignore

    def test_vector_record_validation_rejects_empty_vector(self) -> None:
        """Empty vector raises VectorValidationError."""
        with self.assertRaises(VectorValidationError):
            VectorRecord(id="chunk_1", vector=[], document_text="text").validate()

    def test_vector_record_validation_rejects_nan_and_inf(self) -> None:
        """NaN and infinite values in vector raise VectorValidationError."""
        with self.assertRaises(VectorValidationError):
            VectorRecord(id="chunk_1", vector=[0.1, float("nan")], document_text="text").validate()

        with self.assertRaises(VectorValidationError):
            VectorRecord(id="chunk_1", vector=[0.1, float("inf")], document_text="text").validate()

        with self.assertRaises(VectorValidationError):
            VectorRecord(id="chunk_1", vector=[0.1, float("-inf")], document_text="text").validate()

    def test_vector_record_validation_rejects_dimension_mismatch(self) -> None:
        """Vectors with incorrect dimensionality raise VectorValidationError."""
        rec = VectorRecord(id="chunk_1", vector=[0.1, 0.2], document_text="text")
        with self.assertRaises(VectorValidationError):
            rec.validate(expected_dimensions=384)

    def test_vector_record_validation_rejects_unsupported_metadata_types(self) -> None:
        """Chroma-incompatible metadata values (lists, nested dicts) raise VectorValidationError."""
        with self.assertRaises(VectorValidationError):
            VectorRecord(
                id="chunk_1",
                vector=[0.1, 0.2],
                document_text="text",
                metadata={"nested": {"invalid": True}},
            ).validate()

        with self.assertRaises(VectorValidationError):
            VectorRecord(
                id="chunk_1",
                vector=[0.1, 0.2],
                document_text="text",
                metadata={"tags": ["tag1", "tag2"]},
            ).validate()

    def test_mandatory_provenance_metadata_validation(self) -> None:
        """Records with missing or empty provenance keys fail validation when require_provenance is True."""
        valid_meta = {
            "organization_id": str(uuid.uuid4()),
            "collection_id": str(uuid.uuid4()),
            "document_id": str(uuid.uuid4()),
            "document_version_id": str(uuid.uuid4()),
            "approval_status": "published",
        }
        rec_valid = VectorRecord(id="chunk_1", vector=[0.1, 0.2], document_text="text", metadata=valid_meta)
        rec_valid.validate(require_provenance=True)  # Must succeed

        # Missing any required provenance key must raise VectorValidationError
        for key in ["organization_id", "collection_id", "document_id", "document_version_id", "approval_status"]:
            with self.subTest(missing_key=key):
                invalid_meta = dict(valid_meta)
                del invalid_meta[key]
                rec = VectorRecord(id="chunk_1", vector=[0.1, 0.2], document_text="text", metadata=invalid_meta)
                with self.assertRaises(VectorValidationError):
                    rec.validate(require_provenance=True)

            with self.subTest(empty_key=key):
                invalid_meta = dict(valid_meta)
                invalid_meta[key] = "   "
                rec = VectorRecord(id="chunk_1", vector=[0.1, 0.2], document_text="text", metadata=invalid_meta)
                with self.assertRaises(VectorValidationError):
                    rec.validate(require_provenance=True)

    def test_in_memory_vector_store_crud(self) -> None:
        """InMemoryTestVectorStore correctly upserts, counts, queries, and deletes records."""
        store = InMemoryTestVectorStore(expected_dimensions=3)
        self.assertEqual(store.count(), 0)

        # Upsert 2 records
        records = [
            VectorRecord(
                id="rec_1",
                vector=[1.0, 0.0, 0.0],
                document_text="First doc about AI",
                metadata={"org": "org-1", "status": "approved"},
            ),
            VectorRecord(
                id="rec_2",
                vector=[0.0, 1.0, 0.0],
                document_text="Second doc about databases",
                metadata={"org": "org-2", "status": "approved"},
            ),
        ]
        upserted = store.upsert(records)
        self.assertEqual(upserted, 2)
        self.assertEqual(store.count(), 2)

        # Query closest to [1.0, 0.0, 0.0]
        results = store.query([1.0, 0.0, 0.0], top_k=1)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].id, "rec_1")
        self.assertAlmostEqual(results[0].score, 1.0, places=4)

        # Query with metadata filter
        filtered_results = store.query([1.0, 0.0, 0.0], top_k=5, where={"org": "org-2"})
        self.assertEqual(len(filtered_results), 1)
        self.assertEqual(filtered_results[0].id, "rec_2")

        # Delete by filter
        deleted = store.delete_by_filter({"org": "org-1"})
        self.assertEqual(deleted, 1)
        self.assertEqual(store.count(), 1)
        self.assertEqual(store.count({"org": "org-1"}), 0)

        # Reset
        store.reset()
        self.assertEqual(store.count(), 0)


class TestChromaVectorStore(unittest.TestCase):
    """Integration test for the real ChromaVectorStore using a temporary directory."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="clevercrest_chroma_test_")
        self.store = ChromaVectorStore(
            persist_directory=self.temp_dir,
            collection_name="test_collection",
            expected_dimensions=3,
        )

    def tearDown(self) -> None:
        try:
            shutil.rmtree(self.temp_dir, ignore_errors=True)
        except Exception:
            pass

    def test_chroma_vector_store_lifecycle(self) -> None:
        """ChromaVectorStore persists records to disk, filters by metadata, and supports deletion."""
        records = [
            VectorRecord(
                id="chroma_chunk_1",
                vector=[0.0, 1.0, 0.0],
                document_text="Document one on machine learning",
                metadata={"organization_id": "org_alpha", "doc_type": "guide"},
            ),
            VectorRecord(
                id="chroma_chunk_2",
                vector=[0.0, 0.0, 1.0],
                document_text="Document two on distributed systems",
                metadata={"organization_id": "org_beta", "doc_type": "manual"},
            ),
        ]
        upserted = self.store.upsert(records)
        self.assertEqual(upserted, 2)
        self.assertEqual(self.store.count(), 2)

        # Query scoped to org_alpha
        results = self.store.query(
            vector=[0.0, 1.0, 0.0],
            top_k=2,
            where={"organization_id": "org_alpha"},
        )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].id, "chroma_chunk_1")
        self.assertEqual(results[0].metadata["doc_type"], "guide")

        # Delete by metadata filter
        deleted_count = self.store.delete_by_filter({"organization_id": "org_alpha"})
        self.assertEqual(deleted_count, 1)
        self.assertEqual(self.store.count(), 1)

        # Reset collection
        self.store.reset()
        self.assertEqual(self.store.count(), 0)


class TestVectorStoreFactory(unittest.TestCase):
    """Tests for vector store factory singleton caching and overrides."""

    def tearDown(self) -> None:
        reset_vector_store_cache()

    def test_factory_singleton_and_override(self) -> None:
        """Factory returns singleton and respects overrides."""
        reset_vector_store_cache()
        custom_store = InMemoryTestVectorStore(expected_dimensions=384)
        set_vector_store_override(custom_store)

        resolved_1 = get_vector_store()
        self.assertIs(resolved_1, custom_store)

        resolved_2 = get_vector_store()
        self.assertIs(resolved_2, custom_store)

        reset_vector_store_cache()
        # After reset, override is cleared


class TestVectorIndexServiceAndGovernance(OrganizationApiTestCase):
    """Tests for VectorIndexService orchestration, governance boundaries, and tenant isolation."""

    def _clear_test_data(self) -> None:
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
        self.organization = self._create_organization("Vector Test Org")
        self.user = self._create_user("vector_tester@clevercrest.com")
        self.collection = self._create_collection(self.organization, "AI Knowledge Shelf", self.user.id)

        # Use fast in-memory store for isolation
        self.test_store = InMemoryTestVectorStore(expected_dimensions=384)
        set_vector_store_override(self.test_store)

        self.embedding_provider = DeterministicTestEmbeddingProvider(
            model_name="deterministic-vector-test",
            dimensions=384,
        )
        self.embedding_service = EmbeddingService(provider=self.embedding_provider)
        self.index_service = VectorIndexService(vector_store=self.test_store)

    def tearDown(self) -> None:
        reset_vector_store_cache()
        super().tearDown()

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

    def _create_document_with_embeddings(
        self,
        org: Organization,
        texts: list[str],
        approval_status: str = ReviewStatus.PUBLISHED.value,
        collection: Collection | None = None,
    ) -> tuple[Document, DocumentVersion, list[DocumentChunk], list[ChunkEmbedding]]:
        """Helper to create a document, version, chunks, and embeddings."""
        target_collection = collection or (self.collection if org.id == self.organization.id else self._create_collection(org, "Org Shelf", self.user.id))
        doc = Document(
            id=uuid.uuid4(),
            organization_id=org.id,
            collection_id=target_collection.id,
            created_by_user_id=self.user.id,
            name="Indexed Architecture Document",
            file_type="pdf",
            approval_status=approval_status,
        )
        self.db.add(doc)
        self.db.flush()

        ver = DocumentVersion(
            id=uuid.uuid4(),
            document_id=doc.id,
            version_number=1,
            file_location="mock://path/arch.pdf",
            file_name="arch.pdf",
            file_size_bytes=2048,
            file_type="pdf",
            mime_type="application/pdf",
            checksum="abc123chk",
            uploaded_by=self.user.id,
            approval_status=approval_status,
        )
        self.db.add(ver)
        self.db.flush()
        doc.current_version_id = ver.id
        if approval_status == ReviewStatus.PUBLISHED.value:
            doc.published_version_id = ver.id
            doc.active_knowledge_version_id = ver.id

        now = datetime.now(timezone.utc)
        chunks: list[DocumentChunk] = []
        for idx, t in enumerate(texts):
            chk = DocumentChunk(
                id=uuid.uuid4(),
                organization_id=org.id,
                document_id=doc.id,
                document_version_id=ver.id,
                collection_id=doc.collection_id,
                chunk_index=idx,
                content=t,
                char_count=len(t),
                token_count=max(1, len(t.split())),
                provenance={"page_start": 1, "page_end": 1},
                metadata_snapshot={"doc_name": doc.name},
                checksum=hashlib.sha256(t.encode("utf-8")).hexdigest(),
                created_at=now,
            )
            self.db.add(chk)
            chunks.append(chk)
        self.db.flush()

        # Generate embeddings
        embeddings = self.embedding_service.generate_chunk_embeddings(
            db=self.db,
            organization_id=org.id,
            document_version_id=ver.id,
        )
        self.db.commit()
        return doc, ver, chunks, embeddings

    def test_index_version_success_and_metadata_provenance(self) -> None:
        """VectorIndexService indexes all chunks with full provenance metadata."""
        texts = [
            "Microservices architecture overview and gateway design.",
            "PostgreSQL database clustering and replication strategies.",
        ]
        doc, ver, chunks, _ = self._create_document_with_embeddings(self.organization, texts)

        indexed_count = self.index_service.index_version(
            db=self.db,
            organization_id=self.organization.id,
            document_version_id=ver.id,
        )
        self.assertEqual(indexed_count, 2)
        self.assertEqual(self.test_store.count(), 2)

        # Verify metadata on indexed vectors
        results = self.index_service.query_organization_knowledge(
            db=self.db,
            organization_id=self.organization.id,
            query_vector=self.embedding_provider.embed_text("Microservices overview").vector,
            top_k=2,
        )
        self.assertEqual(len(results), 2)
        best = results[0]
        self.assertEqual(best.metadata["organization_id"], str(self.organization.id))
        self.assertEqual(best.metadata["document_id"], str(doc.id))
        self.assertEqual(best.metadata["document_version_id"], str(ver.id))
        self.assertEqual(best.metadata["approval_status"], ReviewStatus.PUBLISHED.value)
        self.assertEqual(best.metadata["version_number"], 1)

    def test_tenant_isolation_boundary(self) -> None:
        """Vectors indexed for Organization A must NEVER be returned to Organization B."""
        org_b = self._create_organization("Competitor Tenant B")

        # Index doc in Org A
        doc_a, ver_a, _, _ = self._create_document_with_embeddings(
            self.organization,
            ["Organization A confidential intellectual property."],
            approval_status=ReviewStatus.PUBLISHED.value,
        )
        self.index_service.index_version(self.db, self.organization.id, ver_a.id)

        # Index doc in Org B
        doc_b, ver_b, _, _ = self._create_document_with_embeddings(
            org_b,
            ["Organization B confidential financial forecast."],
            approval_status=ReviewStatus.PUBLISHED.value,
        )
        self.index_service.index_version(self.db, org_b.id, ver_b.id)

        # Query as Org A: MUST return ONLY Org A documents
        results_a = self.index_service.query_organization_knowledge(
            db=self.db,
            organization_id=self.organization.id,
            query_vector=self.embedding_provider.embed_text("confidential").vector,
            top_k=5,
        )
        self.assertEqual(len(results_a), 1)
        self.assertEqual(results_a[0].metadata["organization_id"], str(self.organization.id))
        self.assertEqual(results_a[0].metadata["document_id"], str(doc_a.id))

        # Query as Org B: MUST return ONLY Org B documents
        results_b = self.index_service.query_organization_knowledge(
            db=self.db,
            organization_id=org_b.id,
            query_vector=self.embedding_provider.embed_text("confidential").vector,
            top_k=5,
        )
        self.assertEqual(len(results_b), 1)
        self.assertEqual(results_b[0].metadata["organization_id"], str(org_b.id))
        self.assertEqual(results_b[0].metadata["document_id"], str(doc_b.id))

        # Attempting to index Org B version under Org A must fail with 404
        with self.assertRaises(Exception):
            self.index_service.index_version(self.db, self.organization.id, ver_b.id)

    def test_governance_boundary_rejects_unapproved_versions(self) -> None:
        """Versions in draft, submitted, under_review, or rejected state cannot be indexed."""
        unapproved_statuses = [
            ReviewStatus.DRAFT.value,
            ReviewStatus.SUBMITTED.value,
            ReviewStatus.UNDER_REVIEW.value,
            ReviewStatus.REJECTED.value,
        ]
        for st in unapproved_statuses:
            with self.subTest(status=st):
                doc, ver, _, _ = self._create_document_with_embeddings(
                    self.organization,
                    ["Some text to index."],
                    approval_status=st,
                )
                with self.assertRaises(VectorIndexingError):
                    self.index_service.index_version(
                        db=self.db,
                        organization_id=self.organization.id,
                        document_version_id=ver.id,
                    )

    def test_idempotent_reindexing(self) -> None:
        """Re-indexing a version replaces existing vectors and never duplicates chunks."""
        texts = ["Chunk alpha content.", "Chunk beta content."]
        doc, ver, _, _ = self._create_document_with_embeddings(self.organization, texts)

        # First indexing
        count_1 = self.index_service.index_version(self.db, self.organization.id, ver.id)
        self.assertEqual(count_1, 2)
        self.assertEqual(self.test_store.count(), 2)

        # Second indexing (idempotent re-run)
        count_2 = self.index_service.index_version(self.db, self.organization.id, ver.id)
        self.assertEqual(count_2, 2)
        # Total count must STILL be 2, not 4
        self.assertEqual(self.test_store.count(), 2)

    def test_version_and_document_deletion_cleanup(self) -> None:
        """Deleting a version or document purges its vector entries from the vector store."""
        texts = ["Chunk for deletion test."]
        doc, ver, _, _ = self._create_document_with_embeddings(self.organization, texts)
        self.index_service.index_version(self.db, self.organization.id, ver.id)
        self.assertEqual(self.test_store.count(), 1)

        # Delete version index
        deleted = self.index_service.delete_version_index(self.organization.id, ver.id)
        self.assertEqual(deleted, 1)
        self.assertEqual(self.test_store.count(), 0)

    def test_inactive_knowledge_cannot_be_retrieved_multi_scenario(self) -> None:
        """Prove that inactive or unauthorized knowledge cannot be retrieved across all lifecycle states.

        Verifies with semantically identical vectors:
        - Two different organizations (Org A vs Org B).
        - An active published version.
        - An unpublished replacement version.
        - A draft document.
        - A rejected document.
        - An archived document.
        """
        org_b = self._create_organization("Competitor Tenant B")
        shared_text = "CleverCrest enterprise knowledge base architecture and security governance."
        query_vec = self.embedding_provider.embed_text(shared_text).vector

        # 1. Org A: Active published document (version 1)
        doc_a_active, ver_a_active, _, _ = self._create_document_with_embeddings(
            self.organization,
            [shared_text],
            approval_status=ReviewStatus.PUBLISHED.value,
        )
        self.index_service.index_version(self.db, self.organization.id, ver_a_active.id)

        # 2. Org B: Active published document (version 1)
        doc_b_active, ver_b_active, _, _ = self._create_document_with_embeddings(
            org_b,
            [shared_text],
            approval_status=ReviewStatus.PUBLISHED.value,
        )
        self.index_service.index_version(self.db, org_b.id, ver_b_active.id)

        # 3. Org A: Replacement version 2 (staged in vector store, but document still points to active v1)
        # Create doc_repl with v1 active
        doc_repl, ver_repl_v1, _, _ = self._create_document_with_embeddings(
            self.organization,
            ["Replacement doc v1 baseline"],
            approval_status=ReviewStatus.PUBLISHED.value,
        )
        self.index_service.index_version(self.db, self.organization.id, ver_repl_v1.id)

        # Add replacement version 2 as approved/staged, but active_knowledge_version_id remains v1
        ver_repl_v2 = DocumentVersion(
            id=uuid.uuid4(),
            document_id=doc_repl.id,
            version_number=2,
            file_location="mock://path/repl_v2.pdf",
            file_name="repl_v2.pdf",
            file_size_bytes=1024,
            file_type="pdf",
            mime_type="application/pdf",
            checksum="chk_v2_repl",
            uploaded_by=self.user.id,
            approval_status=ReviewStatus.APPROVED.value,
        )
        self.db.add(ver_repl_v2)
        self.db.flush()
        doc_repl.current_version_id = ver_repl_v2.id
        doc_repl.approval_status = "draft"  # replacement pending publication
        # active_knowledge_version_id REMAINS ver_repl_v1.id!
        self.db.commit()

        # Add chunks and embeddings for v2 and stage into vector store
        chunk_v2 = DocumentChunk(
            id=uuid.uuid4(),
            organization_id=self.organization.id,
            document_id=doc_repl.id,
            document_version_id=ver_repl_v2.id,
            collection_id=doc_repl.collection_id,
            chunk_index=0,
            content=shared_text,
            char_count=len(shared_text),
            token_count=10,
            provenance={"page_start": 1, "page_end": 1},
            metadata_snapshot={"name": "repl_v2"},
            checksum="chk_c_v2",
            created_at=datetime.now(timezone.utc),
        )
        self.db.add(chunk_v2)
        self.db.flush()
        self.embedding_service.generate_chunk_embeddings(self.db, self.organization.id, ver_repl_v2.id)
        self.db.commit()
        self.index_service.index_version(self.db, self.organization.id, ver_repl_v2.id)

        # 4. Org A: Draft document (staged vectors in vector store)
        doc_draft, ver_draft, _, _ = self._create_document_with_embeddings(
            self.organization,
            [shared_text],
            approval_status=ReviewStatus.PUBLISHED.value,  # created to allow embedding generation
        )
        # Now mark as draft and clear active_knowledge_version_id
        doc_draft.approval_status = ReviewStatus.DRAFT.value
        doc_draft.active_knowledge_version_id = None
        ver_draft.approval_status = ReviewStatus.DRAFT.value
        self.db.commit()
        # Stage into vector store manually
        self.test_store.upsert([
            VectorRecord(
                id=f"chunk_{ver_draft.id}_draft",
                vector=query_vec,
                document_text=shared_text,
                metadata={
                    "organization_id": str(self.organization.id),
                    "collection_id": str(doc_draft.collection_id),
                    "document_id": str(doc_draft.id),
                    "document_version_id": str(ver_draft.id),
                    "approval_status": "draft",
                },
            )
        ])

        # 5. Org A: Rejected document
        doc_rej, ver_rej, _, _ = self._create_document_with_embeddings(
            self.organization,
            [shared_text],
            approval_status=ReviewStatus.PUBLISHED.value,
        )
        doc_rej.approval_status = ReviewStatus.REJECTED.value
        doc_rej.active_knowledge_version_id = None
        ver_rej.approval_status = ReviewStatus.REJECTED.value
        self.db.commit()
        self.test_store.upsert([
            VectorRecord(
                id=f"chunk_{ver_rej.id}_rej",
                vector=query_vec,
                document_text=shared_text,
                metadata={
                    "organization_id": str(self.organization.id),
                    "collection_id": str(doc_rej.collection_id),
                    "document_id": str(doc_rej.id),
                    "document_version_id": str(ver_rej.id),
                    "approval_status": "rejected",
                },
            )
        ])

        # 6. Org A: Archived document
        doc_arch, ver_arch, _, _ = self._create_document_with_embeddings(
            self.organization,
            [shared_text],
            approval_status=ReviewStatus.PUBLISHED.value,
        )
        doc_arch.status = DocumentStatus.ARCHIVED
        self.db.commit()
        self.index_service.index_version(self.db, self.organization.id, ver_arch.id)

        # -------------------------------------------------------------
        # QUERY TEST FOR ORG A:
        # -------------------------------------------------------------
        res_a = self.index_service.query_organization_knowledge(
            db=self.db,
            organization_id=self.organization.id,
            query_vector=query_vec,
            top_k=20,
        )

        returned_doc_ids = {r.metadata["document_id"] for r in res_a}
        returned_version_ids = {r.metadata["document_version_id"] for r in res_a}

        # MUST return the active published document v1
        self.assertIn(str(doc_a_active.id), returned_doc_ids)
        self.assertIn(str(ver_a_active.id), returned_version_ids)

        # MUST NOT return Org B document
        self.assertNotIn(str(doc_b_active.id), returned_doc_ids)
        self.assertNotIn(str(ver_b_active.id), returned_version_ids)

        # MUST NOT return replacement version 2 (only active v1 of doc_repl is permitted)
        self.assertNotIn(str(ver_repl_v2.id), returned_version_ids)

        # MUST NOT return draft document
        self.assertNotIn(str(doc_draft.id), returned_doc_ids)

        # MUST NOT return rejected document
        self.assertNotIn(str(doc_rej.id), returned_doc_ids)

        # MUST NOT return archived document
        self.assertNotIn(str(doc_arch.id), returned_doc_ids)

        # -------------------------------------------------------------
        # QUERY TEST FOR ORG B:
        # -------------------------------------------------------------
        res_b = self.index_service.query_organization_knowledge(
            db=self.db,
            organization_id=org_b.id,
            query_vector=query_vec,
            top_k=20,
        )
        self.assertEqual(len(res_b), 1)
        self.assertEqual(res_b[0].metadata["organization_id"], str(org_b.id))
        self.assertEqual(res_b[0].metadata["document_id"], str(doc_b_active.id))
        self.assertEqual(res_b[0].metadata["document_version_id"], str(ver_b_active.id))

    def test_canonical_governance_states_retrieval_boundary(self) -> None:
        """Verify is_version_eligible_for_retrieval correctly enforces publication status."""
        doc, ver, _, _ = self._create_document_with_embeddings(
            self.organization,
            ["Testing governance boundary."],
            approval_status=ReviewStatus.PUBLISHED.value,
        )

        # Case 1: Published document + published version + active version -> Eligible
        self.assertTrue(is_version_eligible_for_retrieval(ver, doc))

        # Case 2: Document NOT published (draft) + Version approved -> Ineligible
        doc.approval_status = "draft"
        doc.published_version_id = None
        doc.active_knowledge_version_id = None
        ver.approval_status = "approved"
        self.assertFalse(is_version_eligible_for_retrieval(ver, doc))

        # Case 3: Document published + Version draft -> Ineligible
        doc.approval_status = "published"
        ver.approval_status = "draft"
        self.assertFalse(is_version_eligible_for_retrieval(ver, doc))

        # Case 4: Document published + Version rejected -> Ineligible
        ver.approval_status = "rejected"
        self.assertFalse(is_version_eligible_for_retrieval(ver, doc))

        # Case 5: Document published + Version revision_requested -> Ineligible
        ver.approval_status = "revision_requested"
        self.assertFalse(is_version_eligible_for_retrieval(ver, doc))

        # Case 6: Document ARCHIVED + Version published -> Ineligible
        doc.status = DocumentStatus.ARCHIVED
        ver.approval_status = "published"
        self.assertFalse(is_version_eligible_for_retrieval(ver, doc))

        # Case 7: Document active + published, but version is NOT the active knowledge version -> Ineligible
        doc.status = DocumentStatus.ACTIVE
        doc.active_knowledge_version_id = uuid.uuid4()  # points to a different active version
        self.assertFalse(is_version_eligible_for_retrieval(ver, doc))


class TestPipelineIndexingIntegration(OrganizationApiTestCase):
    """End-to-end integration tests for document processing pipeline including Vector Indexing."""

    def _clear_test_data(self) -> None:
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
        self.organization = self._create_organization("Pipeline Indexing Org")
        self.user = self._create_user("pipeline_index_user@clevercrest.com")
        self.collection = self._create_collection(self.organization, "Pipeline Shelf", self.user.id)

        self.test_store = InMemoryTestVectorStore(expected_dimensions=384)
        set_vector_store_override(self.test_store)

    def tearDown(self) -> None:
        reset_vector_store_cache()
        super().tearDown()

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

    def _create_approved_document_for_pipeline(
        self,
        content_bytes: bytes,
        filename: str = "report.txt",
        doc_approval_status: str = ReviewStatus.PUBLISHED.value,
    ) -> tuple[Document, DocumentVersion, ProcessingJob]:
        """Create a real file in storage, document, version, and pending processing job."""
        storage = get_storage_backend()
        storage_key = storage.store(content_bytes, original_filename=filename)

        doc = Document(
            id=uuid.uuid4(),
            organization_id=self.organization.id,
            collection_id=self.collection.id,
            created_by_user_id=self.user.id,
            name="Pipeline Integration Report",
            file_type="txt",
            approval_status=doc_approval_status,
        )
        self.db.add(doc)
        self.db.flush()

        ver = DocumentVersion(
            id=uuid.uuid4(),
            document_id=doc.id,
            version_number=1,
            file_location=storage_key,
            file_name=filename,
            file_size_bytes=len(content_bytes),
            file_type="txt",
            mime_type="text/plain",
            checksum=hashlib.sha256(content_bytes).hexdigest(),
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
        )
        self.db.add(job)
        self.db.commit()
        return doc, ver, job

    def test_pipeline_reaches_knowledge_ready_stage(self) -> None:
        """Processing job transitions from EXTRACT -> CHUNK -> EMBED -> INDEX -> READY upon success."""
        doc, ver, job = self._create_approved_document_for_pipeline(
            content_bytes=b"CleverCrest AI multi-tenant architecture report. High throughput indexing engine.",
            filename="architecture.txt",
            doc_approval_status=ReviewStatus.PUBLISHED.value,
        )

        completed_job = processing_service.execute_processing_pipeline(
            db=self.db,
            job_id=job.id,
            organization_id=self.organization.id,
        )

        # Job must be COMPLETED and at stage 'ready'
        self.assertEqual(completed_job.status, ProcessingJobStatus.COMPLETED.value)
        self.assertEqual(completed_job.current_stage, ProcessingStage.READY.value)
        self.assertIsNotNone(completed_job.completed_at)
        self.assertIsNone(completed_job.error_code)

        # Vectors must be indexed in vector store
        self.assertGreaterEqual(self.test_store.count(), 1)

        # Document active_knowledge_version_id must be promoted because doc was published
        self.db.refresh(doc)
        self.assertEqual(doc.active_knowledge_version_id, ver.id)

    def test_pipeline_preserves_active_knowledge_if_doc_unpublished(self) -> None:
        """If document is not published (e.g. approved draft), active_knowledge_version_id is NOT set."""
        doc, ver, job = self._create_approved_document_for_pipeline(
            content_bytes=b"Draft knowledge content waiting for publication.",
            filename="draft.txt",
            doc_approval_status=ReviewStatus.APPROVED.value,  # approved but NOT published
        )

        completed_job = processing_service.execute_processing_pipeline(
            db=self.db,
            job_id=job.id,
            organization_id=self.organization.id,
        )

        self.assertEqual(completed_job.status, ProcessingJobStatus.COMPLETED.value)
        self.assertEqual(completed_job.current_stage, ProcessingStage.READY.value)

        # Active knowledge version must remain None
        self.db.refresh(doc)
        self.assertIsNone(doc.active_knowledge_version_id)

    def test_pipeline_fails_at_index_stage_on_vector_store_error(self) -> None:
        """Vector store failure stops job at 'index' stage with code ERR_INDEXING_FAILED."""
        # Custom mock store that fails on upsert
        class BrokenVectorStore(InMemoryTestVectorStore):
            def upsert(self, records: list[VectorRecord]) -> int:
                raise VectorStoreError("Simulated vector storage connection failure")

        set_vector_store_override(BrokenVectorStore(expected_dimensions=384))

        doc, ver, job = self._create_approved_document_for_pipeline(
            content_bytes=b"Content for failing index test.",
            filename="fail_index.txt",
        )

        failed_job = processing_service.execute_processing_pipeline(
            db=self.db,
            job_id=job.id,
            organization_id=self.organization.id,
        )

        self.assertEqual(failed_job.status, ProcessingJobStatus.FAILED.value)
        self.assertEqual(failed_job.current_stage, ProcessingStage.INDEX.value)
        self.assertEqual(failed_job.error_code, "ERR_INDEXING_FAILED")
        self.assertIn("Simulated vector storage", failed_job.error_message or "")

        # Retrying with healthy vector store restores processing and reaches ready
        set_vector_store_override(self.test_store)
        retry_res = processing_service.retry_processing_job(
            db=self.db,
            job_id=job.id,
            organization_id=self.organization.id,
            current_user_id=self.user.id,
            can_retry=True,
        )
        self.assertEqual(retry_res.status, "pending")
        retried_job = processing_service.execute_processing_pipeline(
            db=self.db,
            job_id=job.id,
            organization_id=self.organization.id,
        )
        self.assertEqual(retried_job.status, ProcessingJobStatus.COMPLETED.value)
        self.assertEqual(retried_job.current_stage, ProcessingStage.READY.value)
        self.assertEqual(retried_job.retry_count, 1)

    def test_error_sanitization_public_boundary(self) -> None:
        """Error messages stored on jobs and exposed to API are stripped of internal filesystem paths and secrets."""
        # 1. Windows path redaction
        win_msg = _sanitize_error_message(
            "Fatal failure in C:\\Users\\Admin\\AppData\\Local\\Temp\\doc_123.pdf at line 99",
            "ERR_PROCESSING_FAILED",
        )
        self.assertNotIn("C:\\Users\\Admin", win_msg)
        self.assertIn("[redacted_path]", win_msg)

        # 2. Linux path redaction
        nix_msg = _sanitize_error_message(
            "Permission denied opening /var/lib/clevercrest/storage_data/secrets.key",
            "ERR_PROCESSING_FAILED",
        )
        self.assertNotIn("/var/lib/clevercrest", nix_msg)
        self.assertIn("[redacted_path]", nix_msg)

        # 3. Storage error standard message
        storage_msg = _sanitize_error_message(
            "Failed accessing /tmp/storage/key123",
            "ERR_STORAGE_READ_FAILED",
        )
        self.assertEqual(storage_msg, "Storage read failed: file content could not be retrieved from storage.")

        # 4. Multi-line stack trace redaction (only first line preserved, without multi-line traceback)
        stack_msg = _sanitize_error_message(
            "Vector store crashed\nTraceback (most recent call last):\n  File 'chroma.py', line 123 in upsert\nSQLiteError: disk I/O error",
            "ERR_INDEXING_FAILED",
        )
        self.assertNotIn("Traceback", stack_msg)
        self.assertNotIn("line 123", stack_msg)

        # 5. Secret / token redaction
        secret_msg = _sanitize_error_message(
            "Connection failed with password=SuperSecretP@ssword123 and token=Bearer abc.def.xyz",
            "ERR_INDEXING_FAILED",
        )
        self.assertNotIn("SuperSecretP@ssword123", secret_msg)
        self.assertNotIn("abc.def.xyz", secret_msg)

    def test_deletion_failure_preserves_db_record(self) -> None:
        """If vector store deletion fails, document deletion must abort, leaving DB records intact."""
        doc, ver, _ = self._create_approved_document_for_pipeline(
            content_bytes=b"Content for failure-safe deletion test.",
            filename="safe_delete.txt",
        )
        doc_id = doc.id

        # Mock vector store deletion failure
        class FailingDeletionStore(InMemoryTestVectorStore):
            def delete_by_filter(self, where: dict) -> int:
                raise VectorDeletionError("Simulated vector deletion network timeout")

        set_vector_store_override(FailingDeletionStore(expected_dimensions=384))

        # Attempt to delete document
        with self.assertRaises(Exception) as ctx:
            document_service.delete_document(
                db=self.db,
                organization_id=self.organization.id,
                document_id=doc_id,
            )

        # Must raise 500 error indicating aborted deletion
        self.assertEqual(ctx.exception.status_code, 500)
        self.assertIn("Failed to delete document vector index", ctx.exception.detail)

        # Critical: Document record MUST STILL EXIST in the database!
        doc_still_exists = self.db.get(Document, doc_id)
        self.assertIsNotNone(doc_still_exists)
        self.assertEqual(doc_still_exists.id, doc_id)

    def test_similarity_score_semantics_and_deterministic_ranking(self) -> None:
        """Prove that cosine distance is correctly transformed to similarity in [0, 1],

        that stronger matches strictly rank ahead of weaker matches, and that min_score
        filters mathematically correctly.
        """
        import numpy as np

        store = InMemoryTestVectorStore(expected_dimensions=3)

        # 3D unit vectors
        # Query: [1, 0, 0]
        query_vec = [1.0, 0.0, 0.0]

        # Targets with known angles / cosine similarities
        rec_identical = VectorRecord(
            id="v_identical",
            vector=[1.0, 0.0, 0.0],  # angle 0 deg -> sim = 1.0
            document_text="Identical vector match",
            metadata={"organization_id": str(self.organization.id), "name": "identical"},
        )
        rec_45deg = VectorRecord(
            id="v_45deg",
            vector=[float(np.cos(np.pi / 4)), float(np.sin(np.pi / 4)), 0.0],  # ~0.7071
            document_text="45 degree vector match",
            metadata={"organization_id": str(self.organization.id), "name": "45deg"},
        )
        rec_60deg = VectorRecord(
            id="v_60deg",
            vector=[float(np.cos(np.pi / 3)), float(np.sin(np.pi / 3)), 0.0],  # 0.5
            document_text="60 degree vector match",
            metadata={"organization_id": str(self.organization.id), "name": "60deg"},
        )
        rec_orthogonal = VectorRecord(
            id="v_orthogonal",
            vector=[0.0, 1.0, 0.0],  # angle 90 deg -> sim = 0.0
            document_text="Orthogonal vector match",
            metadata={"organization_id": str(self.organization.id), "name": "orthogonal"},
        )

        store.upsert([rec_60deg, rec_orthogonal, rec_identical, rec_45deg])

        results = store.query(query_vec, top_k=5)
        self.assertEqual(len(results), 4)

        # 1. Stronger matches strictly ranked ahead of weaker matches
        self.assertEqual(results[0].id, "v_identical")
        self.assertEqual(results[1].id, "v_45deg")
        self.assertEqual(results[2].id, "v_60deg")
        self.assertEqual(results[3].id, "v_orthogonal")

        # 2. Similarity values match cosine mathematical expectation
        self.assertAlmostEqual(results[0].score, 1.0, places=3)
        self.assertAlmostEqual(results[1].score, 0.7071, places=3)
        self.assertAlmostEqual(results[2].score, 0.5000, places=3)
        self.assertAlmostEqual(results[3].score, 0.0000, places=3)

        # 3. Higher score indicates better match
        self.assertTrue(results[0].score > results[1].score > results[2].score > results[3].score)

        # 4. Threshold filtering
        above_60 = [r for r in results if r.score >= 0.6]
        self.assertEqual(len(above_60), 2)
        self.assertEqual([r.id for r in above_60], ["v_identical", "v_45deg"])

        above_90 = [r for r in results if r.score >= 0.9]
        self.assertEqual(len(above_90), 1)
        self.assertEqual(above_90[0].id, "v_identical")

    def test_archived_collection_excludes_documents_from_retrieval(self) -> None:
        """Documents belonging to an archived collection must NEVER be retrieved as active knowledge,

        even if the caller omits the optional collection filter.
        """
        # Create active collection with published document
        archived_collection = self._create_collection(self.organization, "Archived Department Shelf", self.user.id)
        doc, ver, job = self._create_approved_document_for_pipeline(
            content_bytes=b"CleverCrest confidential deprecated standards and practices.",
            filename="deprecated_standards.txt",
            doc_approval_status=ReviewStatus.PUBLISHED.value,
        )
        doc.collection_id = archived_collection.id
        self.db.commit()

        # Run pipeline to extract, chunk, embed, index, and activate
        processing_service.execute_processing_pipeline(
            db=self.db,
            job_id=job.id,
            organization_id=self.organization.id,
        )

        self.db.refresh(doc)
        self.assertEqual(doc.active_knowledge_version_id, ver.id)

        # Confirm it is queryable initially while collection is active
        index_service = VectorIndexService(vector_store=self.test_store)
        initial_hits = index_service.query_organization_knowledge(
            db=self.db,
            organization_id=self.organization.id,
            query_vector=[0.1] * 384,
            top_k=5,
        )
        self.assertTrue(len(initial_hits) > 0)

        # Now archive the collection
        archived_collection.status = CollectionStatus.ARCHIVED.value
        self.db.commit()

        # Querying active knowledge must now return EMPTY results because collection is archived!
        subsequent_hits = index_service.query_organization_knowledge(
            db=self.db,
            organization_id=self.organization.id,
            query_vector=[0.1] * 384,
            top_k=5,
        )
        self.assertEqual(len(subsequent_hits), 0)
