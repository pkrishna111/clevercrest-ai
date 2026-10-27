"""add active_knowledge_version_id to documents

Revision ID: f5a6b7c8d9e0
Revises: e4f5a6b7c8d9
Create Date: 2026-10-23 20:35:00.000000

What this migration does
------------------------
1. Adds `active_knowledge_version_id` (UUID, nullable, FK to document_versions.id, ON DELETE SET NULL)
   to `documents` table to distinguish the version currently active for knowledge retrieval (AI/RAG)
   from the latest governance-published version (`published_version_id`).
2. Backfills `active_knowledge_version_id` from `published_version_id` for existing published documents.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "f5a6b7c8d9e0"
down_revision = "e4f5a6b7c8d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Add active_knowledge_version_id column to documents
    op.add_column(
        "documents",
        sa.Column(
            "active_knowledge_version_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_documents_active_knowledge_version_id",
        "documents",
        ["active_knowledge_version_id"],
    )
    op.create_foreign_key(
        "fk_documents_active_knowledge_version_id",
        "documents",
        "document_versions",
        ["active_knowledge_version_id"],
        ["id"],
        ondelete="SET NULL",
        use_alter=True,
    )

    # 2. Backfill active_knowledge_version_id from published_version_id
    op.execute(
        """
        UPDATE documents
        SET active_knowledge_version_id = published_version_id
        WHERE published_version_id IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.drop_constraint("fk_documents_active_knowledge_version_id", "documents", type_="foreignkey")
    op.drop_index("ix_documents_active_knowledge_version_id", table_name="documents")
    op.drop_column("documents", "active_knowledge_version_id")
