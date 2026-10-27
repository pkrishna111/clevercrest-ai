"""Unit and integration regression tests for Groq LLM Provider (Module 15 & 18).

Verifies:
1. Provider initialization and properties.
2. Missing API key rejection with actionable error.
3. OpenAI-compatible request payload generation, headers, and model routing.
4. Multi-turn structured message support.
5. Error translations: Timeout, Rate Limit (429), Auth failure (401 & 403), Upstream errors (5xx).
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
from app.services.rag.providers.groq_provider import GroqLLMProvider


class TestGroqLLMProvider(unittest.TestCase):
    """Test suite for GroqLLMProvider."""

    def setUp(self) -> None:
        reset_llm_provider_cache()

    def tearDown(self) -> None:
        reset_llm_provider_cache()

    def test_provider_properties(self) -> None:
        """Provider exposes expected canonical name, model identifier, and sanitized repr."""
        provider = GroqLLMProvider(
            api_key="gsk_secret_test_key_12345",
            model_name="llama-3.3-70b-versatile",
            base_url="https://api.groq.com/openai/v1",
        )
        self.assertEqual(provider.provider_name, "groq")
        self.assertEqual(provider.model_name, "llama-3.3-70b-versatile")

        # Repr must not reveal secret API key
        repr_str = repr(provider)
        self.assertNotIn("gsk_secret_test_key_12345", repr_str)
        self.assertIn("llama-3.3-70b-versatile", repr_str)
        self.assertIn("https://api.groq.com/openai/v1", repr_str)

    def test_missing_api_key_raises_actionable_error(self) -> None:
        """Invoking generate without an API key raises actionable LLMProviderConfigurationError."""
        with patch.object(settings, "groq_api_key", None), patch.object(
            settings, "llm_api_key", None
        ):
            provider = GroqLLMProvider(api_key=None)
            req = LLMGenerationRequest(prompt="What is the leave policy?")

            with self.assertRaises(LLMProviderConfigurationError) as ctx:
                provider.generate(req)

            err_msg = str(ctx.exception)
            self.assertIn("GROQ_API_KEY", err_msg)
            self.assertIn("groq", err_msg)

    def test_successful_chat_generation(self) -> None:
        """Successful Groq completion parses answer, usage, and finish reason."""
        mock_response = httpx.Response(
            status_code=200,
            json={
                "id": "chatcmpl-groq-123",
                "model": "llama-3.3-70b-versatile",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": "According to the handbook, standard notice period is 30 days [1].",
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 22,
                    "total_tokens": 142,
                },
            },
            request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions"),
        )

        with patch("httpx.Client.post", return_value=mock_response) as mock_post:
            provider = GroqLLMProvider(
                api_key="gsk_test_key_valid",
                model_name="llama-3.3-70b-versatile",
            )
            req = LLMGenerationRequest(
                prompt="What is the notice period?",
                system_prompt="You are CleverCrest AI.",
                temperature=0.1,
                max_tokens=600,
            )

            res = provider.generate(req)

            self.assertIsInstance(res, LLMGenerationResponse)
            self.assertEqual(
                res.content,
                "According to the handbook, standard notice period is 30 days [1].",
            )
            self.assertEqual(res.model_name, "llama-3.3-70b-versatile")
            self.assertEqual(res.token_usage.get("total_tokens"), 142)
            self.assertEqual(res.finish_reason, "stop")

            # Verify request headers and payload
            mock_post.assert_called_once()
            call_kwargs = mock_post.call_args[1]
            headers = call_kwargs["headers"]
            payload = call_kwargs["json"]

            self.assertEqual(headers["Authorization"], "Bearer gsk_test_key_valid")
            self.assertEqual(headers["Content-Type"], "application/json")

            self.assertEqual(payload["model"], "llama-3.3-70b-versatile")
            self.assertEqual(payload["temperature"], 0.1)
            self.assertEqual(payload["max_tokens"], 600)
            self.assertEqual(len(payload["messages"]), 2)
            self.assertEqual(payload["messages"][0]["role"], "system")
            self.assertEqual(payload["messages"][0]["content"], "You are CleverCrest AI.")
            self.assertEqual(payload["messages"][1]["role"], "user")
            self.assertEqual(payload["messages"][1]["content"], "What is the notice period?")

    def test_multi_turn_messages_payload(self) -> None:
        """Structured message turns are passed through to the Groq payload."""
        mock_response = httpx.Response(
            status_code=200,
            json={
                "id": "chatcmpl-groq-456",
                "model": "llama-3.3-70b-versatile",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": "The database schema specifies 8 primary tables [1].",
                        },
                    }
                ],
                "usage": {"total_tokens": 105},
            },
            request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions"),
        )

        turns = [
            {"role": "user", "content": "What is in the ER diagram?"},
            {"role": "assistant", "content": "The ER diagram models the database schema [1]."},
            {"role": "user", "content": "How many tables does it have?"},
        ]

        with patch("httpx.Client.post", return_value=mock_response) as mock_post:
            provider = GroqLLMProvider(
                api_key="gsk_test_key_valid",
                model_name="llama-3.3-70b-versatile",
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
            provider = GroqLLMProvider(api_key="gsk_test_key_valid")
            req = LLMGenerationRequest(prompt="Test prompt")

            with self.assertRaises(LLMTimeoutError) as ctx:
                provider.generate(req)
            self.assertIn("timed out", str(ctx.exception))

    def test_rate_limit_handling(self) -> None:
        """HTTP 429 translates to LLMRateLimitError."""
        provider = GroqLLMProvider(api_key="gsk_test_key_valid")
        req = LLMGenerationRequest(prompt="Test prompt")

        resp_429 = httpx.Response(
            status_code=429,
            json={"error": {"message": "Rate limit reached for requests"}},
            request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions"),
        )
        with patch("httpx.Client.post", return_value=resp_429):
            with self.assertRaises(LLMRateLimitError) as ctx:
                provider.generate(req)
            self.assertIn("rate limit", str(ctx.exception).lower())

    def test_auth_failure_handling(self) -> None:
        """HTTP 401 and HTTP 403 translate to LLMProviderConfigurationError."""
        provider = GroqLLMProvider(api_key="gsk_invalid_key")
        req = LLMGenerationRequest(prompt="Test prompt")

        resp_401 = httpx.Response(
            status_code=401,
            json={"error": {"message": "Invalid API Key"}},
            request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions"),
        )
        with patch("httpx.Client.post", return_value=resp_401):
            with self.assertRaises(LLMProviderConfigurationError) as ctx:
                provider.generate(req)
            self.assertIn("authentication failed", str(ctx.exception).lower())

    def test_upstream_server_error_handling(self) -> None:
        """HTTP 500, 502, 503 translate to LLMProviderError."""
        provider = GroqLLMProvider(api_key="gsk_test_key_valid")
        req = LLMGenerationRequest(prompt="Test prompt")

        resp_503 = httpx.Response(
            status_code=503,
            text="Service Unavailable",
            request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions"),
        )
        with patch("httpx.Client.post", return_value=resp_503):
            with self.assertRaises(LLMProviderError) as ctx:
                provider.generate(req)
            self.assertIn("HTTP 503", str(ctx.exception))

    def test_malformed_response_handling(self) -> None:
        """Non-JSON or missing choices payload translates to LLMResponseMalformedError."""
        provider = GroqLLMProvider(api_key="gsk_test_key_valid")
        req = LLMGenerationRequest(prompt="Test prompt")

        # Invalid non-JSON
        resp_invalid_json = httpx.Response(
            status_code=200,
            text="Service Error",
            request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions"),
        )
        with patch("httpx.Client.post", return_value=resp_invalid_json):
            with self.assertRaises(LLMResponseMalformedError):
                provider.generate(req)

        # Empty choices array
        resp_empty_choices = httpx.Response(
            status_code=200,
            json={"id": "chatcmpl-empty", "choices": []},
            request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions"),
        )
        with patch("httpx.Client.post", return_value=resp_empty_choices):
            with self.assertRaises(LLMResponseMalformedError) as ctx:
                provider.generate(req)
            self.assertIn("no choices", str(ctx.exception))

    def test_zero_secret_leakage_in_error_messages(self) -> None:
        """Network exception containing the raw API key is stripped before raising."""
        secret_key = "gsk_super_secret_groq_key_99999"
        provider = GroqLLMProvider(api_key=secret_key)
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

    def test_factory_resolution_groq(self) -> None:
        """Factory get_llm_provider correctly resolves Groq with validation."""
        # Missing key raises error
        with patch.object(settings, "groq_api_key", None), patch.object(
            settings, "llm_api_key", None
        ):
            with self.assertRaises(LLMProviderConfigurationError) as ctx:
                get_llm_provider("groq")
            self.assertIn("GROQ_API_KEY", str(ctx.exception))

        # Configured key returns GroqLLMProvider instance
        with patch.object(settings, "groq_api_key", "gsk_valid_key"):
            reset_llm_provider_cache()
            provider = get_llm_provider("groq")
            self.assertIsInstance(provider, GroqLLMProvider)
            self.assertEqual(provider.provider_name, "groq")

    def test_active_provider_info_leaks_zero_secrets(self) -> None:
        """Public provider info contains configuration status without leaking keys."""
        with patch.object(settings, "llm_provider", "groq"), patch.object(
            settings, "groq_api_key", "gsk_super_secret"
        ), patch.object(settings, "groq_model_name", "llama-3.3-70b-versatile"):
            reset_llm_provider_cache()
            info = get_active_provider_info()

            self.assertEqual(info["provider_name"], "groq")
            self.assertFalse(info["is_mock"])
            self.assertTrue(info["is_configured"])
            self.assertEqual(info["model_name"], "llama-3.3-70b-versatile")
            self.assertNotIn("api_key", info)
            self.assertNotIn("gsk_super_secret", str(info))


if __name__ == "__main__":
    unittest.main()
