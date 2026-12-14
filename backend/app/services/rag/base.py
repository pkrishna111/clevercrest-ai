"""Base contracts and data transfer models for CleverCrest AI LLM Providers (Module 15)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class LLMGenerationRequest:
    """Request payload passed to an LLM provider."""

    prompt: str
    system_prompt: str | None = None
    max_tokens: int = 1024
    temperature: float = 0.0
    stop_sequences: list[str] = field(default_factory=list)
    messages: list[dict[str, str]] | None = None


@dataclass(frozen=True)
class LLMGenerationResponse:
    """Standardized response returned by an LLM provider."""

    content: str
    model_name: str
    token_usage: dict[str, int] = field(default_factory=dict)
    finish_reason: str = "stop"
    provider_name: str | None = None
    provider_request_id: str | None = None
    latency_ms: int | None = None


class BaseLLMProvider(ABC):
    """Abstract base class for all LLM provider implementations."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Canonical name identifying this provider (e.g. 'mock', 'http', 'gemini')."""
        pass

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Model identifier string (e.g. 'gpt-4o-mini', 'gemini-1.5-pro')."""
        pass

    @abstractmethod
    def generate(self, request: LLMGenerationRequest) -> LLMGenerationResponse:
        """Generate text from the provided prompt using the underlying LLM."""
        pass
