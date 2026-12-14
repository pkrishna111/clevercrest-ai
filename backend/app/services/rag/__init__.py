"""CleverCrest AI RAG Service package (Module 15)."""

from app.services.rag.base import (
    BaseLLMProvider,
    LLMGenerationRequest,
    LLMGenerationResponse,
)
from app.services.rag.exceptions import (
    InsufficientKnowledgeError,
    LLMProviderConfigurationError,
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseMalformedError,
    LLMTimeoutError,
    RAGServiceError,
)
from app.services.rag.factory import (
    get_active_provider_info,
    get_llm_provider,
    reset_llm_provider_cache,
    set_llm_provider_override,
)
from app.services.rag.prompt_builder import PromptBuilder
from app.services.rag.providers.groq_provider import GroqLLMProvider
from app.services.rag.providers.http_provider import HTTPLLMProvider
from app.services.rag.providers.openrouter_provider import OpenRouterLLMProvider
from app.services.rag.providers.test_provider import DeterministicTestLLMProvider
from app.services.rag.service import (
    INSUFFICIENT_KNOWLEDGE_MESSAGE,
    RAGService,
)

__all__ = [
    "BaseLLMProvider",
    "DeterministicTestLLMProvider",
    "GroqLLMProvider",
    "HTTPLLMProvider",
    "INSUFFICIENT_KNOWLEDGE_MESSAGE",
    "InsufficientKnowledgeError",
    "LLMGenerationRequest",
    "LLMGenerationResponse",
    "LLMProviderConfigurationError",
    "LLMProviderError",
    "LLMRateLimitError",
    "LLMResponseMalformedError",
    "LLMTimeoutError",
    "OpenRouterLLMProvider",
    "PromptBuilder",
    "RAGQueryRequest",
    "RAGQueryResponse",
    "RAGService",
    "RAGServiceError",
    "RAGSourceCitation",
    "get_active_provider_info",
    "get_llm_provider",
    "reset_llm_provider_cache",
    "set_llm_provider_override",
]
