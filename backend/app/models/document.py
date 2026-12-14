"""Document and DocumentVersion models for CleverCrest AI (Module 7 - Document Core).

Multi-tenancy:
--------------
Every document belongs strictly to an Organization (organization_id) and a Collection
(collection_id) within that organization. Access is governed by RBAC permissions:
`documents.view` and `documents.manage`.

Version Foundation:
-------------------
Every document creates an initial DocumentVersion on upload. When content is replaced,
a new DocumentVersion is created (incrementing version_number), and Document.current_version_id
points to the new version without destroying historical versions.
"""

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    DateTime,
    Enum,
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
    from app.models.chunk_embedding import ChunkEmbedding
    from app.models.collection import Collection
    from app.models.document_chunk import DocumentChunk
    from app.models.document_review import DocumentReview
    from app.models.organization import Organization
    from app.models.user import User


class DocumentStatus(str, enum.Enum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class Document(Base):
    __tablename__ = "documents"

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

    collection_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("collections.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        index=True,
    )

    file_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    tags: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )

    language: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        default="en",
    )

    status: Mapped[DocumentStatus] = mapped_column(
        Enum(
            DocumentStatus,
            name="document_status",
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
        default=DocumentStatus.ACTIVE,
        index=True,
    )

    current_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey(
            "document_versions.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_documents_current_version_id",
        ),
        nullable=True,
    )

    published_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey(
            "document_versions.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_documents_published_version_id",
        ),
        nullable=True,
        index=True,
    )

    active_knowledge_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey(
            "document_versions.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_documents_active_knowledge_version_id",
        ),
        nullable=True,
        index=True,
    )

    current_version_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
    )

    approval_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="draft",
        server_default="draft",
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    expiry: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Relationships
    organization: Mapped["Organization"] = relationship(
        back_populates="documents",
    )

    collection: Mapped["Collection"] = relationship(
        back_populates="documents",
    )

    created_by: Mapped["User | None"] = relationship(
        foreign_keys=[created_by_user_id],
    )

    versions: Mapped[list["DocumentVersion"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        foreign_keys="[DocumentVersion.document_id]",
        order_by="DocumentVersion.version_number",
    )

    current_version: Mapped["DocumentVersion | None"] = relationship(
        foreign_keys=[current_version_id],
        post_update=True,
    )

    published_version: Mapped["DocumentVersion | None"] = relationship(
        foreign_keys=[published_version_id],
        post_update=True,
    )

    active_knowledge_version: Mapped["DocumentVersion | None"] = relationship(
        foreign_keys=[active_knowledge_version_id],
        post_update=True,
    )

    reviews: Mapped[list["DocumentReview"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        foreign_keys="[DocumentReview.document_id]",
        order_by="DocumentReview.created_at.desc()",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<Document(id={self.id!r}, name={self.name!r}, "
            f"status={self.status!r}, version={self.current_version_number!r})>"
        )


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint(
            "document_id",
            "version_number",
            name="uq_document_versions_document_version",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4,
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    version_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    file_location: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )

    file_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    file_size_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    file_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    mime_type: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    checksum: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    approval_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="draft",
        server_default="draft",
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    metadata_snapshot: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
    )

    # Relationships
    document: Mapped["Document"] = relationship(
        back_populates="versions",
        foreign_keys=[document_id],
    )

    uploader: Mapped["User | None"] = relationship(
        foreign_keys=[uploaded_by],
    )

    reviews: Mapped[list["DocumentReview"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        foreign_keys="[DocumentReview.version_id]",
        order_by="DocumentReview.created_at.desc()",
    )

    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        foreign_keys="[DocumentChunk.document_version_id]",
        order_by="DocumentChunk.chunk_index",
    )

    embeddings: Mapped[list["ChunkEmbedding"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        foreign_keys="[ChunkEmbedding.document_version_id]",
        lazy="selectin",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<DocumentVersion(id={self.id!r}, document_id={self.document_id!r}, "
            f"version={self.version_number!r}, file_name={self.file_name!r})>"
        )
