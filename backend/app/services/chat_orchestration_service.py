"""Chat Orchestration Service for CleverCrest AI (Module 18: AI Chat).

Orchestrates full-turn conversational RAG interactions:
1. Validates caller authentication, organization tenancy, and private conversation ownership.
2. Enforces active organization membership and 'documents.view' permission.
3. Enforces scope filter authorization (collection_id, document_id) before persistence.
4. Manages turn idempotency and concurrency via ChatTurnIdempotency records.
5. Persists the incoming user message turn first (preserving user input even if generation fails).
6. Invokes the permission-aware Knowledge Retrieval Engine (Module 14) and Grounded RAG Service (Module 15).
7. Persists the synthesized assistant answer along with verified, public source citations.
8. Returns a structured, sanitized response containing both persisted turns and citation metadata.
"""

from datetime import datetime, timezone
import hashlib
import logging
import re
import time
from typing import Any
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.ai_usage_event import AIOperationType, AIUsageStatus

from app.models.chat_turn import ChatTurnIdempotency, ChatTurnStatus
from app.models.collection import Collection, CollectionStatus
from app.models.conversation import (
    Conversation,
    DEFAULT_CONVERSATION_TITLE,
    MAX_CONVERSATION_TITLE_LENGTH,
)
from app.models.document import Document, DocumentStatus
from app.models.message import Message
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipStatus,
)
from app.models.permission import Permission
from app.models.role_permission import RolePermission
from app.schemas.chat import ChatMessageRequest, ChatMessageResponse
from app.schemas.message import MessageCreate, MessageResponse
from app.schemas.rag import RAGQueryRequest, RAGSourceCitation
from app.services.ai_usage_service import (
    AIUsageContext,
    classify_error_code,
    record_ai_usage_event,
)
from app.services.conversation_service import ConversationService
from app.services.message_service import MessageService
from app.services.rag.base import LLMGenerationRequest
from app.services.rag.service import RAGService

logger = logging.getLogger(__name__)


