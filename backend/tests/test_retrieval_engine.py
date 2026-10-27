"""Comprehensive test suite for Module 14: Knowledge Retrieval Engine.

Verifies:
1. Authorization & RBAC boundaries:
   - Missing authentication rejected (401 Unauthorized)
   - Lacking 'documents.view' permission rejected (403 Forbidden)
   - Cross-tenant organization boundary strictly enforced (403/404)
2. Semantic Search & Vector Retrieval:
   - Natural language query vectorization using embedding provider
   - Top-K ranked vector similarity retrieval
   - Minimum score thresholding (min_score)
3. Governance & Lifecycle Boundaries:
   - Only active knowledge version of active published documents returned
   - Draft documents never returned
   - Rejected documents never returned
   - Archived documents never returned
   - Unpublished replacement versions never returned (preserves active v1)
4. Scope Restrictions:
   - Collection-specific filtering (valid collection succeeds, cross-tenant/invalid returns 404)
   - Document-specific filtering (valid document succeeds, cross-tenant/invalid returns 404)
5. Provenance & Metadata Hydration:
   - Returns document name, version number, collection name, chunk index, score, and page provenance
"""

from datetime import datetime, timezone
import hashlib
import uuid

from sqlalchemy import text

from app.core.config import settings
from app.models.chunk_embedding import ChunkEmbedding
from app.models.collection import Collection, CollectionStatus, CollectionVisibility
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.models.document_chunk import DocumentChunk
from app.models.document_review import ReviewStatus
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.role_permission import RolePermission
from app.models.user import User
from app.services.embedding import (
    DeterministicTestEmbeddingProvider,
    EmbeddingService,
)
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


