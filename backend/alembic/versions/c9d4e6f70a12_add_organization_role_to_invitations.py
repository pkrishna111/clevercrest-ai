"""add authoritative organization role to organization invitations

Revision ID: c9d4e6f70a12
Revises: b7c3d9e15a20
Create Date: 2026-10-04 07:10:00.000000

The legacy `organization_invitations.role` enum is `ADMIN | MEMBER | VIEWER`,
so it cannot express a custom `OrganizationRole`. Module 3 (Members) requires
invitations that can offer any role in the organization, including custom roles
created through RBAC, so the invitation now carries the same authoritative
`organization_role_id` foreign key that `organization_memberships` already uses.

Existing rows are backfilled by mapping the legacy enum onto the organization's
system role of the same name (`admin`, `member`, `viewer`). Every organization
receives those three system roles from `1816d04d00b4` and from
`app.services.auth_service.register_user`, so the backfill resolves for every
row; the NOT NULL constraint then makes any future gap a loud failure rather
than a silent NULL.

The legacy `role` column is deliberately left in place and NOT NULL: it is not
read by any new code path, and dropping it is a separate schema change.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c9d4e6f70a12"
down_revision: Union[str, Sequence[str], None] = "b7c3d9e15a20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


CONSTRAINT_NAME = "fk_organization_invitations_organization_role_id"
INDEX_NAME = "ix_organization_invitations_organization_role_id"


def upgrade() -> None:
    op.add_column(
        "organization_invitations",
        sa.Column("organization_role_id", sa.Uuid(), nullable=True),
    )
    op.create_index(
        op.f(INDEX_NAME),
        "organization_invitations",
        ["organization_role_id"],
        unique=False,
    )

    # Map each existing invitation onto the organization-scoped system role whose
    # name matches its legacy enum value.
    op.get_bind().execute(
        sa.text(
            """
            UPDATE organization_invitations oi
            SET organization_role_id = (
                SELECT orr.id
                FROM organization_roles orr
                WHERE orr.organization_id = oi.organization_id
                  AND orr.name = LOWER(oi.role::text)
            )
            """
        )
    )

    op.alter_column(
        "organization_invitations",
        "organization_role_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )

    op.create_foreign_key(
        CONSTRAINT_NAME,
        "organization_invitations",
        "organization_roles",
        ["organization_role_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(
        CONSTRAINT_NAME,
        "organization_invitations",
        type_="foreignkey",
    )
    op.drop_index(
        op.f(INDEX_NAME),
        table_name="organization_invitations",
    )
    op.drop_column("organization_invitations", "organization_role_id")