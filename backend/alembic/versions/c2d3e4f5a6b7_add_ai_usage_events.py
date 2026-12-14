"""add ai_usage_events ledger table

Revision ID: c2d3e4f5a6b7
Revises: b9c0d1e2f3a4
Create Date: 2026-12-14 17:50:00.000000

What this migration does
------------------------
1. Creates the additive `ai_usage_events` table for Owner-only AI usage analytics.
2. Adds tenant-scoped foreign keys (CASCADE on organization deletion, SET NULL on
   user/department/conversation/message deletion to preserve historical analytics).
3. Adds composite query indexes and a partial unique index for idempotent chat turns.
"""

from alembic import op
import sqlalchemy as sa


revision = "c2d3e4f5a6b7"
down_revision = "b9c0d1e2f3a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_usage_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "department_id",
            sa.Uuid(),
            sa.ForeignKey("departments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("department_name_snapshot", sa.String(length=255), nullable=True),
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            sa.ForeignKey("conversations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "message_id",
            sa.Uuid(),
            sa.ForeignKey("messages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("operation_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model_name", sa.String(length=255), nullable=False),
        sa.Column("provider_request_id", sa.String(length=255), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("total_tokens", sa.Integer(), nullable=True),
        sa.Column("usage_source", sa.String(length=32), nullable=False),
        sa.Column("estimated_cost_usd", sa.Numeric(precision=14, scale=8), nullable=True),
        sa.Column("currency", sa.String(length=8), server_default="USD", nullable=False),
        sa.Column("input_price_per_1m_tokens", sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column("output_price_per_1m_tokens", sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column("cost_status", sa.String(length=32), nullable=False),
        sa.Column("pricing_version", sa.String(length=64), nullable=True),
        sa.Column("pricing_effective_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_ai_usage_events_organization_id"), "ai_usage_events", ["organization_id"])
    op.create_index(op.f("ix_ai_usage_events_user_id"), "ai_usage_events", ["user_id"])
    op.create_index(op.f("ix_ai_usage_events_department_id"), "ai_usage_events", ["department_id"])
    op.create_index(op.f("ix_ai_usage_events_operation_type"), "ai_usage_events", ["operation_type"])
    op.create_index(op.f("ix_ai_usage_events_status"), "ai_usage_events", ["status"])
    op.create_index(op.f("ix_ai_usage_events_provider"), "ai_usage_events", ["provider"])
    op.create_index(op.f("ix_ai_usage_events_created_at"), "ai_usage_events", ["created_at"])
    op.create_index(
        "ix_ai_usage_events_org_created",
        "ai_usage_events",
        ["organization_id", "created_at"],
    )
    op.create_index(
        "ix_ai_usage_events_org_dept_created",
        "ai_usage_events",
        ["organization_id", "department_id", "created_at"],
    )
    op.create_index(
        "ix_ai_usage_events_org_provider_model_created",
        "ai_usage_events",
        ["organization_id", "provider", "model_name", "created_at"],
    )
    op.create_index(
        "ix_ai_usage_events_org_user_created",
        "ai_usage_events",
        ["organization_id", "user_id", "created_at"],
    )
    op.create_index(
        "uq_ai_usage_events_idempotent_success",
        "ai_usage_events",
        ["organization_id", "conversation_id", "idempotency_key", "operation_type"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL AND status = 'success'"),
    )


def downgrade() -> None:
    op.drop_index("uq_ai_usage_events_idempotent_success", table_name="ai_usage_events")
    op.drop_index("ix_ai_usage_events_org_user_created", table_name="ai_usage_events")
    op.drop_index("ix_ai_usage_events_org_provider_model_created", table_name="ai_usage_events")
    op.drop_index("ix_ai_usage_events_org_dept_created", table_name="ai_usage_events")
    op.drop_index("ix_ai_usage_events_org_created", table_name="ai_usage_events")
    op.drop_index(op.f("ix_ai_usage_events_created_at"), table_name="ai_usage_events")
    op.drop_index(op.f("ix_ai_usage_events_provider"), table_name="ai_usage_events")
    op.drop_index(op.f("ix_ai_usage_events_status"), table_name="ai_usage_events")
    op.drop_index(op.f("ix_ai_usage_events_operation_type"), table_name="ai_usage_events")
    op.drop_index(op.f("ix_ai_usage_events_department_id"), table_name="ai_usage_events")
    op.drop_index(op.f("ix_ai_usage_events_user_id"), table_name="ai_usage_events")
    op.drop_index(op.f("ix_ai_usage_events_organization_id"), table_name="ai_usage_events")
    op.drop_table("ai_usage_events")
