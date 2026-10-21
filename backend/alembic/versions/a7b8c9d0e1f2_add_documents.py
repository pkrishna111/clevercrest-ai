"""add documents and document_versions tables

Revision ID: a7b8c9d0e1f2
Revises: f2a3b4c5d6e7
Create Date: 2026-10-16 12:00:00.000000

What this migration does
------------------------
1. Creates the `document_status` enum type ('active', 'archived') idempotently.
2. Creates the `documents` table with:
   - id (UUID, primary key)
   - organization_id (FK -> organizations.id, ON DELETE CASCADE)
   - collection_id (FK -> collections.id, ON DELETE RESTRICT)
   - created_by_user_id (FK -> users.id, ON DELETE SET NULL, nullable)
   - name (VARCHAR 255, not null)
   - file_type (VARCHAR 50, not null)
   - description (TEXT, nullable)
   - tags (JSON array of strings, default '[]')
   - language (VARCHAR 10, default 'en')
   - status (document_status enum: active/archived, default active)
   - current_version_id (FK -> document_versions.id, ON DELETE SET NULL, use_alter=True)
   - current_version_number (INTEGER, default 1)
   - created_at / updated_at (timestamptz)
   - expiry (timestamptz, nullable)
   - indexes on organization_id, collection_id, created_by_user_id, name, and status
3. Creates the `document_versions` table with:
   - id (UUID, primary key)
   - document_id (FK -> documents.id, ON DELETE CASCADE)
   - version_number (INTEGER, not null)
   - file_location (VARCHAR 500, not null, stores opaque storage key)
   - file_name (VARCHAR 255, not null, original sanitized filename)
   - file_size_bytes (BIGINT, not null)
   - file_type (VARCHAR 50, not null)
   - mime_type (VARCHAR 150, not null)
   - checksum (VARCHAR 64, not null, SHA-256 hex digest)
   - uploaded_by (FK -> users.id, ON DELETE SET NULL, nullable)
   - created_at (timestamptz)
   - metadata_snapshot (JSON, nullable)
   - UNIQUE (document_id, version_number) named uq_document_versions_document_version
   - indexes on document_id and uploaded_by
4. Ensures `documents.manage` is seeded into `permissions` and mapped to owner/admin roles.
"""

import uuid
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "a7b8c9d0e1f2"
down_revision = "f2a3b4c5d6e7"
branch_labels = None
depends_on = None

PERMISSIONS = [
    ("organization.view", "Allows viewing organization details and profile."),
    ("organization.manage", "Allows managing organization settings and configuration."),
    ("members.view", "Allows viewing organization members and their roles."),
    ("members.manage", "Allows managing organization members (invite, remove, change roles)."),
    ("roles.view", "Allows viewing organization roles and their permission assignments."),
    ("roles.manage", "Allows managing organization roles and permission assignments."),
    ("documents.view", "Allows viewing documents within the organization."),
    ("documents.manage", "Allows managing documents (upload, update, replace, archive, delete)."),
    ("documents.upload", "Allows uploading new documents."),
    ("documents.delete", "Allows deleting documents."),
    ("documents.review", "Allows reviewing documents (e.g., review workflow)."),
    ("documents.approve", "Allows approving documents."),
    ("documents.reject", "Allows rejecting documents."),
    ("collections.view", "Allows viewing collections within the organization."),
    ("collections.manage", "Allows managing collections (create, edit, delete)."),
    ("audit_logs.view", "Allows viewing audit logs for the organization."),
    ("settings.view", "Allows viewing organization settings."),
    ("settings.manage", "Allows managing organization settings."),
    ("departments.view", "Allows viewing departments and their members."),
    ("departments.manage", "Allows managing departments (create, update, status, member assignment)."),
]

_ALL_PERMISSION_NAMES = [name for name, _ in PERMISSIONS]
_EVERY_PERMISSION = list(_ALL_PERMISSION_NAMES)

ROLE_PERMISSIONS = {
    "owner": _EVERY_PERMISSION,
    "admin": _EVERY_PERMISSION,
    "member": [
        "organization.view",
        "members.view",
        "roles.view",
        "documents.view",
        "collections.view",
        "settings.view",
        "departments.view",
    ],
    "viewer": [
        "organization.view",
        "documents.view",
        "collections.view",
        "departments.view",
    ],
}


