"""SQLAlchemy model for immutable, metadata-only organization AI usage events."""

from datetime import datetime
from decimal import Decimal
import uuid

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class AIOperationType:
    """Canonical operation identifiers for tracked LLM invocations."""

    CHAT_GROUNDED = "chat_grounded"
    CHAT_GENERAL_KNOWLEDGE = "chat_general_knowledge"
    RAG_QUERY = "rag_query"
    CONVERSATION_TITLE = "conversation_title"

    INTERNAL_OPERATIONS = frozenset({CONVERSATION_TITLE})
    USER_FACING_OPERATIONS = frozenset({CHAT_GROUNDED, CHAT_GENERAL_KNOWLEDGE, RAG_QUERY})


class AIUsageStatus:
    SUCCESS = "success"
    FAILED = "failed"


class AIUsageSource:
    PROVIDER_REPORTED = "provider_reported"
    ESTIMATED = "estimated"
    UNAVAILABLE = "unavailable"


class AICostStatus:
    ESTIMATED = "estimated"
    ZERO_FREE_TIER = "zero_free_tier"
    UNAVAILABLE = "unavailable"


class AIUsageEvent(Base):
    """Metadata-only ledger row recording a single upstream LLM invocation attempt.

    Strictly omits prompts, user messages, retrieved chunks, citations, AI answers,
    and raw secret/credential payloads.
    """

    __tablename__ = "ai_usage_events"
    __table_args__ = (
        Index("ix_ai_usage_events_org_created", "organization_id", "created_at"),
        Index(
            "ix_ai_usage_events_org_dept_created",
            "organization_id",
            "department_id",
            "created_at",
        ),
        Index(
            "ix_ai_usage_events_org_provider_model_created",
            "organization_id",
            "provider",
            "model_name",
            "created_at",
        ),
        Index("ix_ai_usage_events_org_user_created", "organization_id", "user_id", "created_at"),
        Index(
            "uq_ai_usage_events_idempotent_success",
            "organization_id",
            "conversation_id",
            "idempotency_key",
            "operation_type",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL AND status = 'success'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )

    # Identity & tenant attribution
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    department_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("departments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    department_name_snapshot: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
    )

    message_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Operation & provider metadata
    operation_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        index=True,
    )

    provider: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )

    model_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    provider_request_id: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    error_code: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    # Token accounting
    input_tokens: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    output_tokens: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    total_tokens: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    usage_source: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )

    # Cost accounting
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 8),
        nullable=True,
    )

    currency: Mapped[str] = mapped_column(
        String(8),
        nullable=False,
        default="USD",
        server_default="USD",
    )

    input_price_per_1m_tokens: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 6),
        nullable=True,
    )

    output_price_per_1m_tokens: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 6),
        nullable=True,
    )

    cost_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )

    pricing_version: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    pricing_effective_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Performance & deduplication
    latency_ms: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    idempotency_key: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )

    organization = relationship("Organization")
    user = relationship("User")
    department = relationship("Department")

    def __repr__(self) -> str:
        return (
            f"<AIUsageEvent(id={self.id!r}, organization_id={self.organization_id!r}, "
            f"operation_type={self.operation_type!r}, provider={self.provider!r}, "
            f"model_name={self.model_name!r}, status={self.status!r})>"
        )
