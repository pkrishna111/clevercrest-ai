"""FastEmbed provider implementation for CleverCrest AI (Module 12).

Uses Qdrant's lightweight, ONNX-optimized FastEmbed runtime for local CPU
embedding inference without PyTorch bloat or remote API dependencies.
"""

import logging
from typing import Any

from app.services.embedding.base import (
    BaseEmbeddingProvider,
    EmbeddingBatchResult,
    EmbeddingResult,
)
from app.services.embedding.exceptions import (
    EmbeddingProviderError,
    InvalidInputError,
    ModelUnavailableError,
)

logger = logging.getLogger(__name__)


class FastEmbedProvider(BaseEmbeddingProvider):
    """Local embedding provider powered by FastEmbed (ONNX Runtime)."""

    def __init__(
        self,
        model_name: str = "BAAI/bge-small-en-v1.5",
        dimensions: int = 384,
        batch_size: int = 64,
        cache_dir: str | None = None,
    ) -> None:
        self._model_name = model_name
        self._dimensions = dimensions
        self._batch_size = batch_size
        self._cache_dir = cache_dir
        self._model: Any = None

    @property
    def provider_name(self) -> str:
        return "fastembed"

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimensions(self) -> int:
        return self._dimensions

    @property
    def batch_size(self) -> int:
        return self._batch_size

    def _get_model(self) -> Any:
        """Lazy loader for FastEmbed TextEmbedding instance."""
        if self._model is None:
            try:
                from fastembed import TextEmbedding
            except ImportError as imp_err:
                raise ModelUnavailableError(
                    f"FastEmbed library is not installed: {imp_err}"
                ) from imp_err

            try:
                kwargs: dict[str, Any] = {"model_name": self._model_name}
                if self._cache_dir:
                    kwargs["cache_dir"] = self._cache_dir
                self._model = TextEmbedding(**kwargs)
                logger.info(
                    "Initialized FastEmbed model '%s' (dimensions: %d)",
                    self._model_name,
                    self._dimensions,
                )
            except Exception as load_err:
                raise ModelUnavailableError(
                    f"Failed to load FastEmbed model '{self._model_name}': {load_err}"
                ) from load_err

        return self._model

    def embed_text(self, text: str) -> EmbeddingResult:
        """Generate an embedding vector for a single text input."""
        trimmed = self.validate_input_text(text)
        batch_res = self.embed_batch([trimmed])
        if not batch_res.embeddings:
            raise EmbeddingProviderError("Failed to generate embedding for text input.")
        return batch_res.embeddings[0]

    def embed_batch(self, texts: list[str]) -> EmbeddingBatchResult:
        """Generate embedding vectors for a batch of text inputs."""
        if not isinstance(texts, list):
            raise InvalidInputError(f"Texts must be a list of strings, got {type(texts).__name__}")

        if not texts:
            return EmbeddingBatchResult(
                embeddings=[],
                model_name=self.model_name,
                dimensions=self.dimensions,
                total_tokens=0,
            )

        # Validate every text input in the batch
        validated_texts = [self.validate_input_text(t) for t in texts]

        model = self._get_model()
        try:
            raw_embeddings = list(
                model.embed(validated_texts, batch_size=self._batch_size)
            )
        except Exception as inf_err:
            raise EmbeddingProviderError(
                f"FastEmbed inference failed for model '{self._model_name}': {inf_err}"
            ) from inf_err

        if len(raw_embeddings) != len(validated_texts):
            raise EmbeddingProviderError(
                f"Embedding output count mismatch: expected {len(validated_texts)}, got {len(raw_embeddings)}"
            )

        results: list[EmbeddingResult] = []
        total_tokens = 0

        for text_item, raw_vec in zip(validated_texts, raw_embeddings):
            # FastEmbed outputs numpy ndarray of float32
            vector_floats = [float(val) for val in raw_vec]
            clean_vector = self.validate_vector(vector_floats)
            token_count = max(1, len(text_item.split()))
            total_tokens += token_count

            results.append(
                EmbeddingResult(
                    text=text_item,
                    vector=clean_vector,
                    model_name=self.model_name,
                    dimensions=self.dimensions,
                    token_count=token_count,
                )
            )

        return EmbeddingBatchResult(
            embeddings=results,
            model_name=self.model_name,
            dimensions=self.dimensions,
            total_tokens=total_tokens,
        )
