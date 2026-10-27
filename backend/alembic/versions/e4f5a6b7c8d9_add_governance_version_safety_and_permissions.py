"""add governance version safety published_version_id and new permissions

Revision ID: e4f5a6b7c8d9
Revises: d3e4f5a6b7c8
Create Date: 2026-10-23 18:00:00.000000

What this migration does
------------------------
1. Adds `published_version_id` (UUID, nullable, FK to document_versions.id, ON DELETE SET NULL)
   to `documents` table to preserve active published knowledge separately from working draft versions.
2. Backfills `published_version_id` only for provably published documents with eligible versions.
3. Seeds canonical permissions:
   - `documents.download`: Allows downloading authorized document binary files.
   - `processing.view`: Allows viewing processing jobs and operational queue metrics.
   - `processing.manage`: Allows managing processing operations.
   - `processing.retry`: Allows retrying eligible failed processing jobs.
4. Maps these 4 permissions to `owner` and `admin` system roles across all organizations.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "e4f5a6b7c8d9"
down_revision = "d3e4f5a6b7c8"
branch_labels = None
depends_on = None

NEW_PERMISSIONS = [
    ("documents.download", "Allows downloading authorized document binary files."),
    ("processing.view", "Allows viewing processing jobs and operational queue metrics."),
    ("processing.manage", "Allows managing processing operations."),
    ("processing.retry", "Allows retrying eligible failed processing jobs."),
]


def upgrade() -> None:
    # 1. Add published_version_id to documents
    op.add_column(
        "documents",
        sa.Column(
            "published_version_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_documents_published_version_id",
        "documents",
        ["published_version_id"],
    )
    op.create_foreign_key(
        "fk_documents_published_version_id",
        "documents",
        "document_versions",
        ["published_version_id"],
        ["id"],
        ondelete="SET NULL",
        use_alter=True,
    )

    # 2. Backfill published_version_id for valid published documents
    op.execute(
        """
        UPDATE documents d
        SET published_version_id = d.current_version_id
        WHERE d.approval_status = 'published'
          AND d.current_version_id IS NOT NULL
          AND EXISTS (
              SELECT 1 FROM document_versions v
              WHERE v.id = d.current_version_id
                AND v.approval_status IN ('approved', 'published', 'indexed')
          );
        """
    )

    # 3. Seed new permissions
    for name, description in NEW_PERMISSIONS:
        op.execute(
            sa.text(
                """
                INSERT INTO permissions (id, name, description, created_at)
                VALUES (gen_random_uuid(), :name, :description, NOW())
                ON CONFLICT (name) DO NOTHING;
                """
            ).bindparams(name=name, description=description)
        )

    # 4. Map new permissions to owner and admin system roles across all organizations
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT r.id, p.id
        FROM organization_roles r
        CROSS JOIN permissions p
        WHERE r.name IN ('owner', 'admin')
          AND r.is_system IS TRUE
          AND p.name IN ('documents.download', 'processing.view', 'processing.manage', 'processing.retry')
        ON CONFLICT DO NOTHING;
        """
    )


def downgrade() -> None:
    # 1. Unmap new permissions from role_permissions
    op.execute(
        """
        DELETE FROM role_permissions
        WHERE permission_id IN (
            SELECT id FROM permissions
            WHERE name IN ('documents.download', 'processing.view', 'processing.manage', 'processing.retry')
        );
        """
    )

    # 2. Delete new permissions
    op.execute(
        """
        DELETE FROM permissions
        WHERE name IN ('documents.download', 'processing.view', 'processing.manage', 'processing.retry');
        """
    )

    # 3. Drop constraint, index, and column from documents
    op.drop_constraint("fk_documents_published_version_id", "documents", type_="foreignkey")
    op.drop_index("ix_documents_published_version_id", table_name="documents")
    op.drop_column("documents", "published_version_id")
