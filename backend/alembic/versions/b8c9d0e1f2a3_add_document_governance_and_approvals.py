"""add document governance and approvals tables

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-10-18 14:00:00.000000

What this migration does
------------------------
1. Adds `approval_status` to `documents` (VARCHAR 30, default 'draft', not null).
2. Adds `approval_status` to `document_versions` (VARCHAR 30, default 'draft', not null).
3. Creates `document_reviews` table for persistent review tracking:
   - id (UUID, PK)
   - organization_id (FK -> organizations.id, ON DELETE CASCADE)
   - document_id (FK -> documents.id, ON DELETE CASCADE)
   - version_id (FK -> document_versions.id, ON DELETE CASCADE)
   - requester_id (FK -> users.id, ON DELETE SET NULL, nullable)
   - reviewer_id (FK -> users.id, ON DELETE SET NULL, nullable)
   - status (VARCHAR 30, not null, default 'submitted')
   - decision (VARCHAR 30, nullable)
   - comment (TEXT, nullable)
   - submitted_at (timestamptz, not null)
   - reviewed_at (timestamptz, nullable)
   - decided_at (timestamptz, nullable)
   - created_at / updated_at (timestamptz)
4. Creates `document_review_events` table for immutable review audit trails:
   - id (UUID, PK)
   - review_id (FK -> document_reviews.id, ON DELETE CASCADE)
   - organization_id (FK -> organizations.id, ON DELETE CASCADE)
   - document_id (FK -> documents.id, ON DELETE CASCADE)
   - version_id (FK -> document_versions.id, ON DELETE CASCADE)
   - actor_id (FK -> users.id, ON DELETE SET NULL, nullable)
   - action (VARCHAR 50, not null)
   - from_status (VARCHAR 30, nullable)
   - to_status (VARCHAR 30, not null)
   - comment (TEXT, nullable)
   - created_at (timestamptz, not null)
5. Creates indexes on organization_id, document_id, version_id, status, and created_at.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "b8c9d0e1f2a3"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Add approval_status to documents
    op.add_column(
        "documents",
        sa.Column(
            "approval_status",
            sa.String(length=30),
            nullable=False,
            server_default="draft",
        ),
    )
    op.create_index(
        "ix_documents_approval_status",
        "documents",
        ["approval_status"],
        unique=False,
    )

    # 2. Add approval_status to document_versions
    op.add_column(
        "document_versions",
        sa.Column(
            "approval_status",
            sa.String(length=30),
            nullable=False,
            server_default="draft",
        ),
    )
    op.create_index(
        "ix_document_versions_approval_status",
        "document_versions",
        ["approval_status"],
        unique=False,
    )

    # 3. Create document_reviews table
    op.create_table(
        "document_reviews",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("requester_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reviewer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "status",
            sa.String(length=30),
            nullable=False,
            server_default="submitted",
        ),
        sa.Column("decision", sa.String(length=30), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "submitted_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_document_reviews_organization_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name="fk_document_reviews_document_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["document_versions.id"],
            name="fk_document_reviews_version_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requester_id"],
            ["users.id"],
            name="fk_document_reviews_requester_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"],
            ["users.id"],
            name="fk_document_reviews_reviewer_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_reviews"),
    )

    op.create_index(
        "ix_document_reviews_org_status",
        "document_reviews",
        ["organization_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_document_reviews_document_id",
        "document_reviews",
        ["document_id"],
        unique=False,
    )
    op.create_index(
        "ix_document_reviews_version_id",
        "document_reviews",
        ["version_id"],
        unique=False,
    )
    op.create_index(
        "ix_document_reviews_requester_id",
        "document_reviews",
        ["requester_id"],
        unique=False,
    )
    op.create_index(
        "ix_document_reviews_reviewer_id",
        "document_reviews",
        ["reviewer_id"],
        unique=False,
    )

    # 4. Create document_review_events table
    op.create_table(
        "document_review_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("review_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(length=50), nullable=False),
        sa.Column("from_status", sa.String(length=30), nullable=True),
        sa.Column("to_status", sa.String(length=30), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["review_id"],
            ["document_reviews.id"],
            name="fk_document_review_events_review_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_document_review_events_organization_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name="fk_document_review_events_document_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["document_versions.id"],
            name="fk_document_review_events_version_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            name="fk_document_review_events_actor_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_review_events"),
    )

    op.create_index(
        "ix_document_review_events_review_created",
        "document_review_events",
        ["review_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_document_review_events_org_id",
        "document_review_events",
        ["organization_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_document_review_events_org_id", table_name="document_review_events")
    op.drop_index("ix_document_review_events_review_created", table_name="document_review_events")
    op.drop_table("document_review_events")

    op.drop_index("ix_document_reviews_reviewer_id", table_name="document_reviews")
    op.drop_index("ix_document_reviews_requester_id", table_name="document_reviews")
    op.drop_index("ix_document_reviews_version_id", table_name="document_reviews")
    op.drop_index("ix_document_reviews_document_id", table_name="document_reviews")
    op.drop_index("ix_document_reviews_org_status", table_name="document_reviews")
    op.drop_table("document_reviews")

    op.drop_index("ix_document_versions_approval_status", table_name="document_versions")
    op.drop_column("document_versions", "approval_status")

    op.drop_index("ix_documents_approval_status", table_name="documents")
    op.drop_column("documents", "approval_status")
