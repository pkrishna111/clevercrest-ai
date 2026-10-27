"""CleverCrest AI Embedding Layer (Module 12)."""

from app.services.embedding.base import (
    BaseEmbeddingProvider,
    EmbeddingBatchResult,
    EmbeddingResult,
)
from app.services.embedding.exceptions import (
    DimensionalityMismatchError,
    EmbeddingError,
    EmbeddingProviderError,
    InvalidInputError,
    ModelUnavailableError,
)
from app.services.embedding.factory import (
    get_embedding_provider,
    reset_embedding_provider_cache,
    set_embedding_provider_override,
)
from app.services.embedding.fastembed_provider import FastEmbedProvider
from app.services.embedding.service import EmbeddingService
from app.services.embedding.test_provider import DeterministicTestEmbeddingProvider

__all__ = [
    "BaseEmbeddingProvider",
    "DeterministicTestEmbeddingProvider",
    "DimensionalityMismatchError",
    "EmbeddingBatchResult",
    "EmbeddingError",
    "EmbeddingProviderError",
    "EmbeddingResult",
    "EmbeddingService",
    "FastEmbedProvider",
    "InvalidInputError",
    "ModelUnavailableError",
    "get_embedding_provider",
    "reset_embedding_provider_cache",
    "set_embedding_provider_override",
]
