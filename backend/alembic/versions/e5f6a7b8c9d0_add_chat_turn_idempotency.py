"""add chat_turn_idempotency table for Module 18 (AI Chat)

Revision ID: e5f6a7b8c9d0
Revises: d5e6f7a8b9c0
Create Date: 2026-10-26 21:30:00.000000

What this migration does
------------------------
Creates the `chat_turn_idempotency` table for guaranteed turn idempotency,
retry safety, concurrency controls, and failure tracking:
- id (UUID, PK)
- conversation_id (FK -> conversations.id, ON DELETE CASCADE)
- idempotency_key (VARCHAR 128, not null)
- request_hash (VARCHAR 64, not null)
- user_message_id (FK -> messages.id, ON DELETE CASCADE)
- assistant_message_id (FK -> messages.id, ON DELETE SET NULL, nullable)
- status (VARCHAR 32, not null: 'pending', 'completed', 'failed')
- response_payload (JSON, nullable)
- created_at (timestamptz, not null)
- updated_at (timestamptz, not null)
- Unique constraint on (conversation_id, idempotency_key)
- Lookup index on (conversation_id, idempotency_key)
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "e5f6a7b8c9d0"
down_revision = "d5e6f7a8b9c0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_turn_idempotency",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "idempotency_key",
            sa.String(128),
            nullable=False,
        ),
        sa.Column(
            "request_hash",
            sa.String(64),
            nullable=False,
        ),
        sa.Column(
            "user_message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "assistant_message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("messages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "status",
            sa.String(32),
            nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "response_payload",
            sa.JSON(),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "conversation_id",
            "idempotency_key",
            name="uq_chat_turn_conversation_idempotency",
        ),
    )
    op.create_index(
        "ix_chat_turn_idempotency_lookup",
        "chat_turn_idempotency",
        ["conversation_id", "idempotency_key"],
    )
    op.create_index(
        "ix_chat_turn_idempotency_conversation_id",
        "chat_turn_idempotency",
        ["conversation_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_chat_turn_idempotency_conversation_id", table_name="chat_turn_idempotency")
    op.drop_index("ix_chat_turn_idempotency_lookup", table_name="chat_turn_idempotency")
    op.drop_table("chat_turn_idempotency")
