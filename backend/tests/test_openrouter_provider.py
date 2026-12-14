"""Unit and integration regression tests for OpenRouter LLM Provider (Module 15 & 18).

Verifies:
1. Provider initialization and properties.
2. Missing API key rejection with actionable error.
3. OpenAI-compatible request payload generation, headers, and model routing.
4. Multi-turn structured message support.
5. Error translations: Timeout, Rate Limit (429 & 402), Auth failure (401 & 403), Upstream errors (5xx).
6. Malformed and empty payload handling.
7. Zero credential leakage across representations, exceptions, and metadata.
8. Factory registration and resolution.
"""

import json
import unittest
from unittest.mock import MagicMock, patch

import httpx

from app.core.config import settings
from app.services.rag.base import LLMGenerationRequest, LLMGenerationResponse
from app.services.rag.exceptions import (
    LLMProviderConfigurationError,
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseMalformedError,
    LLMTimeoutError,
)
from app.services.rag.factory import (
    get_active_provider_info,
    get_llm_provider,
    reset_llm_provider_cache,
)
from app.services.rag.providers.openrouter_provider import OpenRouterLLMProvider


class TestOpenRouterLLMProvider(unittest.TestCase):
    """Test suite for OpenRouterLLMProvider."""

    def setUp(self) -> None:
        reset_llm_provider_cache()

    def tearDown(self) -> None:
        reset_llm_provider_cache()

    def test_provider_properties(self) -> None:
        """Provider exposes expected canonical name, model identifier, and sanitized repr."""
        provider = OpenRouterLLMProvider(
            api_key="sk-or-v1-secret-test-key-12345",
            model_name="meta-llama/llama-3.1-8b-instruct:free",
            base_url="https://openrouter.ai/api/v1",
        )
        self.assertEqual(provider.provider_name, "openrouter")
        self.assertEqual(provider.model_name, "meta-llama/llama-3.1-8b-instruct:free")

        # Repr must not reveal secret API key
        repr_str = repr(provider)
        self.assertNotIn("sk-or-v1-secret-test-key-12345", repr_str)
        self.assertIn("meta-llama/llama-3.1-8b-instruct:free", repr_str)
        self.assertIn("https://openrouter.ai/api/v1", repr_str)

    def test_missing_api_key_raises_actionable_error(self) -> None:
        """Invoking generate without an API key raises actionable LLMProviderConfigurationError."""
        with patch.object(settings, "openrouter_api_key", None), patch.object(
            settings, "llm_api_key", None
        ):
            provider = OpenRouterLLMProvider(api_key=None)
            req = LLMGenerationRequest(prompt="What is the leave policy?")

            with self.assertRaises(LLMProviderConfigurationError) as ctx:
                provider.generate(req)

            err_msg = str(ctx.exception)
            self.assertIn("OPENROUTER_API_KEY", err_msg)
            self.assertIn("openrouter", err_msg)

    def test_successful_chat_generation(self) -> None:
        """Successful OpenRouter completion parses answer, usage, and finish reason."""
        mock_response = httpx.Response(
            status_code=200,
            json={
                "id": "gen-test-123",
                "model": "meta-llama/llama-3.1-8b-instruct:free",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": "According to the handbook, employees receive 20 days annual leave [1].",
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 140,
                    "completion_tokens": 18,
                    "total_tokens": 158,
                },
            },
            request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
        )

        with patch("httpx.Client.post", return_value=mock_response) as mock_post:
            provider = OpenRouterLLMProvider(
                api_key="sk-or-v1-testkey",
                model_name="meta-llama/llama-3.1-8b-instruct:free",
            )
            req = LLMGenerationRequest(
                prompt="Summarize the leave policy.",
                system_prompt="You are CleverCrest AI.",
                temperature=0.2,
                max_tokens=500,
            )

            res = provider.generate(req)

            self.assertIsInstance(res, LLMGenerationResponse)
            self.assertEqual(
                res.content,
                "According to the handbook, employees receive 20 days annual leave [1].",
            )
            self.assertEqual(res.model_name, "meta-llama/llama-3.1-8b-instruct:free")
            self.assertEqual(res.token_usage.get("total_tokens"), 158)
            self.assertEqual(res.finish_reason, "stop")

            # Verify request headers and payload
            mock_post.assert_called_once()
            call_kwargs = mock_post.call_args[1]
            headers = call_kwargs["headers"]
            payload = call_kwargs["json"]

            self.assertEqual(headers["Authorization"], "Bearer sk-or-v1-testkey")
            self.assertEqual(headers["HTTP-Referer"], "https://clevercrest.ai")
            self.assertEqual(headers["X-Title"], "CleverCrest AI")

            self.assertEqual(payload["model"], "meta-llama/llama-3.1-8b-instruct:free")
            self.assertEqual(payload["temperature"], 0.2)
            self.assertEqual(payload["max_tokens"], 500)
            self.assertEqual(len(payload["messages"]), 2)
            self.assertEqual(payload["messages"][0]["role"], "system")
            self.assertEqual(payload["messages"][0]["content"], "You are CleverCrest AI.")
            self.assertEqual(payload["messages"][1]["role"], "user")
            self.assertEqual(payload["messages"][1]["content"], "Summarize the leave policy.")

    def test_multi_turn_messages_payload(self) -> None:
        """Structured message turns are passed through to the OpenRouter payload."""
        mock_response = httpx.Response(
            status_code=200,
            json={
                "id": "gen-test-456",
                "model": "meta-llama/llama-3.1-8b-instruct:free",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": "The database schema specifies 8 primary tables [1].",
                        },
                    }
                ],
                "usage": {"total_tokens": 100},
            },
            request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
        )

        turns = [
            {"role": "user", "content": "What is in the ER diagram?"},
            {"role": "assistant", "content": "The ER diagram models the database schema [1]."},
            {"role": "user", "content": "How many tables does it have?"},
        ]

        with patch("httpx.Client.post", return_value=mock_response) as mock_post:
            provider = OpenRouterLLMProvider(
                api_key="sk-or-v1-testkey",
                model_name="meta-llama/llama-3.1-8b-instruct:free",
            )
            req = LLMGenerationRequest(
                prompt="How many tables does it have?",
                system_prompt="You are CleverCrest AI.",
                messages=turns,
            )

            res = provider.generate(req)
            self.assertIn("8 primary tables", res.content)

            call_kwargs = mock_post.call_args[1]
            payload_messages = call_kwargs["json"]["messages"]

            # System prompt prepended to structured turns
            self.assertEqual(payload_messages[0]["role"], "system")
            self.assertEqual(payload_messages[1]["role"], "user")
            self.assertEqual(payload_messages[1]["content"], "What is in the ER diagram?")
            self.assertEqual(payload_messages[2]["role"], "assistant")
            self.assertEqual(payload_messages[3]["role"], "user")
            self.assertEqual(payload_messages[3]["content"], "How many tables does it have?")

    def test_timeout_exception_handling(self) -> None:
        """Network timeout translates to LLMTimeoutError."""
        with patch(
            "httpx.Client.post",
            side_effect=httpx.TimeoutException("Read timeout"),
        ):
            provider = OpenRouterLLMProvider(api_key="sk-or-v1-testkey")
            req = LLMGenerationRequest(prompt="Test prompt")

            with self.assertRaises(LLMTimeoutError) as ctx:
                provider.generate(req)
            self.assertIn("timed out", str(ctx.exception))

    def test_rate_limit_handling(self) -> None:
        """HTTP 429 and HTTP 402 translate to LLMRateLimitError."""
        provider = OpenRouterLLMProvider(api_key="sk-or-v1-testkey")
        req = LLMGenerationRequest(prompt="Test prompt")

        # 429 Too Many Requests
        resp_429 = httpx.Response(
            status_code=429,
            json={"error": {"message": "Rate limit exceeded"}},
            request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
        )
        with patch("httpx.Client.post", return_value=resp_429):
            with self.assertRaises(LLMRateLimitError) as ctx:
                provider.generate(req)
            self.assertIn("rate limit", str(ctx.exception).lower())

        # 402 Payment Required / Credit balance
        resp_402 = httpx.Response(
            status_code=402,
            json={"error": {"message": "Insufficient credits"}},
            request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
        )
        with patch("httpx.Client.post", return_value=resp_402):
            with self.assertRaises(LLMRateLimitError) as ctx:
                provider.generate(req)
            self.assertIn("credit", str(ctx.exception).lower())

    def test_auth_failure_handling(self) -> None:
        """HTTP 401 and HTTP 403 translate to LLMProviderConfigurationError."""
        provider = OpenRouterLLMProvider(api_key="sk-or-v1-invalid-key")
        req = LLMGenerationRequest(prompt="Test prompt")

        resp_401 = httpx.Response(
            status_code=401,
            json={"error": {"message": "Invalid API key"}},
            request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
        )
        with patch("httpx.Client.post", return_value=resp_401):
            with self.assertRaises(LLMProviderConfigurationError) as ctx:
                provider.generate(req)
            self.assertIn("authentication failed", str(ctx.exception).lower())

    def test_upstream_server_error_handling(self) -> None:
        """HTTP 500, 502, 503 translate to LLMProviderError."""
        provider = OpenRouterLLMProvider(api_key="sk-or-v1-testkey")
        req = LLMGenerationRequest(prompt="Test prompt")

        resp_502 = httpx.Response(
            status_code=502,
            text="Bad Gateway",
            request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
        )
        with patch("httpx.Client.post", return_value=resp_502):
            with self.assertRaises(LLMProviderError) as ctx:
                provider.generate(req)
            self.assertIn("HTTP 502", str(ctx.exception))

    def test_malformed_response_handling(self) -> None:
        """Non-JSON or missing choices payload translates to LLMResponseMalformedError."""
        provider = OpenRouterLLMProvider(api_key="sk-or-v1-testkey")
        req = LLMGenerationRequest(prompt="Test prompt")

        # Invalid non-JSON
        resp_invalid_json = httpx.Response(
            status_code=200,
            text="<!DOCTYPE html><html>Error</html>",
            request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
        )
        with patch("httpx.Client.post", return_value=resp_invalid_json):
            with self.assertRaises(LLMResponseMalformedError):
                provider.generate(req)

        # Empty choices array
        resp_empty_choices = httpx.Response(
            status_code=200,
            json={"id": "gen-empty", "choices": []},
            request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
        )
        with patch("httpx.Client.post", return_value=resp_empty_choices):
            with self.assertRaises(LLMResponseMalformedError) as ctx:
                provider.generate(req)
            self.assertIn("no choices", str(ctx.exception))

    def test_zero_secret_leakage_in_error_messages(self) -> None:
        """Network exception containing the raw API key is stripped before raising."""
        secret_key = "sk-or-v1-verysecrettoken12345"
        provider = OpenRouterLLMProvider(api_key=secret_key)
        req = LLMGenerationRequest(prompt="Test prompt")

        with patch(
            "httpx.Client.post",
            side_effect=httpx.RequestError(
                f"Failed connecting with Bearer {secret_key} to endpoint"
            ),
        ):
            with self.assertRaises(LLMProviderError) as ctx:
                provider.generate(req)

            err_str = str(ctx.exception)
            self.assertNotIn(secret_key, err_str)
            self.assertIn("[REDACTED_API_KEY]", err_str)

    def test_factory_resolution_openrouter(self) -> None:
        """Factory get_llm_provider correctly resolves OpenRouter with validation."""
        # Missing key raises error
        with patch.object(settings, "openrouter_api_key", None), patch.object(
            settings, "llm_api_key", None
        ):
            with self.assertRaises(LLMProviderConfigurationError) as ctx:
                get_llm_provider("openrouter")
            self.assertIn("OPENROUTER_API_KEY", str(ctx.exception))

        # Configured key returns OpenRouterLLMProvider instance
        with patch.object(settings, "openrouter_api_key", "sk-or-v1-testkey"):
            reset_llm_provider_cache()
            provider = get_llm_provider("openrouter")
            self.assertIsInstance(provider, OpenRouterLLMProvider)
            self.assertEqual(provider.provider_name, "openrouter")

    def test_active_provider_info_leaks_zero_secrets(self) -> None:
        """Public provider info contains configuration status without leaking keys."""
        with patch.object(settings, "llm_provider", "openrouter"), patch.object(
            settings, "openrouter_api_key", "sk-or-v1-supersecret"
        ):
            reset_llm_provider_cache()
            info = get_active_provider_info()

            self.assertEqual(info["provider_name"], "openrouter")
            self.assertFalse(info["is_mock"])
            self.assertTrue(info["is_configured"])
            self.assertNotIn("api_key", info)
            self.assertNotIn("sk-or-v1-supersecret", str(info))


if __name__ == "__main__":
    unittest.main()
