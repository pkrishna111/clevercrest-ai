"""Domain exceptions for CleverCrest AI RAG Service and LLM Providers (Module 15)."""


class RAGServiceError(Exception):
    """Base exception for all RAG service errors."""
    pass


class LLMProviderError(RAGServiceError):
    """Base exception for upstream LLM provider failures."""
    pass


class LLMProviderConfigurationError(LLMProviderError):
    """Raised when an LLM provider is misconfigured (missing API key, invalid URL, or unsupported provider)."""
    pass


class LLMTimeoutError(LLMProviderError):
    """Raised when the LLM provider invocation times out."""
    pass


class LLMRateLimitError(LLMProviderError):
    """Raised when the LLM provider responds with rate limit / quota exhaustion."""
    pass


class LLMResponseMalformedError(LLMProviderError):
    """Raised when the LLM provider returns an unparseable or empty response."""
    pass


class InsufficientKnowledgeError(RAGServiceError):
    """Raised when the query context contains zero eligible knowledge."""
    pass


class PromptInjectionDetectedError(RAGServiceError):
    """Raised when explicit malicious prompt injection patterns are identified in context."""
    pass
