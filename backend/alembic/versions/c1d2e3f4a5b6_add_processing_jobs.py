"""add processing jobs table for Module 10

Revision ID: c1d2e3f4a5b6
Revises: b8c9d0e1f2a3
Create Date: 2026-10-19 12:30:00.000000

What this migration does
------------------------
Creates `processing_jobs` table for persistent, organization-scoped processing
lifecycle and execution tracking tied to exact DocumentVersion instances:
- id (UUID, PK)
- organization_id (FK -> organizations.id, ON DELETE CASCADE)
- document_id (FK -> documents.id, ON DELETE CASCADE)
- document_version_id (FK -> document_versions.id, ON DELETE CASCADE, UNIQUE)
- status (VARCHAR 32, not null, default 'pending')
- current_stage (VARCHAR 32, not null, default 'upload')
- retry_count (INTEGER, not null, default 0)
- error_code (VARCHAR 64, nullable)
- error_message (TEXT, nullable)
- attempt_history (JSONB/JSON, not null, default '[]')
- started_at (timestamptz, nullable)
- completed_at (timestamptz, nullable)
- created_at / updated_at (timestamptz, not null)
- Indexes on organization_id, document_id, document_version_id, status, and created_at.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "c1d2e3f4a5b6"
down_revision = "b8c9d0e1f2a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "processing_jobs",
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
            "status",
            sa.String(length=32),
            nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "current_stage",
            sa.String(length=32),
            nullable=False,
            server_default="upload",
        ),
        sa.Column(
            "retry_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "error_code",
            sa.String(length=64),
            nullable=True,
        ),
        sa.Column(
            "error_message",
            sa.Text(),
            nullable=True,
        ),
        sa.Column(
            "attempt_history",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "completed_at",
            sa.DateTime(timezone=True),
            nullable=True,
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
        sa.UniqueConstraint("document_version_id", name="uq_processing_jobs_document_version"),
    )

    op.create_index(
        "ix_processing_jobs_organization_id",
        "processing_jobs",
        ["organization_id"],
    )
    op.create_index(
        "ix_processing_jobs_document_id",
        "processing_jobs",
        ["document_id"],
    )
    op.create_index(
        "ix_processing_jobs_document_version_id",
        "processing_jobs",
        ["document_version_id"],
    )
    op.create_index(
        "ix_processing_jobs_status",
        "processing_jobs",
        ["status"],
    )
    op.create_index(
        "ix_processing_jobs_created_at",
        "processing_jobs",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_processing_jobs_created_at", table_name="processing_jobs")
    op.drop_index("ix_processing_jobs_status", table_name="processing_jobs")
    op.drop_index("ix_processing_jobs_document_version_id", table_name="processing_jobs")
    op.drop_index("ix_processing_jobs_document_id", table_name="processing_jobs")
    op.drop_index("ix_processing_jobs_organization_id", table_name="processing_jobs")
    op.drop_table("processing_jobs")
