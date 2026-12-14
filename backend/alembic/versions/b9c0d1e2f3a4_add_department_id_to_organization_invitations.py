"""add department_id to organization_invitations

Revision ID: b9c0d1e2f3a4
Revises: a8b9c0d1e2f3
Create Date: 2026-11-23 16:49:00.000000

What this migration does
------------------------
1. Adds `department_id` nullable UUID column to `organization_invitations`, referencing `departments(id)` on delete SET NULL.
2. Creates an index on `organization_invitations(department_id)`.
"""

from alembic import op
import sqlalchemy as sa


revision = "b9c0d1e2f3a4"
down_revision = "a8b9c0d1e2f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "organization_invitations",
        sa.Column(
            "department_id",
            sa.Uuid(),
            sa.ForeignKey("departments.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_organization_invitations_department_id",
        "organization_invitations",
        ["department_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_organization_invitations_department_id",
        table_name="organization_invitations",
    )
    op.drop_column("organization_invitations", "department_id")
