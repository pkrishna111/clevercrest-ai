"""add chunk embeddings table for Module 12 (Embedding Layer)

Revision ID: b3c4d5e6f7a8
Revises: a2b3c4d5e6f7
Create Date: 2026-10-25 14:50:00.000000

What this migration does
------------------------
Creates `chunk_embeddings` table for persistent, organization-scoped dense semantic
embedding vectors linked to exact DocumentChunk records:
- id (UUID, PK)
- organization_id (FK -> organizations.id, ON DELETE CASCADE)
- document_id (FK -> documents.id, ON DELETE CASCADE)
- document_version_id (FK -> document_versions.id, ON DELETE CASCADE)
- chunk_id (FK -> document_chunks.id, ON DELETE CASCADE)
- provider (VARCHAR 64, not null)
- model_name (VARCHAR 128, not null)
- dimensions (INTEGER, not null)
- embedding_vector (JSONB, not null)
- content_checksum (VARCHAR 64, not null)
- created_at (timestamptz, not null)
- updated_at (timestamptz, not null)
- UniqueConstraint on (chunk_id, model_name)
- Indexes on organization_id, document_id, document_version_id, chunk_id, content_checksum, created_at.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "b3c4d5e6f7a8"
down_revision = "a2b3c4d5e6f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chunk_embeddings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("document_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "chunk_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("document_chunks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "provider",
            sa.String(length=64),
            nullable=False,
        ),
        sa.Column(
            "model_name",
            sa.String(length=128),
            nullable=False,
        ),
        sa.Column(
            "dimensions",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "embedding_vector",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "content_checksum",
            sa.String(length=64),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "chunk_id",
            "model_name",
            name="uq_chunk_embeddings_chunk_model",
        ),
    )

    op.create_index(
        "ix_chunk_embeddings_organization_id",
        "chunk_embeddings",
        ["organization_id"],
    )
    op.create_index(
        "ix_chunk_embeddings_document_id",
        "chunk_embeddings",
        ["document_id"],
    )
    op.create_index(
        "ix_chunk_embeddings_document_version_id",
        "chunk_embeddings",
        ["document_version_id"],
    )
    op.create_index(
        "ix_chunk_embeddings_chunk_id",
        "chunk_embeddings",
        ["chunk_id"],
    )
    op.create_index(
        "ix_chunk_embeddings_content_checksum",
        "chunk_embeddings",
        ["content_checksum"],
    )
    op.create_index(
        "ix_chunk_embeddings_created_at",
        "chunk_embeddings",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_chunk_embeddings_created_at", table_name="chunk_embeddings")
    op.drop_index("ix_chunk_embeddings_content_checksum", table_name="chunk_embeddings")
    op.drop_index("ix_chunk_embeddings_chunk_id", table_name="chunk_embeddings")
    op.drop_index("ix_chunk_embeddings_document_version_id", table_name="chunk_embeddings")
    op.drop_index("ix_chunk_embeddings_document_id", table_name="chunk_embeddings")
    op.drop_index("ix_chunk_embeddings_organization_id", table_name="chunk_embeddings")
    op.drop_table("chunk_embeddings")
