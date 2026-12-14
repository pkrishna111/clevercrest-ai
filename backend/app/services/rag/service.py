"""RAG Service implementation for CleverCrest AI (Module 15).

Coordinates:
1. Permission-aware organizational knowledge retrieval (delegating to Module 14).
2. Untrusted reference document isolation and prompt injection defense.
3. Bounded context assembly with character/token budget limits.
4. Deterministic refusal and grounding when context is insufficient.
5. Upstream LLM provider abstraction with timeout and error protection.
6. Public response sanitization (strictly stripping internal chunk IDs, scores, and prompts).
"""

from datetime import datetime, timezone
import logging
import re
import time
from typing import Any
import uuid

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.ai_usage_event import AIOperationType, AIUsageStatus
from app.schemas.rag import (
    RAGQueryRequest,
    RAGQueryResponse,
    RAGSourceCitation,
)
from app.schemas.retrieval import KnowledgeRetrievalRequest
from app.services.ai_usage_service import (
    AIUsageContext,
    classify_error_code,
    record_ai_usage_event,
)
from app.services.rag.base import BaseLLMProvider, LLMGenerationRequest
from app.services.rag.exceptions import (
    LLMProviderConfigurationError,
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseMalformedError,
    LLMTimeoutError,
)
from app.services.rag.factory import get_llm_provider
from app.services.rag.prompt_builder import PromptBuilder
from app.services.retrieval_service import RetrievalService

logger = logging.getLogger(__name__)

INSUFFICIENT_KNOWLEDGE_MESSAGE = (
    "Based on the available organizational knowledge, I do not have enough information to answer this question."
)

CANONICAL_GENERAL_DISCLAIMER = (
    "General answer — this information is not sourced from your organization's uploaded documents."
)

GENERAL_DISCLAIMER_REGEX = re.compile(
    r"^\s*[*#_>\s]*general\s+answer\s*(?:—|–|-|:)\s*this\s+information\s+is\s+not\s+sourced\s+from\s+your\s+organization['’]s\s+uploaded\s+documents\.?[*#_>\s]*",
    re.IGNORECASE,
)


