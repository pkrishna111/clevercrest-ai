"""Abstract base class and contract definitions for CleverCrest AI Vector Store (Module 13)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import math
from typing import Any

from app.services.vector_store.exceptions import VectorValidationError


MANDATORY_PROVENANCE_KEYS: tuple[str, ...] = (
    "organization_id",
    "collection_id",
    "document_id",
    "document_version_id",
    "approval_status",
)


@dataclass(frozen=True)
class VectorRecord:
    """Represents a single vector record for persistence and indexing in a vector store."""

    id: str
    vector: list[float]
    document_text: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def validate(
        self,
        expected_dimensions: int | None = None,
        require_provenance: bool = False,
    ) -> None:
        """Validate ID, vector components, document text, and metadata values."""
        if not self.id or not isinstance(self.id, str) or not self.id.strip():
            raise VectorValidationError("Vector record ID must be a non-empty string.")

        if not isinstance(self.vector, (list, tuple)) or len(self.vector) == 0:
            raise VectorValidationError(f"Vector record '{self.id}' contains an empty or non-sequence vector.")

        if expected_dimensions is not None and len(self.vector) != expected_dimensions:
            raise VectorValidationError(
                f"Vector record '{self.id}' dimension mismatch: expected {expected_dimensions}, got {len(self.vector)}."
            )

        for idx, val in enumerate(self.vector):
            if not isinstance(val, (int, float)) or isinstance(val, bool):
                raise VectorValidationError(
                    f"Vector record '{self.id}' element at index {idx} is non-numeric: {type(val)}."
                )
            if math.isnan(val) or math.isinf(val):
                raise VectorValidationError(
                    f"Vector record '{self.id}' element at index {idx} is not finite ({val})."
                )

        if not isinstance(self.document_text, str):
            raise VectorValidationError(f"Vector record '{self.id}' document_text must be a string.")

        if not isinstance(self.metadata, dict):
            raise VectorValidationError(f"Vector record '{self.id}' metadata must be a dictionary.")

        # Validate mandatory provenance fields if required
        if require_provenance:
            for req_key in MANDATORY_PROVENANCE_KEYS:
                if req_key not in self.metadata:
                    raise VectorValidationError(
                        f"Vector record '{self.id}' missing required provenance metadata field '{req_key}'."
                    )
                val = self.metadata[req_key]
                if val is None or not str(val).strip():
                    raise VectorValidationError(
                        f"Vector record '{self.id}' contains empty required provenance field '{req_key}'."
                    )

        # ChromaDB requires metadata values to be str, int, float, or bool
        for key, value in self.metadata.items():
            if not isinstance(key, str) or not key.strip():
                raise VectorValidationError(f"Vector record '{self.id}' contains empty or non-string metadata key.")
            if value is not None and not isinstance(value, (str, int, float, bool)):
                raise VectorValidationError(
                    f"Vector record '{self.id}' metadata '{key}' has unsupported type {type(value)}. "
                    f"Supported types are str, int, float, bool."
                )


@dataclass(frozen=True)
class VectorSearchResult:
    """Represents a single matching item returned from a vector similarity search."""

    id: str
    score: float
    document_text: str
    metadata: dict[str, Any] = field(default_factory=dict)


class BaseVectorStore(ABC):
    """Abstract interface defining required capabilities for CleverCrest AI vector stores."""

    @abstractmethod
    def upsert(self, records: list[VectorRecord]) -> int:
        """Insert or replace vector records in the vector store.

        Args:
            records: List of VectorRecord instances to store.

        Returns:
            Number of successfully upserted records.
        """
        pass

    @abstractmethod
    def delete_by_filter(self, where: dict[str, Any]) -> int:
        """Delete all vectors matching the metadata filter criteria.

        Args:
            where: Metadata filter mapping (e.g. {'document_version_id': ...}).

        Returns:
            Number of removed records if supported, or 0 if bulk delete count is unmetered.
        """
        pass

    @abstractmethod
    def query(
        self,
        vector: list[float],
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[VectorSearchResult]:
        """Perform a similarity search with optional metadata filtering.

        Args:
            vector: Dense query vector.
            top_k: Maximum number of closest matches to return.
            where: Optional metadata filter dict.

        Returns:
            List of VectorSearchResult items ordered by similarity.
        """
        pass

    @abstractmethod
    def count(self, where: dict[str, Any] | None = None) -> int:
        """Return the count of items in the vector store matching optional filters."""
        pass

    @abstractmethod
    def reset(self) -> None:
        """Purge all stored vectors (primarily used for test cleanup)."""
        pass
