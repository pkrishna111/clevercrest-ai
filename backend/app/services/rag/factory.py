"""Factory and dependency injection for CleverCrest AI LLM Providers (Module 15 & 18).

Supports explicit provider configuration ('mock', 'openrouter', 'groq', 'openai', 'gemini', 'http', 'rest')
with strict validation, actionable error messages, and zero credential leakage.
"""

import logging
from typing import Any

from app.core.config import settings
from app.services.rag.base import BaseLLMProvider
from app.services.rag.exceptions import LLMProviderConfigurationError
from app.services.rag.providers.groq_provider import GroqLLMProvider
from app.services.rag.providers.http_provider import HTTPLLMProvider
from app.services.rag.providers.openrouter_provider import OpenRouterLLMProvider
from app.services.rag.providers.test_provider import DeterministicTestLLMProvider

logger = logging.getLogger(__name__)

_PROVIDER_INSTANCE: BaseLLMProvider | None = None
_PROVIDER_OVERRIDE: BaseLLMProvider | None = None


def get_llm_provider(provider_type: str | None = None) -> BaseLLMProvider:
    """Resolve and return the configured BaseLLMProvider instance.

    Supported provider types:
    - 'mock' / 'test' / 'deterministic': In-memory deterministic test provider.
    - 'openrouter': OpenRouter unified gateway (requires OPENROUTER_API_KEY or LLM_API_KEY).
    - 'groq': Groq high-speed inference API (requires GROQ_API_KEY or LLM_API_KEY).
    - 'openai': OpenAI chat completion API (requires LLM_API_KEY).
    - 'gemini': Google Gemini via OpenAI-compatible REST endpoint (requires LLM_API_KEY).
    - 'http' / 'rest': Custom OpenAI-compatible HTTP endpoint (requires LLM_API_BASE_URL).

    Raises LLMProviderConfigurationError on unrecognized or misconfigured providers.
    """
    global _PROVIDER_INSTANCE, _PROVIDER_OVERRIDE

    if _PROVIDER_OVERRIDE is not None:
        return _PROVIDER_OVERRIDE

    if _PROVIDER_INSTANCE is not None and provider_type is None:
        return _PROVIDER_INSTANCE

    resolved_type = (provider_type or settings.llm_provider).lower().strip()

    if resolved_type in ("test", "mock", "deterministic"):
        provider = DeterministicTestLLMProvider(
            model_name=settings.llm_model_name or "mock-gpt-4o-mini"
        )
    elif resolved_type == "openrouter":
        api_key = settings.openrouter_api_key or settings.llm_api_key
        if not api_key:
            raise LLMProviderConfigurationError(
                "LLM provider 'openrouter' requires 'OPENROUTER_API_KEY' (or 'LLM_API_KEY') to be configured in your environment."
            )
        provider = OpenRouterLLMProvider(
            api_key=api_key,
            model_name=settings.openrouter_model_name or settings.llm_model_name,
            base_url=settings.openrouter_base_url,
            timeout_seconds=float(settings.llm_timeout_seconds),
        )
    elif resolved_type == "groq":
        api_key = settings.groq_api_key or settings.llm_api_key
        if not api_key:
            raise LLMProviderConfigurationError(
                "LLM provider 'groq' requires 'GROQ_API_KEY' (or 'LLM_API_KEY') to be configured in your environment."
            )
        provider = GroqLLMProvider(
            api_key=api_key,
            model_name=settings.groq_model_name or settings.llm_model_name,
            base_url=settings.groq_base_url,
            timeout_seconds=float(settings.llm_timeout_seconds),
        )
    elif resolved_type == "openai":
        base_url = (settings.llm_api_base_url or "https://api.openai.com/v1").rstrip("/")
        # If targeting official OpenAI without a key, raise actionable configuration error
        if "api.openai.com" in base_url and not settings.llm_api_key:
            raise LLMProviderConfigurationError(
                "LLM provider 'openai' requires 'LLM_API_KEY' to be configured in your environment."
            )
        provider = HTTPLLMProvider(
            api_key=settings.llm_api_key,
            base_url=base_url,
            model_name=settings.llm_model_name or "gpt-4o-mini",
            timeout_seconds=float(settings.llm_timeout_seconds),
            provider_label="openai",
        )
    elif resolved_type == "gemini":
        base_url = (
            settings.llm_api_base_url
            or "https://generativelanguage.googleapis.com/v1beta/openai"
        ).rstrip("/")
        if not settings.llm_api_key:
            raise LLMProviderConfigurationError(
                "LLM provider 'gemini' requires 'LLM_API_KEY' to be configured in your environment."
            )
        provider = HTTPLLMProvider(
            api_key=settings.llm_api_key,
            base_url=base_url,
            model_name=settings.llm_model_name or "gemini-1.5-flash",
            timeout_seconds=float(settings.llm_timeout_seconds),
            provider_label="gemini",
        )
    elif resolved_type in ("http", "rest"):
        if not settings.llm_api_base_url:
            raise LLMProviderConfigurationError(
                "LLM provider 'http'/'rest' requires 'LLM_API_BASE_URL' to be configured."
            )
        provider = HTTPLLMProvider(
            api_key=settings.llm_api_key,
            base_url=settings.llm_api_base_url,
            model_name=settings.llm_model_name or "custom-model",
            timeout_seconds=float(settings.llm_timeout_seconds),
        )
    else:
        raise LLMProviderConfigurationError(
            f"Unsupported LLM provider '{resolved_type}'. "
            f"Supported providers are: 'mock', 'openrouter', 'groq', 'openai', 'gemini', 'http', 'rest'."
        )

    if provider_type is None:
        _PROVIDER_INSTANCE = provider

    return provider


def get_active_provider_info() -> dict[str, Any]:
    """Return sanitized public configuration metadata for the active LLM provider.

    Guarantees: Zero credential or API key leakage.
    """
    provider_name = (settings.llm_provider or "mock").lower().strip()
    try:
        provider = get_llm_provider()
        model_name = provider.model_name
        is_mock = isinstance(provider, DeterministicTestLLMProvider)
        is_configured = True
    except LLMProviderConfigurationError:
        if provider_name == "groq":
            model_name = settings.groq_model_name or settings.llm_model_name
        elif provider_name == "openrouter":
            model_name = settings.openrouter_model_name or settings.llm_model_name
        else:
            model_name = settings.llm_model_name
        is_mock = False
        is_configured = False

    return {
        "provider_name": provider_name,
        "model_name": model_name,
        "is_mock": is_mock,
        "is_configured": is_configured,
        "timeout_seconds": float(settings.llm_timeout_seconds),
    }


def set_llm_provider_override(override: BaseLLMProvider | None) -> None:
    """Set an override provider for deterministic unit testing."""
    global _PROVIDER_OVERRIDE
    _PROVIDER_OVERRIDE = override


def reset_llm_provider_cache() -> None:
    """Reset cached singleton provider instances."""
    global _PROVIDER_INSTANCE, _PROVIDER_OVERRIDE
    _PROVIDER_INSTANCE = None
    _PROVIDER_OVERRIDE = None
