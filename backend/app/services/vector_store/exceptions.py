"""Exceptions for CleverCrest AI Vector Store (Module 13)."""


class VectorStoreError(Exception):
    """Base exception for all vector-store related errors."""
    pass


class VectorIndexingError(VectorStoreError):
    """Raised when indexing document chunks into the vector store fails."""
    pass


class VectorSearchError(VectorStoreError):
    """Raised when vector similarity search fails."""
    pass


class VectorDeletionError(VectorStoreError):
    """Raised when vector deletion fails."""
    pass


class VectorValidationError(VectorStoreError):
    """Raised when a vector or metadata record fails validation."""
    pass


class TenantIsolationError(VectorStoreError):
    """Raised when a cross-tenant vector operation boundary violation is detected."""
    pass
