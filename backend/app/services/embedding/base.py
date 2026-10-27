"""Base contracts and data transfer models for CleverCrest AI Embedding Providers (Module 12)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
import math
from typing import Sequence

from app.services.embedding.exceptions import (
    DimensionalityMismatchError,
    EmbeddingProviderError,
    InvalidInputError,
)


@dataclass(frozen=True)
class EmbeddingResult:
    """Represents a validated embedding result for a single input text."""
    text: str
    vector: list[float]
    model_name: str
    dimensions: int
    token_count: int | None = None

    def __post_init__(self) -> None:
        if len(self.vector) != self.dimensions:
            raise DimensionalityMismatchError(
                f"Vector dimension mismatch: expected {self.dimensions}, got {len(self.vector)}"
            )


@dataclass(frozen=True)
class EmbeddingBatchResult:
    """Represents validated embedding results for a batch of input texts."""
    embeddings: list[EmbeddingResult]
    model_name: str
    dimensions: int
    total_tokens: int | None = None


class BaseEmbeddingProvider(ABC):
    """Abstract base class for all embedding provider implementations."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Canonical name identifying this provider (e.g. 'fastembed', 'test')."""
        pass

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Exact model identifier (e.g. 'BAAI/bge-small-en-v1.5')."""
        pass

    @property
    @abstractmethod
    def dimensions(self) -> int:
        """Vector dimensionality produced by this model (e.g. 384)."""
        pass

    def validate_input_text(self, text: str) -> str:
        """Validate input text, ensuring it is a non-empty, non-whitespace string."""
        if not isinstance(text, str):
            raise InvalidInputError(f"Input text must be a string, got {type(text).__name__}")
        trimmed = text.strip()
        if not trimmed:
            raise InvalidInputError("Input text cannot be empty or whitespace-only.")
        return trimmed

    def validate_vector(self, vector: Sequence[float]) -> list[float]:
        """Validate that the embedding vector matches dimensions and contains only finite floats."""
        if len(vector) != self.dimensions:
            raise DimensionalityMismatchError(
                f"Generated embedding vector length {len(vector)} does not match expected model dimensions {self.dimensions}."
            )

        clean_vector: list[float] = []
        for idx, val in enumerate(vector):
            try:
                f_val = float(val)
            except (ValueError, TypeError) as conv_err:
                raise EmbeddingProviderError(
                    f"Vector component at index {idx} cannot be converted to float: {val}"
                ) from conv_err

            if not math.isfinite(f_val):
                raise EmbeddingProviderError(
                    f"Non-finite value encountered in embedding vector at index {idx}: {f_val}"
                )
            clean_vector.append(f_val)

        return clean_vector

    @abstractmethod
    def embed_text(self, text: str) -> EmbeddingResult:
        """Generate and validate an embedding vector for a single text input."""
        pass

    @abstractmethod
    def embed_batch(self, texts: list[str]) -> EmbeddingBatchResult:
        """Generate and validate embedding vectors for a batch of text inputs."""
        pass