class RAGService:
    """Domain service for permission-aware grounded question answering."""

    def __init__(
        self,
        retrieval_service: RetrievalService | None = None,
        llm_provider: BaseLLMProvider | None = None,
        prompt_builder: PromptBuilder | None = None,
    ) -> None:
        self.retrieval_service = retrieval_service or RetrievalService()
        self._llm_provider = llm_provider
        self.prompt_builder = prompt_builder or PromptBuilder(
            max_context_chars=settings.rag_max_context_chars
        )

    @property
    def llm_provider(self) -> BaseLLMProvider:
        """Resolve LLM provider on demand to prevent startup crashes when unconfigured."""
        if self._llm_provider is None:
            self._llm_provider = get_llm_provider()
        return self._llm_provider

    def _get_model_name(self) -> str:
        """Safely resolve model name for telemetry and responses."""
        if self._llm_provider is not None:
            return self._llm_provider.model_name
        try:
            return self.llm_provider.model_name
        except Exception:
            if settings.llm_provider == "groq":
                return settings.groq_model_name or settings.llm_model_name or "llama-3.3-70b-versatile"
            return (
                settings.openrouter_model_name
                or settings.llm_model_name
                or "meta-llama/llama-3.1-8b-instruct:free"
            )

    def _resolve_provider_name(self) -> str:
        provider_label = getattr(self.llm_provider, "provider_name", None)
        if isinstance(provider_label, str) and provider_label.strip():
            return provider_label.strip().lower()
        configured = getattr(settings, "llm_provider", None)
        if isinstance(configured, str) and configured.strip():
            return configured.strip().lower()
        return "unknown"

    def _build_llm_telemetry(
        self,
        *,
        operation_type: str,
        llm_res: Any,
        llm_elapsed_ms: int,
    ) -> dict[str, Any]:
        res_provider = getattr(llm_res, "provider_name", None)
        provider = (
            res_provider.strip().lower()
            if isinstance(res_provider, str) and res_provider.strip()
            else self._resolve_provider_name()
        )
        res_model = getattr(llm_res, "model_name", None)
        model_name = (
            res_model.strip()
            if isinstance(res_model, str) and res_model.strip()
            else self._get_model_name()
        )
        res_req_id = getattr(llm_res, "provider_request_id", None)
        provider_request_id = (
            res_req_id.strip()
            if isinstance(res_req_id, str) and res_req_id.strip()
            else None
        )
        raw_usage = getattr(llm_res, "token_usage", None)
        token_usage = raw_usage if isinstance(raw_usage, dict) else None
        res_latency = getattr(llm_res, "latency_ms", None)
        latency_ms = (
            res_latency
            if isinstance(res_latency, int) and not isinstance(res_latency, bool)
            else max(0, int(llm_elapsed_ms))
        )
        return {
            "operation_type": operation_type,
            "provider": provider,
            "model_name": model_name,
            "provider_request_id": provider_request_id,
            "token_usage": token_usage,
            "latency_ms": latency_ms,
        }

    def _record_usage_attempt(
        self,
        *,
        db: Session | None,
        organization_id: uuid.UUID,
        user_id: uuid.UUID | None,
        operation_type: str,
        status_value: str,
        provider: str,
        model_name: str,
        provider_request_id: str | None = None,
        error_code: str | None = None,
        token_usage: dict[str, Any] | None = None,
        latency_ms: int | None = None,
        usage_context: AIUsageContext | None = None,
    ) -> None:
        record_ai_usage_event(
            caller_db=db,
            organization_id=organization_id,
            user_id=user_id,
            operation_type=operation_type,
            status_value=status_value,
            provider=provider,
            model_name=model_name,
            provider_request_id=provider_request_id,
            error_code=error_code,
            token_usage=token_usage,
            latency_ms=latency_ms,
            conversation_id=usage_context.conversation_id if usage_context else None,
            message_id=usage_context.message_id if usage_context else None,
            idempotency_key=usage_context.idempotency_key if usage_context else None,
        )

    def answer_question(
        self,
        db: Session,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        request: RAGQueryRequest,
        conversation_history: list[dict[str, str]] | None = None,
        usage_context: AIUsageContext | None = None,
    ) -> RAGQueryResponse:
        """Answer a user question grounded in authorized organizational knowledge.

        Pipeline:
        1. Pre-Retrieval Authorization & Tenancy:
           - Delegates to Module 14 RetrievalService which verifies:
             * Active user membership in organization_id.
             * 'documents.view' RBAC permission.
             * Collection and document tenancy boundaries.
             * Active published documents and approved active knowledge versions.
        2. Sufficiency Check:
           - If zero relevant chunks match, returns refusal immediately without LLM invocation.
        3. Bounded Context Assembly:
           - Combines matching passages up to configured character/token budget.
        4. Prompt Construction & Injection Defense:
           - Structures prompt with explicit <reference_documents> untrusted tags.
           - Incorporates bounded conversation history for follow-up grounding.
        5. LLM Synthesis:
           - Calls configured provider (OpenRouter or mock) with timeout and error protection.
        6. Citation Attribution & Public Sanitization:
           - Maps utilized sources into public RAGSourceCitation models.
           - Strips internal chunk IDs, scores, and raw prompts.
        """
        start_time = time.perf_counter()

        # 1. Retrieve authorized knowledge chunks (Module 14)
        retrieval_req = KnowledgeRetrievalRequest(
            query=request.question,
            collection_id=request.collection_id,
            document_id=request.document_id,
            top_k=request.top_k,
            min_score=request.min_score,
        )

        retrieval_response = self.retrieval_service.retrieve_knowledge(
            db=db,
            organization_id=organization_id,
            user_id=user_id,
            request=retrieval_req,
        )

        effective_usage = (
            usage_context
            if usage_context is not None
            else AIUsageContext(operation_type=AIOperationType.RAG_QUERY)
        )

        # 2. Check context sufficiency
        if not retrieval_response.hits or retrieval_response.total_hits == 0:
            if request.allow_general_knowledge:
                return self._generate_general_knowledge_answer(
                    request=request,
                    conversation_history=conversation_history,
                    start_time=start_time,
                    organization_id=organization_id,
                    db=db,
                    user_id=user_id,
                    usage_context=effective_usage,
                )
            elapsed_ms = (time.perf_counter() - start_time) * 1000.0
            return RAGQueryResponse(
                question=request.question,
                answer=INSUFFICIENT_KNOWLEDGE_MESSAGE,
                sources=[],
                total_sources=0,
                model_name=self._get_model_name(),
                execution_time_ms=round(elapsed_ms, 2),
                context_utilized=False,
                response_mode="insufficient_knowledge",
            )

        # 3. Assemble bounded context
        context_str, utilized_hits = self.prompt_builder.assemble_context(
            retrieval_response.hits
        )

        if not utilized_hits:
            if request.allow_general_knowledge:
                return self._generate_general_knowledge_answer(
                    request=request,
                    conversation_history=conversation_history,
                    start_time=start_time,
                    organization_id=organization_id,
                )
            elapsed_ms = (time.perf_counter() - start_time) * 1000.0
            return RAGQueryResponse(
                question=request.question,
                answer=INSUFFICIENT_KNOWLEDGE_MESSAGE,
                sources=[],
                total_sources=0,
                model_name=self._get_model_name(),
                execution_time_ms=round(elapsed_ms, 2),
                context_utilized=False,
                response_mode="insufficient_knowledge",
            )

        # 4. Construct prompts and messages
        system_prompt = self.prompt_builder.build_system_prompt()
        effective_history = conversation_history or request.conversation_history
        user_prompt = self.prompt_builder.build_user_prompt(
            request.question,
            context_str,
            conversation_history=effective_history,
        )

        messages: list[dict[str, str]] = [
            {"role": "system", "content": system_prompt}
        ]
        if effective_history:
            for turn in effective_history[-6:]:
                role = turn.get("role")
                content = turn.get("content", "")
                if role in ("user", "assistant") and content:
                    messages.append({"role": role, "content": content[:1000]})
        messages.append({"role": "user", "content": user_prompt})

        # 5. Execute LLM generation with failure handling
        max_output_tokens = getattr(settings, "llm_max_output_tokens", 2048)
        llm_req = LLMGenerationRequest(
            prompt=user_prompt,
            system_prompt=system_prompt,
            messages=messages,
            max_tokens=max_output_tokens,
            temperature=settings.llm_temperature,
        )

        llm_start = time.perf_counter()
        try:
            llm_res = self.llm_provider.generate(llm_req)
            llm_elapsed_ms = max(0, int((time.perf_counter() - llm_start) * 1000))
            generated_answer = llm_res.content.strip()
            finish_reason = getattr(llm_res, "finish_reason", "stop")
            if finish_reason == "length":
                logger.warning("LLM response reached max output token limit for org %s", organization_id)
                if not generated_answer.endswith("..."):
                    generated_answer += "\n\n*(Note: This response reached the maximum output length limit.)*"
        except LLMProviderConfigurationError as exc:
            self._record_usage_attempt(
                db=db,
                organization_id=organization_id,
                user_id=user_id,
                operation_type=effective_usage.operation_type,
                status_value=AIUsageStatus.FAILED,
                provider=self._resolve_provider_name(),
                model_name=self._get_model_name(),
                error_code=classify_error_code(exc),
                latency_ms=max(0, int((time.perf_counter() - llm_start) * 1000)),
                usage_context=effective_usage,
            )
            logger.error("LLM provider misconfigured for org %s: %s", organization_id, exc)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc) if settings.debug else "AI generation service is not properly configured.",
            ) from exc
        except LLMTimeoutError as exc:
            self._record_usage_attempt(
                db=db,
                organization_id=organization_id,
                user_id=user_id,
                operation_type=effective_usage.operation_type,
                status_value=AIUsageStatus.FAILED,
                provider=self._resolve_provider_name(),
                model_name=self._get_model_name(),
                error_code=classify_error_code(exc),
                latency_ms=max(0, int((time.perf_counter() - llm_start) * 1000)),
                usage_context=effective_usage,
            )
            logger.error("LLM generation timed out for org %s: %s", organization_id, exc)
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="AI service timed out while generating response. Please try again.",
            ) from exc
        except LLMRateLimitError as exc:
            self._record_usage_attempt(
                db=db,
                organization_id=organization_id,
                user_id=user_id,
                operation_type=effective_usage.operation_type,
                status_value=AIUsageStatus.FAILED,
                provider=self._resolve_provider_name(),
                model_name=self._get_model_name(),
                error_code=classify_error_code(exc),
                latency_ms=max(0, int((time.perf_counter() - llm_start) * 1000)),
                usage_context=effective_usage,
            )
            logger.error("LLM rate limit reached for org %s: %s", organization_id, exc)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="AI service request limit exceeded. Please retry in a few moments.",
            ) from exc
        except (LLMProviderError, LLMResponseMalformedError) as exc:
            self._record_usage_attempt(
                db=db,
                organization_id=organization_id,
                user_id=user_id,
                operation_type=effective_usage.operation_type,
                status_value=AIUsageStatus.FAILED,
                provider=self._resolve_provider_name(),
                model_name=self._get_model_name(),
                error_code=classify_error_code(exc),
                latency_ms=max(0, int((time.perf_counter() - llm_start) * 1000)),
                usage_context=effective_usage,
            )
            logger.error("LLM provider error for org %s: %s", organization_id, exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="AI generation service temporarily unavailable.",
            ) from exc
        except Exception as exc:
            self._record_usage_attempt(
                db=db,
                organization_id=organization_id,
                user_id=user_id,
                operation_type=effective_usage.operation_type,
                status_value=AIUsageStatus.FAILED,
                provider=self._resolve_provider_name(),
                model_name=self._get_model_name(),
                error_code=classify_error_code(exc),
                latency_ms=max(0, int((time.perf_counter() - llm_start) * 1000)),
                usage_context=effective_usage,
            )
            logger.error("Unexpected error in RAG generation for org %s: %s", organization_id, exc, exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Internal error generating AI answer.",
            ) from exc

        # 6. Map source citations and determine response mode
        is_refusal = (
            INSUFFICIENT_KNOWLEDGE_MESSAGE.lower() in generated_answer.lower()
            or generated_answer.strip().startswith(INSUFFICIENT_KNOWLEDGE_MESSAGE)
        )
        is_general_knowledge = bool(GENERAL_DISCLAIMER_REGEX.match(generated_answer))

        sources: list[RAGSourceCitation] = []

        if is_refusal:
            response_mode = "insufficient_knowledge"
            context_utilized = False
        elif is_general_knowledge:
            response_mode = "general_knowledge"
            context_utilized = False
            # Normalize disclaimer formatting for clean client presentation
            match = GENERAL_DISCLAIMER_REGEX.match(generated_answer)
            if match:
                remainder = generated_answer[match.end():].lstrip()
                generated_answer = (
                    f"{CANONICAL_GENERAL_DISCLAIMER}\n\n{remainder}"
                    if remainder
                    else CANONICAL_GENERAL_DISCLAIMER
                )
        else:
            # Parse explicit bracket citations from the model output, e.g. [1], [2] or [Reference 1]
            raw_indices = re.findall(r"\[(?:Reference\s+)?(\d+)\]", generated_answer)
            valid_indices: list[int] = []
            seen_indices: set[int] = set()

            for m in raw_indices:
                idx = int(m)
                # Strictly validate that index is within actual 1-based bounds of supplied context references
                if 1 <= idx <= len(utilized_hits) and idx not in seen_indices:
                    valid_indices.append(idx)
                    seen_indices.add(idx)

            # Map valid references to their corresponding retrieved chunks
            hits_to_attribute = [utilized_hits[idx - 1] for idx in valid_indices]

            # CRITICAL: An uncited chunk is NOT an attributed source.
            # Do NOT fall back to list(utilized_hits) if model omitted citations or provided invalid citations.

            seen_keys: set[tuple[uuid.UUID, uuid.UUID, int | None]] = set()
            for h in hits_to_attribute:
                page_num = None
                if h.provenance and isinstance(h.provenance, dict):
                    page_num = h.provenance.get("page_start") or h.provenance.get("page_number")

                key = (h.document_id, h.document_version_id, page_num)
                if key in seen_keys:
                    continue
                seen_keys.add(key)

                snippet_text = h.content.strip()
                if len(snippet_text) > 300:
                    snippet_text = snippet_text[:297] + "..."

                sources.append(
                    RAGSourceCitation(
                        document_id=h.document_id,
                        document_name=h.document_name,
                        document_version_id=h.document_version_id,
                        version_number=h.version_number,
                        collection_id=h.collection_id,
                        collection_name=h.collection_name,
                        page_number=page_num,
                        snippet=snippet_text,
                    )
                )

            # Determine response mode: partial vs grounded vs uncited
            has_embedded_disclaimer = bool(GENERAL_DISCLAIMER_REGEX.search(generated_answer))
            has_partial_indicator = bool(
                re.search(
                    r"\b(partially|partial\s+answer|partially\s+addressed|general\s+context)\b",
                    generated_answer,
                    re.IGNORECASE,
                )
            )

            if (has_embedded_disclaimer or has_partial_indicator) and sources:
                response_mode = "partial"
                context_utilized = True
            elif sources:
                response_mode = "grounded"
                context_utilized = True
            else:
                # Model produced grounded answer from retrieved context but omitted explicit citation markers
                response_mode = "grounded"
                context_utilized = True

        resolved_operation = effective_usage.operation_type
        if resolved_operation in (
            AIOperationType.CHAT_GROUNDED,
            AIOperationType.CHAT_GENERAL_KNOWLEDGE,
        ):
            resolved_operation = (
                AIOperationType.CHAT_GENERAL_KNOWLEDGE
                if response_mode == "general_knowledge"
                else AIOperationType.CHAT_GROUNDED
            )

        telemetry = self._build_llm_telemetry(
            operation_type=resolved_operation,
            llm_res=llm_res,
            llm_elapsed_ms=llm_elapsed_ms,
        )
        if effective_usage.defer_success_recording:
            effective_usage.captured_telemetry = telemetry
        else:
            self._record_usage_attempt(
                db=db,
                organization_id=organization_id,
                user_id=user_id,
                operation_type=resolved_operation,
                status_value=AIUsageStatus.SUCCESS,
                provider=telemetry["provider"],
                model_name=telemetry["model_name"],
                provider_request_id=telemetry["provider_request_id"],
                token_usage=telemetry["token_usage"],
                latency_ms=telemetry["latency_ms"],
                usage_context=effective_usage,
            )

        elapsed_ms = (time.perf_counter() - start_time) * 1000.0

        return RAGQueryResponse(
            question=request.question,
            answer=generated_answer,
            sources=sources,
            total_sources=len(sources),
            model_name=self._get_model_name(),
            execution_time_ms=round(elapsed_ms, 2),
            context_utilized=context_utilized,
            response_mode=response_mode,
        )

    def _generate_general_knowledge_answer(
        self,
        request: RAGQueryRequest,
        conversation_history: list[dict[str, str]] | None,
        start_time: float,
        organization_id: uuid.UUID,
        db: Session | None = None,
        user_id: uuid.UUID | None = None,
        usage_context: AIUsageContext | None = None,
    ) -> RAGQueryResponse:
        """Generate an Option C general knowledge fallback answer when no relevant organizational documents exist."""
        system_prompt = self.prompt_builder.build_general_knowledge_system_prompt()
        effective_history = conversation_history or request.conversation_history
        user_prompt = self.prompt_builder.build_general_knowledge_user_prompt(
            request.question,
            conversation_history=effective_history,
        )

        messages: list[dict[str, str]] = [
            {"role": "system", "content": system_prompt}
        ]
        if effective_history:
            for turn in effective_history[-6:]:
                role = turn.get("role")
                content = turn.get("content", "")
                if role in ("user", "assistant") and content:
                    messages.append({"role": role, "content": content[:1000]})
        messages.append({"role": "user", "content": user_prompt})

        max_output_tokens = getattr(settings, "llm_max_output_tokens", 2048)
        llm_req = LLMGenerationRequest(
            prompt=user_prompt,
            system_prompt=system_prompt,
            messages=messages,
            max_tokens=max_output_tokens,
            temperature=settings.llm_temperature,
        )

        resolved_operation = AIOperationType.RAG_QUERY
        if usage_context is not None:
            if usage_context.operation_type in (
                AIOperationType.CHAT_GROUNDED,
                AIOperationType.CHAT_GENERAL_KNOWLEDGE,
            ):
                resolved_operation = AIOperationType.CHAT_GENERAL_KNOWLEDGE
            else:
                resolved_operation = usage_context.operation_type

        llm_start = time.perf_counter()
        try:
            llm_res = self.llm_provider.generate(llm_req)
            llm_elapsed_ms = max(0, int((time.perf_counter() - llm_start) * 1000))
            generated_answer = llm_res.content.strip()
            finish_reason = getattr(llm_res, "finish_reason", "stop")
            if finish_reason == "length":
                logger.warning("LLM response reached max output token limit for org %s", organization_id)
                if not generated_answer.endswith("..."):
                    generated_answer += "\n\n*(Note: This response reached the maximum output length limit.)*"
        except LLMProviderConfigurationError as exc:
            if db is not None:
                self._record_usage_attempt(
                    db=db,
                    organization_id=organization_id,
                    user_id=user_id,
                    operation_type=resolved_operation,
                    status_value=AIUsageStatus.FAILED,
                    provider=self._resolve_provider_name(),
                    model_name=self._get_model_name(),
                    error_code=classify_error_code(exc),
                    latency_ms=max(0, int((time.perf_counter() - llm_start) * 1000)),
                    usage_context=usage_context,
                )
            logger.error("LLM provider misconfigured for org %s: %s", organization_id, exc)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc) if settings.debug else "AI generation service is not properly configured.",
            ) from exc
        except LLMTimeoutError as exc:
            if db is not None:
                self._record_usage_attempt(
                    db=db,
                    organization_id=organization_id,
                    user_id=user_id,
                    operation_type=resolved_operation,
                    status_value=AIUsageStatus.FAILED,
                    provider=self._resolve_provider_name(),
                    model_name=self._get_model_name(),
                    error_code=classify_error_code(exc),
                    latency_ms=max(0, int((time.perf_counter() - llm_start) * 1000)),
                    usage_context=usage_context,
                )
            logger.error("LLM generation timed out for org %s: %s", organization_id, exc)
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="AI service timed out while generating response. Please try again.",
            ) from exc
        except LLMRateLimitError as exc:
            if db is not None:
                self._record_usage_attempt(
                    db=db,
                    organization_id=organization_id,
                    user_id=user_id,
                    operation_type=resolved_operation,
                    status_value=AIUsageStatus.FAILED,
                    provider=self._resolve_provider_name(),
                    model_name=self._get_model_name(),
                    error_code=classify_error_code(exc),
                    latency_ms=max(0, int((time.perf_counter() - llm_start) * 1000)),
                    usage_context=usage_context,
                )
            logger.error("LLM rate limit reached for org %s: %s", organization_id, exc)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="AI service request limit exceeded. Please retry in a few moments.",
            ) from exc
        except (LLMProviderError, LLMResponseMalformedError) as exc:
            if db is not None:
                self._record_usage_attempt(
                    db=db,
                    organization_id=organization_id,
                    user_id=user_id,
                    operation_type=resolved_operation,
                    status_value=AIUsageStatus.FAILED,
                    provider=self._resolve_provider_name(),
                    model_name=self._get_model_name(),
                    error_code=classify_error_code(exc),
                    latency_ms=max(0, int((time.perf_counter() - llm_start) * 1000)),
                    usage_context=usage_context,
                )
            logger.error("LLM provider error for org %s: %s", organization_id, exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="AI generation service temporarily unavailable.",
            ) from exc
        except Exception as exc:
            if db is not None:
                self._record_usage_attempt(
                    db=db,
                    organization_id=organization_id,
                    user_id=user_id,
                    operation_type=resolved_operation,
                    status_value=AIUsageStatus.FAILED,
                    provider=self._resolve_provider_name(),
                    model_name=self._get_model_name(),
                    error_code=classify_error_code(exc),
                    latency_ms=max(0, int((time.perf_counter() - llm_start) * 1000)),
                    usage_context=usage_context,
                )
            logger.error("Unexpected error in general knowledge generation for org %s: %s", organization_id, exc, exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Internal error generating AI answer.",
            ) from exc

        is_refusal = (
            INSUFFICIENT_KNOWLEDGE_MESSAGE.lower() in generated_answer.lower()
            or generated_answer.strip().startswith(INSUFFICIENT_KNOWLEDGE_MESSAGE)
        )
        if not is_refusal:
            match = GENERAL_DISCLAIMER_REGEX.match(generated_answer)
            if match:
                remainder = generated_answer[match.end():].lstrip()
                generated_answer = (
                    f"{CANONICAL_GENERAL_DISCLAIMER}\n\n{remainder}"
                    if remainder
                    else CANONICAL_GENERAL_DISCLAIMER
                )
            else:
                generated_answer = f"{CANONICAL_GENERAL_DISCLAIMER}\n\n{generated_answer}"

        telemetry = self._build_llm_telemetry(
            operation_type=resolved_operation,
            llm_res=llm_res,
            llm_elapsed_ms=llm_elapsed_ms,
        )
        if usage_context is not None and usage_context.defer_success_recording:
            usage_context.captured_telemetry = telemetry
        elif db is not None:
            self._record_usage_attempt(
                db=db,
                organization_id=organization_id,
                user_id=user_id,
                operation_type=resolved_operation,
                status_value=AIUsageStatus.SUCCESS,
                provider=telemetry["provider"],
                model_name=telemetry["model_name"],
                provider_request_id=telemetry["provider_request_id"],
                token_usage=telemetry["token_usage"],
                latency_ms=telemetry["latency_ms"],
                usage_context=usage_context,
            )

        elapsed_ms = (time.perf_counter() - start_time) * 1000.0

        return RAGQueryResponse(
            question=request.question,
            answer=generated_answer,
            sources=[],
            total_sources=0,
            model_name=self._get_model_name(),
            execution_time_ms=round(elapsed_ms, 2),
            context_utilized=False,
            response_mode="insufficient_knowledge" if is_refusal else "general_knowledge",
        )
