"""add document chunks table for Module 11

Revision ID: d3e4f5a6b7c8
Revises: c1d2e3f4a5b6
Create Date: 2026-10-21 13:45:00.000000

What this migration does
------------------------
Creates `document_chunks` table for persistent, organization-scoped chunk storage
tied to exact DocumentVersion instances:
- id (UUID, PK)
- organization_id (FK -> organizations.id, ON DELETE CASCADE)
- document_id (FK -> documents.id, ON DELETE CASCADE)
- document_version_id (FK -> document_versions.id, ON DELETE CASCADE)
- collection_id (FK -> collections.id, ON DELETE SET NULL, nullable)
- chunk_index (INTEGER, not null)
- content (TEXT, not null)
- char_count (INTEGER, not null)
- token_count (INTEGER, not null)
- provenance (JSONB/JSON, not null, default '{}')
- metadata_snapshot (JSONB/JSON, not null, default '{}')
- checksum (VARCHAR 64, not null)
- created_at (timestamptz, not null)
- UniqueConstraint on (document_version_id, chunk_index)
- Indexes on organization_id, document_id, document_version_id, collection_id, checksum, created_at.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "d3e4f5a6b7c8"
down_revision = "c1d2e3f4a5b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_chunks",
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
            "collection_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("collections.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "chunk_index",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "content",
            sa.Text(),
            nullable=False,
        ),
        sa.Column(
            "char_count",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "token_count",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "provenance",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "metadata_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "checksum",
            sa.String(length=64),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "document_version_id",
            "chunk_index",
            name="uq_document_chunks_version_index",
        ),
    )

    op.create_index(
        "ix_document_chunks_organization_id",
        "document_chunks",
        ["organization_id"],
    )
    op.create_index(
        "ix_document_chunks_document_id",
        "document_chunks",
        ["document_id"],
    )
    op.create_index(
        "ix_document_chunks_document_version_id",
        "document_chunks",
        ["document_version_id"],
    )
    op.create_index(
        "ix_document_chunks_collection_id",
        "document_chunks",
        ["collection_id"],
    )
    op.create_index(
        "ix_document_chunks_checksum",
        "document_chunks",
        ["checksum"],
    )
    op.create_index(
        "ix_document_chunks_created_at",
        "document_chunks",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_document_chunks_created_at", table_name="document_chunks")
    op.drop_index("ix_document_chunks_checksum", table_name="document_chunks")
    op.drop_index("ix_document_chunks_collection_id", table_name="document_chunks")
    op.drop_index("ix_document_chunks_document_version_id", table_name="document_chunks")
    op.drop_index("ix_document_chunks_document_id", table_name="document_chunks")
    op.drop_index("ix_document_chunks_organization_id", table_name="document_chunks")
    op.drop_table("document_chunks")
