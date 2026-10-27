"""Vector store module for CleverCrest AI (Module 13)."""

from app.services.vector_store.base import (
    BaseVectorStore,
    VectorRecord,
    VectorSearchResult,
)
from app.services.vector_store.chroma_store import ChromaVectorStore
from app.services.vector_store.exceptions import (
    TenantIsolationError,
    VectorDeletionError,
    VectorIndexingError,
    VectorSearchError,
    VectorStoreError,
    VectorValidationError,
)
from app.services.vector_store.factory import (
    get_vector_store,
    reset_vector_store_cache,
    set_vector_store_override,
)
from app.services.vector_store.service import VectorIndexService
from app.services.vector_store.test_store import InMemoryTestVectorStore

__all__ = [
    "BaseVectorStore",
    "VectorRecord",
    "VectorSearchResult",
    "ChromaVectorStore",
    "InMemoryTestVectorStore",
    "VectorIndexService",
    "get_vector_store",
    "reset_vector_store_cache",
    "set_vector_store_override",
    "VectorStoreError",
    "VectorIndexingError",
    "VectorSearchError",
    "VectorDeletionError",
    "VectorValidationError",
    "TenantIsolationError",
]
