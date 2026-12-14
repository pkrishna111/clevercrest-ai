"""add collections table

Revision ID: e1f2a3b4c5d6
Revises: d8e9f0a1b2c3
Create Date: 2026-10-15 00:00:00.000000

What this migration does
------------------------
1. Creates the `collection_status` enum type ('active', 'archived') idempotently.
2. Creates the `collection_visibility` enum type ('private', 'internal', 'public') idempotently.
3. Creates the `collections` table with:
   - id (UUID, primary key)
   - organization_id (FK -> organizations.id, ON DELETE CASCADE)
   - name (VARCHAR 255, not null)
   - description (TEXT, nullable)
   - owner_id (FK -> users.id, ON DELETE RESTRICT)
   - department_id (FK -> departments.id, ON DELETE SET NULL, nullable)
   - tags (JSON array of strings, default '[]')
   - status (collection_status enum: active/archived, default active)
   - visibility (collection_visibility enum: private/internal/public, default internal)
   - created_at / updated_at (timestamptz)
   - UNIQUE (organization_id, name) named uq_collections_organization_name
   - indexes on organization_id, owner_id, and department_id

Tenant boundary
---------------
Every collection row carries an organization_id foreign key. A collection
cannot exist outside an organization, and no endpoint may reference a
collection that belongs to a different organization than the caller's
membership.

Access rule
-----------
Collection membership or grouping does NOT grant access to documents, vector
search, or AI retrieval on its own. Access is decided by role and permissions.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "e1f2a3b4c5d6"
down_revision = "d8e9f0a1b2c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "DO $$ BEGIN "
            "IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'collection_status') THEN "
            "CREATE TYPE collection_status AS ENUM ('active', 'archived'); "
            "END IF; "
            "IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'collection_visibility') THEN "
            "CREATE TYPE collection_visibility AS ENUM ('private', 'internal', 'public'); "
            "END IF; "
            "END $$;"
        )
    )

    collection_status = postgresql.ENUM(
        "active", "archived", name="collection_status", create_type=False
    )
    collection_visibility = postgresql.ENUM(
        "private", "internal", "public", name="collection_visibility", create_type=False
    )

    op.create_table(
        "collections",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "department_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column(
            "tags",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'::json"),
        ),
        sa.Column(
            "status",
            collection_status,
            nullable=False,
            server_default="active",
        ),
        sa.Column(
            "visibility",
            collection_visibility,
            nullable=False,
            server_default="internal",
        ),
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
        sa.PrimaryKeyConstraint("id", name="pk_collections"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_collections_organization_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            name="fk_collections_owner_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["departments.id"],
            name="fk_collections_department_id",
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "name",
            name="uq_collections_organization_name",
        ),
    )

    op.create_index(
        "ix_collections_organization_id",
        "collections",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        "ix_collections_owner_id",
        "collections",
        ["owner_id"],
        unique=False,
    )
    op.create_index(
        "ix_collections_department_id",
        "collections",
        ["department_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_collections_department_id", table_name="collections")
    op.drop_index("ix_collections_owner_id", table_name="collections")
    op.drop_index("ix_collections_organization_id", table_name="collections")
    op.drop_table("collections")
    op.execute("DROP TYPE IF EXISTS collection_visibility")
    op.execute("DROP TYPE IF EXISTS collection_status")
