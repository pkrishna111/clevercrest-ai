"""Deterministic test implementation of CleverCrest AI LLM Provider (Module 15).

Provides zero-network, zero-cost, deterministic execution for fast unit and integration tests.
Supports configurable failure simulation: timeouts, rate limits, server errors, and malformed responses.
"""

import re
import time
from typing import Any

from app.services.rag.base import (
    BaseLLMProvider,
    LLMGenerationRequest,
    LLMGenerationResponse,
)
from app.services.rag.exceptions import (
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseMalformedError,
    LLMTimeoutError,
)


class DeterministicTestLLMProvider(BaseLLMProvider):
    """Deterministic, configurable LLM provider for unit and regression testing."""

    def __init__(
        self,
        model_name: str = "test-deterministic-llm",
        default_answer: str | None = None,
    ) -> None:
        self._model_name = model_name
        self.default_answer = default_answer
        self.simulate_timeout = False
        self.simulate_rate_limit = False
        self.simulate_provider_error = False
        self.simulate_malformed = False
        self.recorded_requests: list[LLMGenerationRequest] = []

    @property
    def provider_name(self) -> str:
        return "test"

    @property
    def model_name(self) -> str:
        return self._model_name

    def reset(self) -> None:
        """Reset all simulated failure modes and recorded requests."""
        self.simulate_timeout = False
        self.simulate_rate_limit = False
        self.simulate_provider_error = False
        self.simulate_malformed = False
        self.recorded_requests.clear()

    def generate(self, request: LLMGenerationRequest) -> LLMGenerationResponse:
        """Execute deterministic generation or trigger configured failure simulation."""
        call_start = time.perf_counter()
        self.recorded_requests.append(request)

        # 1. Failure simulation hooks
        if self.simulate_timeout:
            raise LLMTimeoutError("Simulated LLM provider request timeout (30s exceeded).")
        if self.simulate_rate_limit:
            raise LLMRateLimitError("Simulated upstream LLM rate limit (quota exceeded).")
        if self.simulate_provider_error:
            raise LLMProviderError("Simulated upstream LLM provider 500 internal server error.")
        if self.simulate_malformed:
            raise LLMResponseMalformedError("Simulated malformed or empty response payload from provider.")

        # 2. Check for configured default answer
        if self.default_answer is not None:
            latency_ms = max(0, int(round((time.perf_counter() - call_start) * 1000)))
            return LLMGenerationResponse(
                content=self.default_answer,
                model_name=self.model_name,
                token_usage={"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160},
                finish_reason="stop",
                provider_name=self.provider_name,
                provider_request_id=None,
                latency_ms=latency_ms,
            )

        # 3. Grounded synthesis logic:
        # Check if reference documents were provided in the prompt
        ref_match = re.search(r"<reference_documents>(.*?)</reference_documents>", request.prompt, re.DOTALL)
        ref_content = ref_match.group(1).strip() if ref_match else ""

        if not ref_content or "No relevant organizational knowledge found" in ref_content:
            generated_text = "Based on the available organizational knowledge, I do not have enough information to answer this question."
        else:
            # Deterministic answer reflecting available references
            # Extract document titles from references
            doc_titles = re.findall(r'Document:\s*"([^"]+)"', ref_content)
            unique_titles = list(dict.fromkeys(doc_titles))

            if unique_titles:
                titles_str = ", ".join(f'"{t}"' for t in unique_titles)
                generated_text = f"According to organizational knowledge in {titles_str}, the requested operational standards and procedures are established [1]."
            else:
                generated_text = "Based on verified organizational knowledge, the requested procedures are documented and active [1]."

        latency_ms = max(0, int(round((time.perf_counter() - call_start) * 1000)))
        return LLMGenerationResponse(
            content=generated_text,
            model_name=self.model_name,
            token_usage={
                "prompt_tokens": max(10, len(request.prompt) // 4),
                "completion_tokens": max(5, len(generated_text) // 4),
                "total_tokens": max(15, (len(request.prompt) + len(generated_text)) // 4),
            },
            finish_reason="stop",
            provider_name=self.provider_name,
            provider_request_id=None,
            latency_ms=latency_ms,
        )
