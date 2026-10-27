"""Exception hierarchy for CleverCrest AI Embedding Layer (Module 12)."""


class EmbeddingError(Exception):
    """Base exception for all embedding-related errors."""
    pass


class EmbeddingProviderError(EmbeddingError):
    """Raised when an embedding provider fails during initialization or inference."""
    pass


class ModelUnavailableError(EmbeddingProviderError):
    """Raised when the specified embedding model cannot be loaded or is unavailable."""
    pass


class InvalidInputError(EmbeddingError):
    """Raised when text provided for embedding is empty, whitespace-only, or invalid."""
    pass


class DimensionalityMismatchError(EmbeddingError):
    """Raised when generated embedding vector length does not match expected model dimensions."""
    pass
