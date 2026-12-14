"""Processing Job model for CleverCrest AI (Module 10).

Tracks durable, organization-scoped processing lifecycle states and execution
stages for exact DocumentVersion entities.
"""

from datetime import datetime
import enum
from typing import TYPE_CHECKING, Any
import uuid

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.document import Document, DocumentVersion
    from app.models.organization import Organization


class ProcessingJobStatus(str, enum.Enum):
    """Job lifecycle statuses as defined by authoritative Module 10 specification."""
    PENDING = "pending"
    PROCESSING = "processing"
    OCR = "ocr"
    CHUNKING = "chunking"
    EMBEDDING = "embedding"
    COMPLETED = "completed"
    FAILED = "failed"
    RETRY = "retry"


class ProcessingStage(str, enum.Enum):
    """Sequential operational stages in the CleverCrest document processing pipeline."""
    UPLOAD = "upload"
    EXTRACT = "extract"
    CHUNK = "chunk"
    EMBED = "embed"
    INDEX = "index"
    READY = "ready"


class ProcessingJob(Base):
    """Persistent processing job tracking the exact DocumentVersion lifecycle."""

    __tablename__ = "processing_jobs"
    __table_args__ = (
        UniqueConstraint("document_version_id", name="uq_processing_jobs_document_version"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    document_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("document_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ProcessingJobStatus.PENDING.value,
        index=True,
    )

    current_stage: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ProcessingStage.UPLOAD.value,
    )

    retry_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    error_code: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    attempt_history: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    organization: Mapped["Organization"] = relationship(
        "Organization",
        lazy="selectin",
    )

    document: Mapped["Document"] = relationship(
        "Document",
        lazy="selectin",
    )

    version: Mapped["DocumentVersion"] = relationship(
        "DocumentVersion",
        lazy="selectin",
    )
