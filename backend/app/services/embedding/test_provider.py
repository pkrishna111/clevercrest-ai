"""Deterministic offline test embedding provider for CleverCrest AI (Module 12).

Provides reproducible, normalized, mathematically valid embedding vectors for
automated tests without network calls, external binaries, or GPU requirements.
"""

import hashlib
import math
import random
from typing import Sequence

from app.services.embedding.base import (
    BaseEmbeddingProvider,
    EmbeddingBatchResult,
    EmbeddingResult,
)
from app.services.embedding.exceptions import InvalidInputError


class DeterministicTestEmbeddingProvider(BaseEmbeddingProvider):
    """Generates deterministic, unit-normalized vectors derived from input text hashes."""

    def __init__(
        self,
        model_name: str = "deterministic-test-model",
        dimensions: int = 384,
    ) -> None:
        self._model_name = model_name
        self._dimensions = dimensions

    @property
    def provider_name(self) -> str:
        return "test"

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def embed_text(self, text: str) -> EmbeddingResult:
        """Generate a deterministic unit-length vector for the input text."""
        trimmed = self.validate_input_text(text)

        # Derive reproducible seed from SHA-256 of UTF-8 encoded text
        digest = hashlib.sha256(trimmed.encode("utf-8")).digest()
        seed = int.from_bytes(digest[:8], "big")
        rng = random.Random(seed)

        # Generate Gaussian samples
        raw_vec = [rng.gauss(0.0, 1.0) for _ in range(self.dimensions)]

        # L2-normalize to unit hypersphere
        norm = math.sqrt(sum(x * x for x in raw_vec))
        if norm > 0.0:
            vec = [x / norm for x in raw_vec]
        else:
            vec = [0.0] * self.dimensions
            vec[0] = 1.0

        validated_vec = self.validate_vector(vec)
        token_count = max(1, len(trimmed.split()))

        return EmbeddingResult(
            text=trimmed,
            vector=validated_vec,
            model_name=self.model_name,
            dimensions=self.dimensions,
            token_count=token_count,
        )

    def embed_batch(self, texts: list[str]) -> EmbeddingBatchResult:
        """Generate deterministic unit-length vectors for a batch of input texts."""
        if not isinstance(texts, list):
            raise InvalidInputError(f"Texts must be a list of strings, got {type(texts).__name__}")

        results: list[EmbeddingResult] = []
        total_tokens = 0

        for text in texts:
            res = self.embed_text(text)
            results.append(res)
            if res.token_count is not None:
                total_tokens += res.token_count

        return EmbeddingBatchResult(
            embeddings=results,
            model_name=self.model_name,
            dimensions=self.dimensions,
            total_tokens=total_tokens,
        )
