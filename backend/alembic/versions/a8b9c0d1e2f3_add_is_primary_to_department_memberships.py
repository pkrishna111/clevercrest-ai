"""add is_primary to department_memberships

Revision ID: a8b9c0d1e2f3
Revises: f7a8b9c0d1e2
Create Date: 2026-11-21 15:40:00.000000

What this migration does
------------------------
1. Adds `is_primary` boolean column to `department_memberships` (defaults to false).
2. Deterministically backfills `is_primary = true` for each member's oldest department membership.
3. Creates a partial unique index on `department_memberships(organization_membership_id)`
   where `is_primary = true`, guaranteeing at most one primary department per organization membership.
"""

from alembic import op
import sqlalchemy as sa


revision = "a8b9c0d1e2f3"
down_revision = "f7a8b9c0d1e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Add column with server_default false
    op.add_column(
        "department_memberships",
        sa.Column(
            "is_primary",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )

    # 2. Deterministic backfill: mark oldest department membership as primary per organization_membership_id
    op.execute(
        sa.text(
            """
            WITH ranked AS (
                SELECT id,
                       ROW_NUMBER() OVER (
                           PARTITION BY organization_membership_id
                           ORDER BY created_at ASC, id ASC
                       ) as rn
                FROM department_memberships
            )
            UPDATE department_memberships
            SET is_primary = true
            FROM ranked
            WHERE department_memberships.id = ranked.id
              AND ranked.rn = 1
            """
        )
    )

    # 3. Create partial unique index
    op.create_index(
        "uq_department_memberships_one_primary_per_membership",
        "department_memberships",
        ["organization_membership_id"],
        unique=True,
        postgresql_where=sa.text("is_primary = true"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_department_memberships_one_primary_per_membership",
        table_name="department_memberships",
    )
    op.drop_column("department_memberships", "is_primary")
