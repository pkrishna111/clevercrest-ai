"""Chunk data structures for CleverCrest AI (Module 11 - Document Processing Engine)."""

from dataclasses import dataclass
import hashlib
from typing import Any


@dataclass
class ChunkData:
    """A single deterministic, structure-aware chunk with rich provenance metadata and hash."""

    chunk_index: int
    content: str
    char_count: int
    token_count: int
    provenance: dict[str, Any]
    checksum: str

    @classmethod
    def create(
        cls,
        chunk_index: int,
        content: str,
        provenance: dict[str, Any],
        token_count: int | None = None,
    ) -> "ChunkData":
        """Factory creating a ChunkData instance with auto-calculated metrics and SHA-256 hash."""
        clean_content = content.strip()
        char_count = len(clean_content)

        # Deterministic token approximation: ~4 characters per token or ~1.3 words per token
        if token_count is None:
            words = len(clean_content.split())
            token_count = max(1, int(words * 1.3)) if words > 0 else max(1, char_count // 4)

        checksum = hashlib.sha256(clean_content.encode("utf-8")).hexdigest()

        return cls(
            chunk_index=chunk_index,
            content=clean_content,
            char_count=char_count,
            token_count=token_count,
            provenance=provenance,
            checksum=checksum,
        )
