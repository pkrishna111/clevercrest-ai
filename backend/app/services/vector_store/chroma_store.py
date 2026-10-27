"""ChromaDB implementation of the CleverCrest AI Vector Store (Module 13)."""

import logging
from pathlib import Path
from typing import Any

import chromadb
from chromadb.api.models.Collection import Collection

from app.core.config import settings
from app.services.vector_store.base import (
    BaseVectorStore,
    VectorRecord,
    VectorSearchResult,
)
from app.services.vector_store.exceptions import (
    VectorDeletionError,
    VectorIndexingError,
    VectorSearchError,
    VectorValidationError,
)

logger = logging.getLogger(__name__)


def _format_chroma_where(where: dict[str, Any] | None) -> dict[str, Any] | None:
    """Format a standard dictionary into a ChromaDB-compatible `where` clause.

    If multiple conditions are present and no logical operator ($and / $or) is at top level,
    wrap them in an explicit `$and` clause as required by ChromaDB.
    """
    if not where:
        return None

    # If it's already using logical operators, return as-is
    if any(k.startswith("$") for k in where.keys()):
        return where

    # Convert simple key-value pairs
    conditions: list[dict[str, Any]] = []
    for k, v in where.items():
        if isinstance(v, dict):
            conditions.append({k: v})
        elif isinstance(v, (list, tuple)):
            conditions.append({k: {"$in": list(v)}})
        else:
            conditions.append({k: {"$eq": str(v) if v is not None else ""}})

    if len(conditions) == 1:
        return conditions[0]
    return {"$and": conditions}


class ChromaVectorStore(BaseVectorStore):
    """Production vector store implementation using ChromaDB PersistentClient."""

    def __init__(
        self,
        persist_directory: str | None = None,
        collection_name: str | None = None,
        expected_dimensions: int | None = None,
    ) -> None:
        self.persist_directory = persist_directory or settings.vector_store_path
        self.collection_name = collection_name or settings.vector_collection_name
        self.expected_dimensions = expected_dimensions or settings.embedding_dimensions

        # Ensure local persistence folder exists
        Path(self.persist_directory).mkdir(parents=True, exist_ok=True)

        try:
            self._client = chromadb.PersistentClient(path=self.persist_directory)
            self._collection: Collection = self._client.get_or_create_collection(
                name=self.collection_name,
                metadata={"hnsw:space": "cosine"},
            )
            logger.info(
                "Initialized ChromaVectorStore (dir: %s, collection: %s, dims: %s)",
                self.persist_directory,
                self.collection_name,
                self.expected_dimensions,
            )
        except Exception as exc:
            logger.error("Failed to initialize ChromaDB PersistentClient: %s", exc, exc_info=True)
            raise VectorIndexingError(f"Failed to initialize ChromaDB: {exc}") from exc

    def upsert(self, records: list[VectorRecord]) -> int:
        """Insert or replace vector records in ChromaDB."""
        if not records:
            return 0

        # Validate all records before sending to Chroma
        for rec in records:
            rec.validate(expected_dimensions=self.expected_dimensions)

        ids: list[str] = []
        embeddings: list[list[float]] = []
        documents: list[str] = []
        metadatas: list[dict[str, Any]] = []

        for rec in records:
            ids.append(rec.id)
            embeddings.append(rec.vector)
            documents.append(rec.document_text)

            # Sanitize metadata (Chroma requires str, int, float, or bool)
            cleaned_meta: dict[str, Any] = {}
            for k, v in rec.metadata.items():
                if v is None:
                    cleaned_meta[k] = ""
                elif isinstance(v, (str, int, float, bool)):
                    cleaned_meta[k] = v
                else:
                    cleaned_meta[k] = str(v)
            metadatas.append(cleaned_meta)

        try:
            self._collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=documents,
                metadatas=metadatas,
            )
            return len(records)
        except Exception as exc:
            logger.error("Failed to upsert %d records into ChromaDB: %s", len(records), exc, exc_info=True)
            raise VectorIndexingError(f"Failed to upsert records into ChromaDB: {exc}") from exc

    def delete_by_filter(self, where: dict[str, Any]) -> int:
        """Delete vectors matching metadata filter."""
        chroma_where = _format_chroma_where(where)
        if not chroma_where:
            raise VectorValidationError("Cannot delete vectors without filter criteria.")

        try:
            # Query count of matching items before deletion to report count
            existing = self._collection.get(where=chroma_where)
            count = len(existing["ids"]) if existing and "ids" in existing else 0
            if count > 0:
                self._collection.delete(where=chroma_where)
            return count
        except Exception as exc:
            logger.error("Failed to delete records from ChromaDB with where=%s: %s", chroma_where, exc, exc_info=True)
            raise VectorDeletionError(f"Failed to delete records from ChromaDB: {exc}") from exc

    def query(
        self,
        vector: list[float],
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[VectorSearchResult]:
        """Perform similarity search with metadata filter."""
        if not vector or not isinstance(vector, (list, tuple)):
            raise VectorValidationError("Query vector must be a non-empty sequence of floats.")
        if self.expected_dimensions and len(vector) != self.expected_dimensions:
            raise VectorValidationError(
                f"Query vector dimensions mismatch: expected {self.expected_dimensions}, got {len(vector)}."
            )

        chroma_where = _format_chroma_where(where)
        try:
            query_kwargs: dict[str, Any] = {
                "query_embeddings": [vector],
                "n_results": max(1, top_k),
            }
            if chroma_where:
                query_kwargs["where"] = chroma_where

            res = self._collection.query(**query_kwargs)

            results: list[VectorSearchResult] = []
            if not res or not res.get("ids") or len(res["ids"]) == 0:
                return results

            ids = res["ids"][0]
            distances = res["distances"][0] if res.get("distances") else [0.0] * len(ids)
            docs = res["documents"][0] if res.get("documents") else [""] * len(ids)
            metas = res["metadatas"][0] if res.get("metadatas") else [{}] * len(ids)

            for item_id, dist, doc_text, meta in zip(ids, distances, docs, metas):
                # Convert cosine distance to cosine similarity: sim = 1.0 - dist, clamped in [0.0, 1.0]
                similarity_score = max(0.0, min(1.0, 1.0 - float(dist)))
                results.append(
                    VectorSearchResult(
                        id=item_id,
                        score=similarity_score,
                        document_text=doc_text or "",
                        metadata=meta or {},
                    )
                )
            return results
        except Exception as exc:
            logger.error("Failed to execute query in ChromaDB: %s", exc, exc_info=True)
            raise VectorSearchError(f"Failed to execute query in ChromaDB: {exc}") from exc

    def count(self, where: dict[str, Any] | None = None) -> int:
        """Count vectors matching filter, or total count if where is None."""
        try:
            if not where:
                return self._collection.count()
            chroma_where = _format_chroma_where(where)
            existing = self._collection.get(where=chroma_where)
            return len(existing["ids"]) if existing and "ids" in existing else 0
        except Exception as exc:
            logger.error("Failed to count vectors in ChromaDB: %s", exc, exc_info=True)
            raise VectorStoreError(f"Failed to count vectors in ChromaDB: {exc}") from exc

    def reset(self) -> None:
        """Purge and recreate the collection."""
        try:
            self._client.delete_collection(self.collection_name)
        except Exception:
            pass
        self._collection = self._client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"},
        )
