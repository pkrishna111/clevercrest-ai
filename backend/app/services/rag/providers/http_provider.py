"""HTTP-based REST LLM Provider for CleverCrest AI (Module 15).

Supports OpenAI-compatible chat completions or generic REST LLM endpoints.
Enforces timeout protection, error sanitization, and structured failure contracts.
"""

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
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseMalformedError,
    LLMTimeoutError,
)

logger = logging.getLogger(__name__)


class HTTPLLMProvider(BaseLLMProvider):
    """Generic HTTP REST LLM provider (OpenAI-compatible or local inference server)."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model_name: str | None = None,
        timeout_seconds: float | None = None,
        provider_label: str | None = None,
    ) -> None:
        self._api_key = api_key or settings.llm_api_key
        self._base_url = (base_url or settings.llm_api_base_url or "https://api.openai.com/v1").rstrip("/")
        self._model_name = model_name or settings.llm_model_name
        self._timeout_seconds = timeout_seconds or float(settings.llm_timeout_seconds)
        self._provider_name = (provider_label or "http").lower().strip() or "http"

    @property
    def provider_name(self) -> str:
        return self._provider_name

    @property
    def model_name(self) -> str:
        return self._model_name

    def __repr__(self) -> str:
        return f"<HTTPLLMProvider model={self._model_name} base_url={self._base_url}>"

    def generate(self, request: LLMGenerationRequest) -> LLMGenerationResponse:
        """Execute HTTP REST request to upstream LLM API."""
        endpoint = f"{self._base_url}/chat/completions"
        headers: dict[str, str] = {
            "Content-Type": "application/json",
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        messages: list[dict[str, str]] = []
        if request.messages:
            messages = list(request.messages)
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

                if response.status_code == 429:
                    raise LLMRateLimitError("Upstream LLM provider rate limit exceeded.")

                if response.status_code == 408:
                    raise LLMTimeoutError("Upstream LLM provider request timed out.")

                if response.status_code >= 500:
                    raise LLMProviderError(f"Upstream LLM provider returned server error (HTTP {response.status_code}).")

                if response.status_code != 200:
                    raise LLMProviderError(f"Upstream LLM provider rejected request (HTTP {response.status_code}).")

                data = response.json()
                choices = data.get("choices")
                if not choices or not isinstance(choices, list) or len(choices) == 0:
                    raise LLMResponseMalformedError("Upstream LLM returned malformed or empty choices payload.")

                first_choice = choices[0]
                message = first_choice.get("message", {})
                content = message.get("content", "")
                if not content:
                    raise LLMResponseMalformedError("Upstream LLM returned empty message content.")

                usage = data.get("usage")
                token_usage: dict[str, int] = {}
                if isinstance(usage, dict):
                    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                        val = usage.get(key)
                        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
                            token_usage[key] = val

                latency_ms = max(0, int(round((time.perf_counter() - call_start) * 1000)))
                raw_id = data.get("id")
                provider_request_id = (
                    raw_id.strip()
                    if isinstance(raw_id, str) and raw_id.strip()
                    else response.headers.get("x-request-id")
                )

                return LLMGenerationResponse(
                    content=content,
                    model_name=data.get("model", self.model_name),
                    token_usage=token_usage,
                    finish_reason=first_choice.get("finish_reason", "stop"),
                    provider_name=self.provider_name,
                    provider_request_id=provider_request_id,
                    latency_ms=latency_ms,
                )

        except (httpx.TimeoutException, httpx.ReadTimeout, httpx.ConnectTimeout) as exc:
            logger.error("LLM provider HTTP request timed out: %s", exc)
            raise LLMTimeoutError("LLM provider connection or read timed out.") from exc
        except (httpx.RequestError, httpx.HTTPError) as exc:
            logger.error("LLM provider HTTP network error: %s", exc)
            raise LLMProviderError(f"Network error communicating with LLM provider: {exc}") from exc