def upgrade() -> None:
    # 1. Create enum type idempotently
    op.execute(
        sa.text(
            "DO $$ BEGIN "
            "IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'document_status') THEN "
            "CREATE TYPE document_status AS ENUM ('active', 'archived'); "
            "END IF; "
            "END $$;"
        )
    )

    document_status = postgresql.ENUM(
        "active", "archived", name="document_status", create_type=False
    )

    # 2. Create documents table (without current_version_id FK initially)
    op.create_table(
        "documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("collection_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("file_type", sa.String(length=50), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("tags", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
        sa.Column("language", sa.String(length=10), nullable=False, server_default="en"),
        sa.Column("status", document_status, nullable=False, server_default="active"),
        sa.Column("current_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("current_version_number", sa.Integer(), nullable=False, server_default="1"),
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
        sa.Column("expiry", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_documents_organization_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["collection_id"],
            ["collections.id"],
            name="fk_documents_collection_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name="fk_documents_created_by_user_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_documents"),
    )

    op.create_index(
        "ix_documents_organization_id", "documents", ["organization_id"], unique=False
    )
    op.create_index(
        "ix_documents_collection_id", "documents", ["collection_id"], unique=False
    )
    op.create_index(
        "ix_documents_created_by_user_id", "documents", ["created_by_user_id"], unique=False
    )
    op.create_index("ix_documents_name", "documents", ["name"], unique=False)
    op.create_index("ix_documents_status", "documents", ["status"], unique=False)

    # 3. Create document_versions table
    op.create_table(
        "document_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("file_location", sa.String(length=500), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("file_type", sa.String(length=50), nullable=False),
        sa.Column("mime_type", sa.String(length=150), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("uploaded_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("metadata_snapshot", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name="fk_document_versions_document_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by"],
            ["users.id"],
            name="fk_document_versions_uploaded_by",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_versions"),
        sa.UniqueConstraint(
            "document_id", "version_number", name="uq_document_versions_document_version"
        ),
    )

    op.create_index(
        "ix_document_versions_document_id",
        "document_versions",
        ["document_id"],
        unique=False,
    )
    op.create_index(
        "ix_document_versions_uploaded_by",
        "document_versions",
        ["uploaded_by"],
        unique=False,
    )

    # 4. Add circular FK from documents.current_version_id to document_versions.id
    op.create_foreign_key(
        "fk_documents_current_version_id",
        "documents",
        "document_versions",
        ["current_version_id"],
        ["id"],
        ondelete="SET NULL",
        use_alter=True,
    )

    # 5. Synchronize permissions catalogue and system role permissions
    bind = op.get_bind()

    # Insert any missing permissions
    for name, description in PERMISSIONS:
        bind.execute(
            sa.text(
                "INSERT INTO permissions (id, name, description, created_at) "
                "VALUES (:id, :name, :description, now()) "
                "ON CONFLICT (name) DO UPDATE SET description = EXCLUDED.description;"
            ),
            {"id": str(uuid.uuid4()), "name": name, "description": description},
        )

    # Synchronize all system roles across all organizations idempotently
    for role_name, permission_names in ROLE_PERMISSIONS.items():
        for permission_name in permission_names:
            bind.execute(
                sa.text(
                    """
                    INSERT INTO role_permissions (role_id, permission_id)
                    SELECT r.id, p.id
                    FROM organization_roles r
                    JOIN permissions p ON p.name = :permission_name
                    WHERE r.name = :role_name
                      AND r.is_system = true
                      AND NOT EXISTS (
                          SELECT 1
                          FROM role_permissions existing
                          WHERE existing.role_id = r.id
                            AND existing.permission_id = p.id
                      )
                    """
                ),
                {
                    "permission_name": permission_name,
                    "role_name": role_name,
                },
            )


def downgrade() -> None:
    # Drop circular FK first
    op.drop_constraint("fk_documents_current_version_id", "documents", type_="foreignkey")

    op.drop_index("ix_document_versions_uploaded_by", table_name="document_versions")
    op.drop_index("ix_document_versions_document_id", table_name="document_versions")
    op.drop_table("document_versions")

    op.drop_index("ix_documents_status", table_name="documents")
    op.drop_index("ix_documents_name", table_name="documents")
    op.drop_index("ix_documents_created_by_user_id", table_name="documents")
    op.drop_index("ix_documents_collection_id", table_name="documents")
    op.drop_index("ix_documents_organization_id", table_name="documents")
    op.drop_table("documents")

    op.execute(sa.text("DROP TYPE IF EXISTS document_status;"))
