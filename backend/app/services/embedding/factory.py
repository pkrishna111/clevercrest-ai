"""Provider factory and lifecycle registry for CleverCrest AI Embedding Providers (Module 12)."""

from typing import Any

from app.core.config import settings
from app.services.embedding.base import BaseEmbeddingProvider
from app.services.embedding.exceptions import EmbeddingProviderError
from app.services.embedding.fastembed_provider import FastEmbedProvider
from app.services.embedding.test_provider import DeterministicTestEmbeddingProvider

_PROVIDER_CACHE: dict[tuple[str, str, int], BaseEmbeddingProvider] = {}
_PROVIDER_OVERRIDE: BaseEmbeddingProvider | None = None


def set_embedding_provider_override(provider: BaseEmbeddingProvider | None) -> None:
    """Set or clear an embedding provider instance override (typically for tests)."""
    global _PROVIDER_OVERRIDE
    _PROVIDER_OVERRIDE = provider


def get_embedding_provider(
    provider_type: str | None = None,
    model_name: str | None = None,
    dimensions: int | None = None,
    batch_size: int | None = None,
    cache_dir: str | None = None,
) -> BaseEmbeddingProvider:
    """Retrieve or initialize a singleton cached instance of the requested embedding provider."""
    global _PROVIDER_OVERRIDE
    if _PROVIDER_OVERRIDE is not None:
        return _PROVIDER_OVERRIDE

    default_provider = (
        "test"
        if getattr(settings, "app_env", "") == "test" and settings.embedding_provider == "fastembed"
        else settings.embedding_provider
    )
    resolved_provider = (provider_type or default_provider).lower().strip()
    resolved_model = model_name or settings.embedding_model_name
    resolved_dims = dimensions or settings.embedding_dimensions
    resolved_batch_size = batch_size or settings.embedding_batch_size
    resolved_cache_dir = cache_dir or settings.embedding_cache_dir

    cache_key = (resolved_provider, resolved_model, resolved_dims)
    if cache_key in _PROVIDER_CACHE:
        return _PROVIDER_CACHE[cache_key]

    provider: BaseEmbeddingProvider
    if resolved_provider == "fastembed":
        provider = FastEmbedProvider(
            model_name=resolved_model,
            dimensions=resolved_dims,
            batch_size=resolved_batch_size,
            cache_dir=resolved_cache_dir,
        )
    elif resolved_provider in ("test", "deterministic_test", "mock"):
        provider = DeterministicTestEmbeddingProvider(
            model_name=resolved_model,
            dimensions=resolved_dims,
        )
    else:
        raise EmbeddingProviderError(
            f"Unsupported embedding provider: '{resolved_provider}'. "
            "Supported providers: 'fastembed', 'test'."
        )

    _PROVIDER_CACHE[cache_key] = provider
    return provider


def reset_embedding_provider_cache() -> None:
    """Clear cached provider instances (primarily used for test isolation)."""
    global _PROVIDER_OVERRIDE
    _PROVIDER_CACHE.clear()
    _PROVIDER_OVERRIDE = None
