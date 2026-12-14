"""OpenRouter LLM Provider for CleverCrest AI (Module 15 & Module 18).

Provides enterprise integration with OpenRouter's unified LLM API gateway:
- Standardized endpoint: https://openrouter.ai/api/v1/chat/completions
- Identification headers: HTTP-Referer, X-Title
- Support for multi-turn structured message histories
- Robust error classification: configuration, timeout, rate limit, provider error, malformed response
- Zero credential leakage in representations, logs, and exception messages
"""

import json
import logging
import time
from typing import Any

import httpx

from app.core.config import settings
from app.services.rag.base import (
    BaseLLMProvider,
    LLMGenerationRequest,
    LLMGenerationResponse,
)
from app.services.rag.exceptions import (
    LLMProviderConfigurationError,
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseMalformedError,
    LLMTimeoutError,
)

logger = logging.getLogger(__name__)

OPENROUTER_DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_DEFAULT_MODEL = "meta-llama/llama-3.1-8b-instruct:free"


class OpenRouterLLMProvider(BaseLLMProvider):
    """LLM Provider communicating with OpenRouter chat completions API."""

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        self._api_key = api_key or settings.openrouter_api_key or settings.llm_api_key
        self._model_name = (
            model_name
            or settings.openrouter_model_name
            or settings.llm_model_name
            or OPENROUTER_DEFAULT_MODEL
        )
        self._base_url = (
            base_url
            or settings.openrouter_base_url
            or OPENROUTER_DEFAULT_BASE_URL
        ).rstrip("/")
        self._timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else float(settings.llm_timeout_seconds or 30.0)
        )

    @property
    def provider_name(self) -> str:
        return "openrouter"

    @property
    def model_name(self) -> str:
        return self._model_name

    def __repr__(self) -> str:
        return f"<OpenRouterLLMProvider model={self._model_name} base_url={self._base_url}>"

    def _sanitize(self, text: str) -> str:
        """Strip sensitive API key from logs or exception messages."""
        if not text:
            return ""
        if self._api_key and self._api_key in text:
            return text.replace(self._api_key, "[REDACTED_API_KEY]")
        return text

    def generate(self, request: LLMGenerationRequest) -> LLMGenerationResponse:
        """Execute chat completion request to OpenRouter API."""
        if not self._api_key:
            raise LLMProviderConfigurationError(
                "LLM provider 'openrouter' requires 'OPENROUTER_API_KEY' (or 'LLM_API_KEY') to be configured in your environment."
            )

        endpoint = f"{self._base_url}/chat/completions"
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
            "HTTP-Referer": "https://clevercrest.ai",
            "X-Title": "CleverCrest AI",
        }

        # Build messages payload
        messages: list[dict[str, str]] = []
        if request.messages:
            messages = list(request.messages)
            # Ensure system prompt is present at index 0 if specified and not already in messages
            if request.system_prompt and not any(m.get("role") == "system" for m in messages):
                messages.insert(0, {"role": "system", "content": request.system_prompt})
        else:
            if request.system_prompt:
                messages.append({"role": "system", "content": request.system_prompt})
            messages.append({"role": "user", "content": request.prompt})

        payload: dict[str, Any] = {
            "model": self.model_name,
            "messages": messages,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
        }
        if request.stop_sequences:
            payload["stop"] = request.stop_sequences

        call_start = time.perf_counter()
        try:
            with httpx.Client(timeout=self._timeout_seconds) as client:
                response = client.post(endpoint, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(
                f"OpenRouter generation timed out after {self._timeout_seconds}s."
            ) from exc
        except httpx.RequestError as exc:
            sanitized_err = self._sanitize(str(exc))
            raise LLMProviderError(
                f"OpenRouter connection error: {sanitized_err}"
            ) from exc

        # Handle upstream status codes
        if response.status_code in (401, 403):
            raise LLMProviderConfigurationError(
                "OpenRouter authentication failed: invalid API key or insufficient permissions."
            )

        if response.status_code == 402:
            raise LLMRateLimitError(
                "OpenRouter credit balance exhausted or quota limit reached."
            )

        if response.status_code == 429:
            raise LLMRateLimitError(
                "OpenRouter rate limit exceeded. Please retry in a few moments."
            )

        if response.status_code == 408:
            raise LLMTimeoutError("OpenRouter request timed out.")

        if response.status_code >= 500:
            raise LLMProviderError(
                f"OpenRouter upstream service error (HTTP {response.status_code})."
            )

        if response.status_code != 200:
            error_msg = f"HTTP {response.status_code}"
            try:
                err_data = response.json()
                if isinstance(err_data, dict) and "error" in err_data:
                    error_detail = err_data["error"]
                    if isinstance(error_detail, dict):
                        error_msg = error_detail.get("message", error_msg)
                    elif isinstance(error_detail, str):
                        error_msg = error_detail
            except Exception:
                pass
            sanitized_msg = self._sanitize(error_msg)
            raise LLMProviderError(f"OpenRouter rejected request: {sanitized_msg}")

        # Parse JSON response
        try:
            data = response.json()
        except Exception as exc:
            raise LLMResponseMalformedError("OpenRouter returned unparseable non-JSON response.") from exc

        choices = data.get("choices")
        if not choices or not isinstance(choices, list) or len(choices) == 0:
            raise LLMResponseMalformedError("OpenRouter response contained no choices.")

        first_choice = choices[0]
        if not isinstance(first_choice, dict):
            raise LLMResponseMalformedError("OpenRouter response choice is not a valid object.")

        message = first_choice.get("message", {})
        content = message.get("content")
        if content is None:
            raise LLMResponseMalformedError("OpenRouter choice did not contain message content.")

        token_usage = data.get("usage")
        if not isinstance(token_usage, dict):
            token_usage = {}

        finish_reason = first_choice.get("finish_reason") or "stop"
        resolved_model = data.get("model") or self.model_name
        latency_ms = max(0, int(round((time.perf_counter() - call_start) * 1000)))
        raw_id = data.get("id")
        provider_request_id = (
            raw_id.strip()
            if isinstance(raw_id, str) and raw_id.strip()
            else response.headers.get("x-request-id")
        )

        return LLMGenerationResponse(
            content=content,
            model_name=resolved_model,
            token_usage=token_usage,
            finish_reason=str(finish_reason),
            provider_name=self.provider_name,
            provider_request_id=provider_request_id,
            latency_ms=latency_ms,
        )
