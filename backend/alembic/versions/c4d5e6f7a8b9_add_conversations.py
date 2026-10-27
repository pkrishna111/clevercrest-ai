"""add conversations table for Module 16 (Conversations)

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f7a8
Create Date: 2026-10-26 15:15:00.000000

What this migration does
------------------------
Creates the `conversations` table for private, organization-scoped user AI conversation sessions:
- id (UUID, PK)
- organization_id (FK -> organizations.id, ON DELETE CASCADE)
- user_id (FK -> users.id, ON DELETE CASCADE)
- title (VARCHAR 255, not null, default 'New Conversation')
- created_at (timestamptz, not null)
- updated_at (timestamptz, not null)
- Indexes on organization_id, user_id, created_at, updated_at
- Composite index on (organization_id, user_id, updated_at) for efficient owner listing
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "c4d5e6f7a8b9"
down_revision = "b3c4d5e6f7a8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "conversations",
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
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "title",
            sa.String(255),
            nullable=False,
            server_default=sa.text("'New Conversation'"),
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
    )

    op.create_index(
        "ix_conversations_organization_id",
        "conversations",
        ["organization_id"],
    )
    op.create_index(
        "ix_conversations_user_id",
        "conversations",
        ["user_id"],
    )
    op.create_index(
        "ix_conversations_created_at",
        "conversations",
        ["created_at"],
    )
    op.create_index(
        "ix_conversations_updated_at",
        "conversations",
        ["updated_at"],
    )
    op.create_index(
        "ix_conversations_org_user_updated",
        "conversations",
        ["organization_id", "user_id", "updated_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_conversations_org_user_updated", table_name="conversations")
    op.drop_index("ix_conversations_updated_at", table_name="conversations")
    op.drop_index("ix_conversations_created_at", table_name="conversations")
    op.drop_index("ix_conversations_user_id", table_name="conversations")
    op.drop_index("ix_conversations_organization_id", table_name="conversations")
    op.drop_table("conversations")