class ChatOrchestrationService:
    """Coordinates conversational AI turns, ensuring strict authorization, persistence, and grounding."""

    def __init__(
        self,
        db: Session,
        rag_service: RAGService | None = None,
        message_service: MessageService | None = None,
        conversation_service: ConversationService | None = None,
    ) -> None:
        self.db = db
        self.rag_service = rag_service or RAGService()
        self.message_service = message_service or MessageService(db)
        self.conversation_service = conversation_service or ConversationService(db)

    def _require_owned_conversation(
        self,
        organization_id: uuid.UUID,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> Conversation:
        """Verify conversation exists, belongs to organization_id, and is owned by user_id.

        Returns 404 uniformly for nonexistent or foreign-owned conversations (non-disclosure policy).
        """
        conversation = self.db.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.organization_id == organization_id,
                Conversation.user_id == user_id,
            )
        )
        if not conversation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found in this organization.",
            )
        return conversation

    def _require_active_membership(
        self,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> OrganizationMembership:
        """Verify user is an active member of the organization."""
        membership = self.db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.status == OrganizationMembershipStatus.ACTIVE,
            )
        )
        if not membership:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have active access to this organization.",
            )
        return membership

    def _require_permission(
        self,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        permission_name: str,
    ) -> OrganizationMembership:
        """Verify user has the specified permission in the organization."""
        membership = self._require_active_membership(organization_id, user_id)
        role_id = membership.organization_role_id
        if role_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your membership in this organization has no assigned role.",
            )

        granted = self.db.scalar(
            select(RolePermission.role_id)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .where(
                RolePermission.role_id == role_id,
                Permission.name == permission_name,
            )
            .limit(1)
        )
        if granted is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"You do not have '{permission_name}' permission in this organization.",
            )
        return membership

    def _validate_scope_filters(
        self,
        organization_id: uuid.UUID,
        membership: OrganizationMembership,
        collection_id: uuid.UUID | None,
        document_id: uuid.UUID | None,
    ) -> None:
        """Validate caller-provided scope filters before message persistence or retrieval."""
        from app.services.collection_service import is_collection_accessible
        if collection_id:
            col = self.db.scalar(
                select(Collection).where(
                    Collection.id == collection_id,
                    Collection.organization_id == organization_id,
                    Collection.status == CollectionStatus.ACTIVE.value,
                )
            )
            if not col:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Specified collection not found or inactive within this organization.",
                )
            if not is_collection_accessible(self.db, membership, collection_id):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="User does not have access to the specified collection.",
                )

        if document_id:
            doc = self.db.scalar(
                select(Document).where(
                    Document.id == document_id,
                    Document.organization_id == organization_id,
                    Document.status == DocumentStatus.ACTIVE,
                )
            )
            if not doc:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Specified document not found or inactive within this organization.",
                )
            if doc.collection and doc.collection.status != CollectionStatus.ACTIVE.value:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Specified document belongs to an inactive or archived collection.",
                )
            if collection_id and doc.collection_id != collection_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Specified document does not belong to the requested collection.",
                )
            if not is_collection_accessible(self.db, membership, doc.collection_id):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="User does not have access to the collection containing this document.",
                )

    def _build_response(
        self,
        conversation_id: uuid.UUID,
        user_msg: Message,
        assistant_msg: Message,
        sources: list[dict[str, Any]] | None,
        execution_time_ms: float = 0.0,
        response_mode: str | None = None,
    ) -> ChatMessageResponse:
        """Build standard ChatMessageResponse."""
        parsed_sources: list[RAGSourceCitation] = []
        if sources:
            for s in sources:
                try:
                    parsed_sources.append(RAGSourceCitation.model_validate(s))
                except Exception:
                    continue

        if response_mode is None:
            disclaimer = "General answer — this information is not sourced"
            if assistant_msg.content.startswith(disclaimer):
                response_mode = "general_knowledge"
            elif assistant_msg.content.startswith("Based on the available organizational knowledge"):
                response_mode = "insufficient_knowledge"
            elif parsed_sources:
                response_mode = "grounded"
            else:
                response_mode = "general_knowledge"

        return ChatMessageResponse(
            conversation_id=conversation_id,
            user_message=MessageResponse.model_validate(user_msg),
            assistant_message=MessageResponse.model_validate(assistant_msg),
            sources=parsed_sources,
            context_utilized=len(parsed_sources) > 0,
            response_mode=response_mode,
            execution_time_ms=execution_time_ms,
        )

    def send_message(
        self,
        organization_id: uuid.UUID,
        conversation_id: uuid.UUID,
        user_id: uuid.UUID,
        request: ChatMessageRequest,
    ) -> ChatMessageResponse:
        """Execute a full conversational chat turn with idempotency, retry safety, and grounding.

        Flow:
        1. Pre-turn Authorization: verifies tenant, active membership, permissions, and ownership.
        2. Scope Filter Validation: ensures collection_id / document_id are valid before write.
        3. Idempotency Check: detects replay or in-progress turn to prevent duplicate generation.
        4. User Turn Persistence: commits user message and sets turn status to pending.
        5. RAG Grounding & Synthesis: retrieves published, authorized knowledge and invokes LLM.
        6. Assistant Turn Persistence: commits assistant answer with citations and marks completed.
        7. Returns structured ChatMessageResponse.
        """
        # 1. Authorization checks before any external or retrieval operations
        membership = self._require_permission(organization_id, user_id, "documents.view")
        conversation = self._require_owned_conversation(
            organization_id, conversation_id, user_id
        )

        # 2. Scope filter validation
        self._validate_scope_filters(
            organization_id=organization_id,
            membership=membership,
            collection_id=request.collection_id,
            document_id=request.document_id,
        )

        user_content = (request.message or request.content or "").strip()

        # 3. Request hash for payload integrity verification
        payload_data = f"{user_content}:{request.collection_id}:{request.document_id}:{request.top_k}:{request.min_score}"
        request_hash = hashlib.sha256(payload_data.encode("utf-8")).hexdigest()

        idempotency_key = request.idempotency_key or str(uuid.uuid4())

        # Check for existing idempotency record
        existing = self.db.scalar(
            select(ChatTurnIdempotency).where(
                ChatTurnIdempotency.conversation_id == conversation.id,
                ChatTurnIdempotency.idempotency_key == idempotency_key,
            )
        )

        user_msg: Message
        turn_record: ChatTurnIdempotency

        if existing:
            # Verify payload hash matches
            if existing.request_hash != request_hash:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency key has already been used with a different request payload.",
                )

            # If already completed, replay the response without calling LLM
            if (
                existing.status == ChatTurnStatus.COMPLETED.value
                and existing.assistant_message_id is not None
            ):
                user_msg = self.db.get(Message, existing.user_message_id)  # type: ignore[assignment]
                assistant_msg = self.db.get(Message, existing.assistant_message_id)  # type: ignore[assignment]
                if user_msg and assistant_msg:
                    logger.info(
                        "Replaying idempotent turn %s for conversation %s",
                        idempotency_key,
                        conversation.id,
                    )
                    saved_mode = (
                        existing.response_payload.get("response_mode")
                        if existing.response_payload
                        else None
                    )
                    return self._build_response(
                        conversation_id=conversation.id,
                        user_msg=user_msg,
                        assistant_msg=assistant_msg,
                        sources=assistant_msg.sources,
                        execution_time_ms=0.0,
                        response_mode=saved_mode,
                    )

            # If previously failed, reuse existing persisted user message and retry assistant generation
            if existing.status == ChatTurnStatus.FAILED.value:
                user_msg = self.db.get(Message, existing.user_message_id)  # type: ignore[assignment]
                if not user_msg:
                    user_msg = self.message_service.create_user_message(
                        organization_id=organization_id,
                        conversation_id=conversation.id,
                        user_id=user_id,
                        data=MessageCreate(content=user_content),
                    )
                    existing.user_message_id = user_msg.id
                existing.status = ChatTurnStatus.PENDING.value
                self.db.commit()
                turn_record = existing
            elif existing.status == ChatTurnStatus.PENDING.value:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A request with this idempotency key is currently processing. Please wait.",
                )
            else:
                turn_record = existing
        else:
            # First attempt for this turn: Persist user message first
            user_msg = self.message_service.create_user_message(
                organization_id=organization_id,
                conversation_id=conversation.id,
                user_id=user_id,
                data=MessageCreate(content=user_content),
            )

            turn_record = ChatTurnIdempotency(
                id=uuid.uuid4(),
                conversation_id=conversation.id,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                user_message_id=user_msg.id,
                status=ChatTurnStatus.PENDING.value,
            )

            try:
                self.db.add(turn_record)
                self.db.commit()
                self.db.refresh(turn_record)
            except IntegrityError:
                self.db.rollback()
                # Handle concurrent insert race condition gracefully
                concurrent_turn = self.db.scalar(
                    select(ChatTurnIdempotency).where(
                        ChatTurnIdempotency.conversation_id == conversation.id,
                        ChatTurnIdempotency.idempotency_key == idempotency_key,
                    )
                )
                if concurrent_turn:
                    if concurrent_turn.request_hash != request_hash:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail="Idempotency key has already been used with a different request payload.",
                        )
                    if (
                        concurrent_turn.status == ChatTurnStatus.COMPLETED.value
                        and concurrent_turn.assistant_message_id
                    ):
                        c_user = self.db.get(Message, concurrent_turn.user_message_id)
                        c_asst = self.db.get(Message, concurrent_turn.assistant_message_id)
                        saved_mode = (
                            concurrent_turn.response_payload.get("response_mode")
                            if concurrent_turn.response_payload
                            else None
                        )
                        if c_user and c_asst:
                            return self._build_response(
                                conversation.id,
                                c_user,
                                c_asst,
                                c_asst.sources,
                                response_mode=saved_mode,
                            )
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Turn is currently being processed. Please wait.",
                )

        # 4. Grounded RAG query execution
        # Fetch bounded recent messages from this conversation (excluding current user turn)
        recent_messages = self.db.scalars(
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.id != user_msg.id,
            )
            .order_by(Message.created_at.desc())
            .limit(6)
        ).all()

        conversation_history: list[dict[str, str]] = [
            {
                "role": msg.role.value if hasattr(msg.role, "value") else str(msg.role),
                "content": msg.content,
            }
            for msg in reversed(recent_messages)
        ]

        rag_query = RAGQueryRequest(
            question=user_content,
            collection_id=request.collection_id,
            document_id=request.document_id,
            top_k=request.top_k,
            min_score=request.min_score,
            conversation_history=conversation_history,
            allow_general_knowledge=True,
        )

        rag_usage_ctx = AIUsageContext(
            operation_type=AIOperationType.CHAT_GROUNDED,
            conversation_id=conversation.id,
            idempotency_key=idempotency_key,
            defer_success_recording=True,
        )
        try:
            rag_response = self.rag_service.answer_question(
                db=self.db,
                organization_id=organization_id,
                user_id=user_id,
                request=rag_query,
                conversation_history=conversation_history,
                usage_context=rag_usage_ctx,
            )
        except Exception:
            # If generation fails (timeout, rate limit, provider error), the user message
            # remains safely persisted in the database. We mark the idempotency turn as 'failed'.
            try:
                turn_record.status = ChatTurnStatus.FAILED.value
                self.db.commit()
            except Exception:
                self.db.rollback()
            logger.exception(
                "RAG generation failed for turn %s in conversation %s",
                idempotency_key,
                conversation.id,
            )
            raise

        # 5. Persist assistant message with verified source citations
        sources_payload = [s.model_dump(mode="json") for s in rag_response.sources]
        assistant_msg = self.message_service.create_assistant_message(
            organization_id=organization_id,
            conversation_id=conversation.id,
            user_id=user_id,
            content=rag_response.answer,
            sources=sources_payload if sources_payload else None,
        )

        if rag_usage_ctx.captured_telemetry is not None:
            telemetry = rag_usage_ctx.captured_telemetry
            record_ai_usage_event(
                caller_db=self.db,
                organization_id=organization_id,
                user_id=user_id,
                operation_type=telemetry["operation_type"],
                status_value=AIUsageStatus.SUCCESS,
                provider=telemetry["provider"],
                model_name=telemetry["model_name"],
                provider_request_id=telemetry["provider_request_id"],
                token_usage=telemetry["token_usage"],
                latency_ms=telemetry["latency_ms"],
                conversation_id=conversation.id,
                message_id=assistant_msg.id,
                idempotency_key=idempotency_key,
            )

        # 6. Mark idempotency turn as completed
        try:
            turn_record.assistant_message_id = assistant_msg.id
            turn_record.status = ChatTurnStatus.COMPLETED.value
            turn_record.response_payload = {
                "context_utilized": rag_response.context_utilized,
                "execution_time_ms": rag_response.execution_time_ms,
                "response_mode": rag_response.response_mode,
            }
            self.db.commit()
        except Exception:
            self.db.rollback()
            logger.exception("Failed to update idempotency record status to completed")

        # 6.5. Automatic conversation title generation on first turn
        # Only triggers when conversation still has the default title, preserving user-customized renames.
        if conversation.title == DEFAULT_CONVERSATION_TITLE:
            try:
                new_title = self._generate_conversation_title(
                    user_question=request.message,
                    assistant_answer=rag_response.answer,
                    organization_id=organization_id,
                    user_id=user_id,
                    conversation_id=conversation.id,
                    idempotency_key=idempotency_key,
                )
                if new_title and new_title != DEFAULT_CONVERSATION_TITLE:
                    conversation.title = new_title[:MAX_CONVERSATION_TITLE_LENGTH]
                    self.db.commit()
                    self.db.refresh(conversation)
                    logger.info("Auto-named conversation %s to '%s'", conversation.id, conversation.title)
            except Exception as exc:
                self.db.rollback()
                logger.warning("Failed to auto-generate title for conversation %s: %s", conversation.id, exc)

        # 7. Assemble and return client response
        return ChatMessageResponse(
            conversation_id=conversation.id,
            conversation_title=conversation.title,
            user_message=MessageResponse.model_validate(user_msg),
            assistant_message=MessageResponse.model_validate(assistant_msg),
            sources=rag_response.sources,
            context_utilized=rag_response.context_utilized,
            response_mode=rag_response.response_mode,
            execution_time_ms=rag_response.execution_time_ms,
        )

    def _deterministic_title(self, question: str) -> str:
        """Derive a clean, concise deterministic title from the user question."""
        cleaned = re.sub(r"[^\w\s-]", "", question).strip()
        words = cleaned.split()
        if not words:
            return DEFAULT_CONVERSATION_TITLE
        short_title = " ".join(words[:6])
        if len(short_title) > 50:
            short_title = short_title[:47] + "..."
        return short_title.capitalize()

    def _generate_conversation_title(
        self,
        user_question: str,
        assistant_answer: str,
        *,
        organization_id: uuid.UUID | None = None,
        user_id: uuid.UUID | None = None,
        conversation_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
    ) -> str:
        """Generate a concise 3-5 word conversation title using active LLM provider with deterministic fallback."""
        llm_start = time.perf_counter()
        try:
            prompt = (
                f"Generate a concise 3-5 word title summarizing this conversation topic. "
                f"Do NOT use quotes, markdown, punctuation, or generic titles like 'New Chat'.\n\n"
                f"User: {user_question[:250]}\n"
                f"Assistant: {assistant_answer[:250]}\n\n"
                f"Title:"
            )
            llm_req = LLMGenerationRequest(
                prompt=prompt,
                system_prompt="You generate brief 3 to 5 word titles for conversations. Reply ONLY with the title.",
                max_tokens=25,
                temperature=0.0,
            )
            llm_res = self.rag_service.llm_provider.generate(llm_req)
            llm_elapsed_ms = max(0, int((time.perf_counter() - llm_start) * 1000))

            if organization_id is not None:
                res_provider = getattr(llm_res, "provider_name", None)
                provider = (
                    res_provider.strip().lower()
                    if isinstance(res_provider, str) and res_provider.strip()
                    else self.rag_service._resolve_provider_name()
                )
                res_model = getattr(llm_res, "model_name", None)
                model_name = (
                    res_model.strip()
                    if isinstance(res_model, str) and res_model.strip()
                    else self.rag_service._get_model_name()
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
                    else llm_elapsed_ms
                )
                record_ai_usage_event(
                    caller_db=self.db,
                    organization_id=organization_id,
                    user_id=user_id,
                    operation_type=AIOperationType.CONVERSATION_TITLE,
                    status_value=AIUsageStatus.SUCCESS,
                    provider=provider,
                    model_name=model_name,
                    provider_request_id=provider_request_id,
                    token_usage=token_usage,
                    latency_ms=latency_ms,
                    conversation_id=conversation_id,
                    idempotency_key=idempotency_key,
                )

            candidate = llm_res.content.strip().strip('"\'`*#.')
            candidate = re.sub(r"^Title:\s*", "", candidate, flags=re.IGNORECASE).strip()
            if (
                candidate
                and len(candidate) <= 80
                and candidate.lower() not in ("new conversation", "new chat", "conversation", "untitled")
            ):
                return candidate
        except Exception as exc:
            if organization_id is not None:
                record_ai_usage_event(
                    caller_db=self.db,
                    organization_id=organization_id,
                    user_id=user_id,
                    operation_type=AIOperationType.CONVERSATION_TITLE,
                    status_value=AIUsageStatus.FAILED,
                    provider=self.rag_service._resolve_provider_name(),
                    model_name=self.rag_service._get_model_name(),
                    error_code=classify_error_code(exc),
                    latency_ms=max(0, int((time.perf_counter() - llm_start) * 1000)),
                    conversation_id=conversation_id,
                    idempotency_key=idempotency_key,
                )
            logger.info("LLM auto-title generation fallback used: %s", exc)

        return self._deterministic_title(user_question)
