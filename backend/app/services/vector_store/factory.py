"""Vector Store Factory and Registry for CleverCrest AI (Module 13).

Provides singleton management, configuration-driven instantiation, and clean test overrides
for vector store implementations.
"""

import logging
import threading
from typing import Any

from app.core.config import settings
from app.services.vector_store.base import BaseVectorStore
from app.services.vector_store.chroma_store import ChromaVectorStore
from app.services.vector_store.test_store import InMemoryTestVectorStore

logger = logging.getLogger(__name__)

_vector_store_lock = threading.Lock()
_cached_vector_store: BaseVectorStore | None = None
_vector_store_override: BaseVectorStore | None = None


def get_vector_store() -> BaseVectorStore:
    """Retrieve or instantiate the configured vector store singleton."""
    global _cached_vector_store, _vector_store_override

    if _vector_store_override is not None:
        return _vector_store_override

    if _cached_vector_store is not None:
        return _cached_vector_store

    with _vector_store_lock:
        if _cached_vector_store is not None:
            return _cached_vector_store

        store_type = settings.vector_store_type.lower()
        if store_type in ("test", "in_memory", "memory"):
            logger.info("Initializing InMemoryTestVectorStore for vector storage.")
            _cached_vector_store = InMemoryTestVectorStore(
                expected_dimensions=settings.embedding_dimensions,
            )
        elif store_type == "chroma":
            logger.info("Initializing ChromaVectorStore for vector storage.")
            _cached_vector_store = ChromaVectorStore(
                persist_directory=settings.vector_store_path,
                collection_name=settings.vector_collection_name,
                expected_dimensions=settings.embedding_dimensions,
            )
        else:
            logger.warning(
                "Unknown vector_store_type '%s', falling back to ChromaVectorStore",
                store_type,
            )
            _cached_vector_store = ChromaVectorStore(
                persist_directory=settings.vector_store_path,
                collection_name=settings.vector_collection_name,
                expected_dimensions=settings.embedding_dimensions,
            )

        return _cached_vector_store


def set_vector_store_override(store: BaseVectorStore | None) -> None:
    """Set or clear a vector store instance override (typically for tests)."""
    global _vector_store_override
    _vector_store_override = store


def reset_vector_store_cache() -> None:
    """Reset the cached vector store singleton instance."""
    global _cached_vector_store, _vector_store_override
    with _vector_store_lock:
        _cached_vector_store = None
        _vector_store_override = None