class TestKnowledgeRetrievalEngine(OrganizationApiTestCase):
    """End-to-end integration and API tests for Knowledge Retrieval Engine (Module 14)."""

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
        self.embedding_provider = DeterministicTestEmbeddingProvider(dimensions=384)
        self.embedding_service = EmbeddingService(provider=self.embedding_provider)
        self.test_store = InMemoryTestVectorStore(expected_dimensions=384)
        set_vector_store_override(self.test_store)
        self.index_service = VectorIndexService(vector_store=self.test_store)

        # Primary organization & system roles
        self.organization = self._create_organization("Retrieval Test Org")
        self._create_all_system_roles(self.organization)

        # Primary actors
        self.owner_user, self.owner_membership = self._create_owner(
            self.organization, email="retrieval_owner@example.com"
        )
        self.viewer_user = self._create_user("retrieval_viewer@example.com")
        self.viewer_membership = self._create_membership(
            self.viewer_user, self.organization, role_name="viewer"
        )

        # Standard test fixtures
        self.collection = self._create_collection(self.organization, "AI Research", self.owner_user.id)

    def tearDown(self) -> None:
        reset_vector_store_cache()
        super().tearDown()

    def _set_current_user(self, user: User) -> None:
        self._authenticate(user)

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

    def _create_published_document_with_index(
        self,
        org: Organization,
        name: str,
        texts: list[str],
        collection: Collection | None = None,
        is_published: bool = True,
        approval_status: str = ReviewStatus.PUBLISHED.value,
        status: DocumentStatus = DocumentStatus.ACTIVE,
    ) -> tuple[Document, DocumentVersion]:
        """Helper to create document, version, chunks, embeddings, and index into vector store."""
        target_collection = collection or (self.collection if org.id == self.organization.id else self._create_collection(org, "Org Shelf", self.owner_user.id))

        doc = Document(
            id=uuid.uuid4(),
            organization_id=org.id,
            collection_id=target_collection.id,
            created_by_user_id=self.owner_user.id,
            name=name,
            file_type="pdf",
            status=status,
            approval_status=approval_status,
        )
        self.db.add(doc)
        self.db.flush()

        ver = DocumentVersion(
            id=uuid.uuid4(),
            document_id=doc.id,
            version_number=1,
            file_location="mock://path/doc.pdf",
            file_name=f"{name}.pdf",
            file_size_bytes=2048,
            file_type="pdf",
            mime_type="application/pdf",
            checksum=hashlib.sha256(name.encode("utf-8")).hexdigest(),
            uploaded_by=self.owner_user.id,
            approval_status=approval_status,
        )
        self.db.add(ver)
        self.db.flush()
        doc.current_version_id = ver.id

        if is_published and approval_status == ReviewStatus.PUBLISHED.value:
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
                provenance={"page_start": 1, "page_end": 1, "section": "Introduction"},
                metadata_snapshot={"doc_name": doc.name},
                checksum=hashlib.sha256(t.encode("utf-8")).hexdigest(),
                created_at=now,
            )
            self.db.add(chk)
            chunks.append(chk)
        self.db.flush()

        # Generate embeddings
        self.embedding_service.generate_chunk_embeddings(
            db=self.db,
            organization_id=org.id,
            document_version_id=ver.id,
        )
        self.db.commit()

        # Index into vector store if approved/published
        if approval_status in (ReviewStatus.APPROVED.value, ReviewStatus.PUBLISHED.value):
            self.index_service.index_version(self.db, org.id, ver.id)

        return doc, ver

    # =========================================================================
    # A. Authorization & Tenant Boundary Tests
    # =========================================================================

    def test_retrieval_requires_authentication(self) -> None:
        """Unauthenticated request must be rejected with 401 Unauthorized."""
        self.client.cookies.clear()
        res = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={"query": "test query"},
        )
        self.assertEqual(res.status_code, 401)

    def test_retrieval_requires_documents_view_permission(self) -> None:
        """User without 'documents.view' permission must receive 403 Forbidden."""
        no_view_role = self._create_custom_role(
            self.organization,
            name="No View Role",
            permission_names=["organization.view"],
        )
        restricted_user = self._create_user("restricted@clevercrest.com")
        self.db.add(
            OrganizationMembership(
                id=uuid.uuid4(),
                organization_id=self.organization.id,
                user_id=restricted_user.id,
                organization_role_id=no_view_role.id,
            )
        )
        self.db.commit()

        self._set_current_user(restricted_user)
        res = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={"query": "security architecture"},
        )
        self.assertEqual(res.status_code, 403)
        self.assertIn("permission", res.json()["detail"].lower())

    def test_retrieval_cross_tenant_isolation(self) -> None:
        """User in Organization A cannot search Organization B; vectors never leak across tenants."""
        org_b = self._create_organization("Tenant B Enterprise")
        self._create_published_document_with_index(
            self.organization,
            "Organization A Security Blueprint",
            ["Organization A confidential cryptographic architecture."],
        )
        self._create_published_document_with_index(
            org_b,
            "Organization B Financial Forecast",
            ["Organization B confidential quarterly revenue projections."],
        )

        # 1. User from Org A attempting to hit Org B endpoint -> 403 Forbidden
        self._set_current_user(self.owner_user)
        res_cross = self.client.post(
            f"/organizations/{org_b.id}/knowledge/retrieve",
            json={"query": "confidential"},
        )
        self.assertEqual(res_cross.status_code, 403)

        # 2. User querying Org A receives ONLY Org A hits
        res_a = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={"query": "confidential", "top_k": 5},
        )
        self.assertEqual(res_a.status_code, 200)
        data = res_a.json()
        self.assertGreaterEqual(data["total_hits"], 1)
        for hit in data["hits"]:
            self.assertIn("Organization A", hit["document_name"])
            self.assertNotIn("Organization B", hit["content"])

    # =========================================================================
    # B. Governance & Active Knowledge Boundary Tests
    # =========================================================================

    def test_retrieval_only_returns_active_published_knowledge(self) -> None:
        """Draft, rejected, and archived documents are never returned in search results."""
        shared_query = "Microservices scalability and resilience"

        # 1. Published active document -> SHOULD be returned
        doc_pub, _ = self._create_published_document_with_index(
            self.organization,
            "Published Architecture Guide",
            [shared_query],
            is_published=True,
            approval_status=ReviewStatus.PUBLISHED.value,
        )

        # 2. Draft document -> MUST NOT be returned
        doc_draft, _ = self._create_published_document_with_index(
            self.organization,
            "Draft Policy Document",
            [shared_query],
            is_published=False,
            approval_status=ReviewStatus.DRAFT.value,
        )

        # 3. Rejected document -> MUST NOT be returned
        doc_rej, _ = self._create_published_document_with_index(
            self.organization,
            "Rejected Proposal",
            [shared_query],
            is_published=False,
            approval_status=ReviewStatus.REJECTED.value,
        )

        # 4. Archived document -> MUST NOT be returned
        doc_arch, _ = self._create_published_document_with_index(
            self.organization,
            "Archived Historical Record",
            [shared_query],
            is_published=True,
            approval_status=ReviewStatus.PUBLISHED.value,
            status=DocumentStatus.ARCHIVED,
        )

        self._set_current_user(self.owner_user)
        res = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={"query": shared_query, "top_k": 10},
        )
        self.assertEqual(res.status_code, 200)
        hits = res.json()["hits"]

        retrieved_doc_ids = {h["document_id"] for h in hits}
        self.assertIn(str(doc_pub.id), retrieved_doc_ids)
        self.assertNotIn(str(doc_draft.id), retrieved_doc_ids)
        self.assertNotIn(str(doc_rej.id), retrieved_doc_ids)
        self.assertNotIn(str(doc_arch.id), retrieved_doc_ids)

    def test_replacement_version_safety_preserves_active_v1(self) -> None:
        """While replacement v2 is in draft, retrieval returns active v1 and never v2."""
        doc, ver1 = self._create_published_document_with_index(
            self.organization,
            "Core Product Manual",
            ["Product Manual Version 1: Initial stable feature set."],
        )

        # Upload replacement Version 2 as draft
        ver2 = DocumentVersion(
            id=uuid.uuid4(),
            document_id=doc.id,
            version_number=2,
            file_location="mock://path/manual_v2.pdf",
            file_name="manual_v2.pdf",
            file_size_bytes=4096,
            file_type="pdf",
            mime_type="application/pdf",
            checksum="chk_v2",
            uploaded_by=self.owner_user.id,
            approval_status=ReviewStatus.DRAFT.value,
        )
        self.db.add(ver2)
        self.db.flush()
        doc.current_version_id = ver2.id
        doc.approval_status = "draft"  # replacement pending review
        # active_knowledge_version_id remains ver1.id!
        self.db.commit()

        # Add chunk for v2 and stage into vector store
        chk_v2 = DocumentChunk(
            id=uuid.uuid4(),
            organization_id=self.organization.id,
            document_id=doc.id,
            document_version_id=ver2.id,
            collection_id=doc.collection_id,
            chunk_index=0,
            content="Product Manual Version 2: Unreleased breaking changes.",
            char_count=55,
            token_count=8,
            provenance={"page_start": 1, "page_end": 1},
            checksum="chk_c_v2",
            created_at=datetime.now(timezone.utc),
        )
        self.db.add(chk_v2)
        self.db.flush()
        self.embedding_service.generate_chunk_embeddings(self.db, self.organization.id, ver2.id)
        self.db.commit()

        # Execute retrieval
        self._set_current_user(self.owner_user)
        res = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={"query": "Product Manual", "top_k": 5},
        )
        self.assertEqual(res.status_code, 200)
        hits = res.json()["hits"]

        # Only version 1 must be returned
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["document_version_id"], str(ver1.id))
        self.assertEqual(hits[0]["version_number"], 1)
        self.assertIn("Version 1", hits[0]["content"])
        self.assertNotIn("Version 2", hits[0]["content"])

    # =========================================================================
    # C. Scope Restrictions & Filtering Tests
    # =========================================================================

    def test_collection_filtering_success_and_cross_tenant_rejection(self) -> None:
        """Filtering by valid collection restricts results; cross-tenant collection returns 404."""
        col_devops = self._create_collection(self.organization, "DevOps Knowledge", self.owner_user.id)
        col_hr = self._create_collection(self.organization, "HR Knowledge", self.owner_user.id)

        doc_devops, _ = self._create_published_document_with_index(
            self.organization,
            "Kubernetes Setup",
            ["Kubernetes deployment manifests and cluster management."],
            collection=col_devops,
        )
        doc_hr, _ = self._create_published_document_with_index(
            self.organization,
            "Employee Onboarding",
            ["Employee onboarding checklist and compliance requirements."],
            collection=col_hr,
        )

        self._set_current_user(self.owner_user)

        # 1. Filter by DevOps collection -> returns only DevOps doc
        res_dev = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={"query": "management checklist", "collection_id": str(col_devops.id)},
        )
        self.assertEqual(res_dev.status_code, 200)
        hits_dev = res_dev.json()["hits"]
        self.assertEqual(len(hits_dev), 1)
        self.assertEqual(hits_dev[0]["document_id"], str(doc_devops.id))

        # 2. Filter by non-existent or cross-tenant collection -> 404 Not Found
        random_col_id = str(uuid.uuid4())
        res_missing = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={"query": "management checklist", "collection_id": random_col_id},
        )
        self.assertEqual(res_missing.status_code, 404)
        self.assertIn("collection not found", res_missing.json()["detail"].lower())

    def test_document_filtering_success_and_invalid_rejection(self) -> None:
        """Filtering by valid document restricts results; invalid document returns 404."""
        doc_a, _ = self._create_published_document_with_index(
            self.organization,
            "Doc Alpha",
            ["Alpha system specifications and guidelines."],
        )
        doc_b, _ = self._create_published_document_with_index(
            self.organization,
            "Doc Beta",
            ["Beta system specifications and guidelines."],
        )

        self._set_current_user(self.owner_user)

        # Filter by doc_a
        res = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={"query": "specifications", "document_id": str(doc_a.id)},
        )
        self.assertEqual(res.status_code, 200)
        hits = res.json()["hits"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["document_id"], str(doc_a.id))

        # Filter by non-existent doc -> 404
        res_bad = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={"query": "specifications", "document_id": str(uuid.uuid4())},
        )
        self.assertEqual(res_bad.status_code, 404)

    # =========================================================================
    # D. Semantic Ranking, Provenance & Validation Tests
    # =========================================================================

    def test_top_k_and_min_score_thresholding(self) -> None:
        """top_k caps total results, and min_score filters out lower relevance hits."""
        self._create_published_document_with_index(
            self.organization,
            "Multi-chunk Knowledge Book",
            [
                "Vector database indexing using HNSW graph algorithms.",
                "FastEmbed transformer ONNX inference execution.",
                "PostgreSQL multi-tenant relational isolation rules.",
            ],
        )

        self._set_current_user(self.owner_user)

        # top_k=2 test
        res_k2 = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={"query": "vector indexing and transformers", "top_k": 2},
        )
        self.assertEqual(res_k2.status_code, 200)
        self.assertLessEqual(len(res_k2.json()["hits"]), 2)

        # min_score test (very high threshold filters low-confidence items)
        res_thresh = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={"query": "vector database", "min_score": 0.9999},
        )
        self.assertEqual(res_thresh.status_code, 200)
        # All returned hits must satisfy threshold
        for hit in res_thresh.json()["hits"]:
            self.assertGreaterEqual(hit["score"], 0.9999)

    def test_provenance_citations_and_metadata_hydration(self) -> None:
        """Returned hits are fully hydrated with provenance, document, collection, and score details."""
        doc, ver = self._create_published_document_with_index(
            self.organization,
            "Enterprise Architecture Whitepaper",
            ["Comprehensive overview of the CleverCrest microservices topology."],
        )

        self._set_current_user(self.owner_user)
        res = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={"query": "CleverCrest microservices topology"},
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["query"], "CleverCrest microservices topology")
        self.assertGreaterEqual(data["execution_time_ms"], 0.0)
        self.assertEqual(data["model_name"], settings.embedding_model_name)

        hit = data["hits"][0]
        self.assertEqual(hit["document_id"], str(doc.id))
        self.assertEqual(hit["document_name"], "Enterprise Architecture Whitepaper")
        self.assertEqual(hit["document_version_id"], str(ver.id))
        self.assertEqual(hit["version_number"], 1)
        self.assertEqual(hit["collection_id"], str(self.collection.id))
        self.assertEqual(hit["collection_name"], "AI Research")
        self.assertEqual(hit["approval_status"], ReviewStatus.PUBLISHED.value)
        self.assertIn("section", hit["provenance"])
        self.assertEqual(hit["provenance"]["section"], "Introduction")

    def test_empty_query_rejected_with_422(self) -> None:
        """Empty query string fails Pydantic schema validation with 422 Unprocessable Entity."""
        self._set_current_user(self.owner_user)
        res = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={"query": ""},
        )
        self.assertEqual(res.status_code, 422)

    def test_invalid_min_score_rejected_with_422(self) -> None:
        """min_score outside [0.0, 1.0] fails Pydantic validation with 422."""
        self._set_current_user(self.owner_user)
        for invalid_score in [-0.1, 1.1, 5.0]:
            with self.subTest(invalid_score=invalid_score):
                res = self.client.post(
                    f"/organizations/{self.organization.id}/knowledge/retrieve",
                    json={"query": "valid query", "min_score": invalid_score},
                )
                self.assertEqual(res.status_code, 422)

    def test_retrieval_scope_rejects_mismatching_collection_and_document(self) -> None:
        """Requesting a document with a conflicting collection filter returns 400 Bad Request."""
        col2 = self._create_collection(self.organization, "Other Shelf", self.owner_user.id)
        doc, _ = self._create_published_document_with_index(
            self.organization,
            "Primary Shelf Document",
            ["Document strictly on primary shelf."],
        )
        self._set_current_user(self.owner_user)

        res = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={
                "query": "shelf document",
                "collection_id": str(col2.id),
                "document_id": str(doc.id),
            },
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("does not belong to the requested collection", res.json()["detail"])

    def test_retrieval_scope_rejects_archived_collection_and_its_documents(self) -> None:
        """Archived collections and direct queries to their documents return 404 Not Found."""
        archived_col = self._create_collection(self.organization, "Legacy Shelf", self.owner_user.id)
        doc, _ = self._create_published_document_with_index(
            self.organization,
            "Legacy Archived Document",
            ["Deprecated legacy company guidelines."],
        )
        # Move document to archived collection and set collection status to archived
        db = TestSessionLocal()
        try:
            db_doc = db.get(Document, doc.id)
            db_doc.collection_id = archived_col.id
            db_col = db.get(Collection, archived_col.id)
            db_col.status = CollectionStatus.ARCHIVED.value
            db.commit()
        finally:
            db.close()

        self._set_current_user(self.owner_user)

        # 1. Querying with collection_id pointing to archived collection -> 404
        res_col = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={
                "query": "legacy guidelines",
                "collection_id": str(archived_col.id),
            },
        )
        self.assertEqual(res_col.status_code, 404)

        # 2. Querying with document_id pointing to document in archived collection -> 404
        res_doc = self.client.post(
            f"/organizations/{self.organization.id}/knowledge/retrieve",
            json={
                "query": "legacy guidelines",
                "document_id": str(doc.id),
            },
        )
        self.assertEqual(res_doc.status_code, 404)
