"""In-memory test implementation of CleverCrest AI Vector Store (Module 13).

Provides zero-disk-dependency, perfectly isolated, deterministic vector indexing and search
for fast unit and integration tests.
"""

import math
from typing import Any

import numpy as np

from app.services.vector_store.base import (
    BaseVectorStore,
    VectorRecord,
    VectorSearchResult,
)
from app.services.vector_store.exceptions import (
    VectorDeletionError,
    VectorValidationError,
)


def _matches_filter(meta: dict[str, Any], where: dict[str, Any] | None) -> bool:
    """Evaluate whether a metadata dictionary satisfies filter criteria."""
    if not where:
        return True

    # Handle logical $and
    if "$and" in where:
        return all(_matches_filter(meta, cond) for cond in where["$and"])

    # Handle logical $or
    if "$or" in where:
        return any(_matches_filter(meta, cond) for cond in where["$or"])

    for field, rule in where.items():
        val = meta.get(field)
        if isinstance(rule, dict):
            if "$eq" in rule:
                if str(val) != str(rule["$eq"]):
                    return False
            elif "$ne" in rule:
                if str(val) == str(rule["$ne"]):
                    return False
            elif "$in" in rule:
                if str(val) not in [str(x) for x in rule["$in"]]:
                    return False
        elif isinstance(rule, (list, tuple)):
            if str(val) not in [str(x) for x in rule]:
                return False
        else:
            if str(val) != str(rule):
                return False
    return True


class InMemoryTestVectorStore(BaseVectorStore):
    """In-memory vector store for unit and integration testing."""

    def __init__(self, expected_dimensions: int = 384) -> None:
        self.expected_dimensions = expected_dimensions
        self._records: dict[str, VectorRecord] = {}

    def upsert(self, records: list[VectorRecord]) -> int:
        """Insert or update records in memory."""
        for rec in records:
            rec.validate(expected_dimensions=self.expected_dimensions)
            self._records[rec.id] = rec
        return len(records)

    def delete_by_filter(self, where: dict[str, Any]) -> int:
        """Delete records matching filter."""
        if not where:
            raise VectorValidationError("Cannot delete vectors without filter criteria.")

        to_delete = [
            rec_id for rec_id, rec in self._records.items()
            if _matches_filter(rec.metadata, where)
        ]
        for rec_id in to_delete:
            del self._records[rec_id]
        return len(to_delete)

    def query(
        self,
        vector: list[float],
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[VectorSearchResult]:
        """Compute cosine similarity and return top_k matches."""
        if not vector or not isinstance(vector, (list, tuple)):
            raise VectorValidationError("Query vector must be a non-empty sequence of floats.")
        if self.expected_dimensions and len(vector) != self.expected_dimensions:
            raise VectorValidationError(
                f"Query vector dimensions mismatch: expected {self.expected_dimensions}, got {len(vector)}."
            )

        # Filter candidates
        candidates = [
            rec for rec in self._records.values()
            if _matches_filter(rec.metadata, where)
        ]
        if not candidates:
            return []

        q_vec = np.array(vector, dtype=np.float32)
        q_norm = np.linalg.norm(q_vec)
        if q_norm == 0.0:
            q_norm = 1.0

        scored: list[tuple[float, VectorRecord]] = []
        for rec in candidates:
            r_vec = np.array(rec.vector, dtype=np.float32)
            r_norm = np.linalg.norm(r_vec)
            if r_norm == 0.0:
                r_norm = 1.0
            cos_sim = float(np.dot(q_vec, r_vec) / (q_norm * r_norm))
            # Clip between 0 and 1
            cos_sim = max(0.0, min(1.0, cos_sim))
            scored.append((cos_sim, rec))

        # Sort descending by similarity score
        scored.sort(key=lambda x: x[0], reverse=True)

        return [
            VectorSearchResult(
                id=rec.id,
                score=score,
                document_text=rec.document_text,
                metadata=rec.metadata,
            )
            for score, rec in scored[:top_k]
        ]

    def count(self, where: dict[str, Any] | None = None) -> int:
        """Count records matching filter."""
        if not where:
            return len(self._records)
        return sum(1 for rec in self._records.values() if _matches_filter(rec.metadata, where))

    def reset(self) -> None:
        """Purge all stored records."""
        self._records.clear()
