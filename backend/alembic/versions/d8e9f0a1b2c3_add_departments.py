"""add departments and department memberships

Revision ID: d8e9f0a1b2c3
Revises: b7c3d9e15a20
Create Date: 2026-10-08 00:00:00.000000

What this migration does
------------------------
1. Creates the `departments` table with:
   - id (UUID, primary key)
   - organization_id (FK -> organizations.id, ON DELETE CASCADE)
   - name (VARCHAR 255, not null)
   - description (TEXT, nullable)
   - status (department_status enum: active/inactive, default active)
   - created_at / updated_at (timestamptz)
   - UNIQUE (organization_id, name) named uq_departments_organization_name
   - index on organization_id

2. Creates the `department_memberships` association table with:
   - id (UUID, primary key)
   - department_id (FK -> departments.id, ON DELETE CASCADE)
   - organization_membership_id (FK -> organization_memberships.id, ON DELETE CASCADE)
   - created_at (timestamptz)
   - UNIQUE (department_id, organization_membership_id) named uq_department_memberships_department_membership
   - index on department_id
   - index on organization_membership_id

3. Adds the `departments` relationship on Organization.

Tenant boundary
---------------
Every department row carries an organization_id foreign key. A department
cannot exist outside an organization, and no endpoint may reference a
department that belongs to a different organization than the caller's
membership.

Department membership is purely organizational metadata: it does NOT grant
or restrict access to documents, collections, RAG resources, or any other
protected resource. That behavior is intentional for Module 5 and may be
revisited by later modules.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "d8e9f0a1b2c3"
down_revision = "c9d4e6f70a12"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "DO $$ BEGIN "
            "IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'department_status') THEN "
            "CREATE TYPE department_status AS ENUM ('active', 'inactive'); "
            "END IF; "
            "END $$;"
        )
    )

    department_status = postgresql.ENUM(
        "active", "inactive", name="department_status", create_type=False
    )

    # Create departments table
    op.create_table(
        "departments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "status",
            department_status,
            nullable=False,
            server_default="active",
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
        sa.PrimaryKeyConstraint("id", name="pk_departments"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_departments_organization_id",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "name",
            name="uq_departments_organization_name",
        ),
    )
    op.create_index(
        "ix_departments_organization_id",
        "departments",
        ["organization_id"],
    )

    # Create department_memberships association table
    op.create_table(
        "department_memberships",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "department_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "organization_membership_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id", name="pk_department_memberships"),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["departments.id"],
            name="fk_department_memberships_department_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_membership_id"],
            ["organization_memberships.id"],
            name="fk_department_memberships_organization_membership_id",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "department_id",
            "organization_membership_id",
            name="uq_department_memberships_department_membership",
        ),
    )
    op.create_index(
        "ix_department_memberships_department_id",
        "department_memberships",
        ["department_id"],
    )
    op.create_index(
        "ix_department_memberships_organization_membership_id",
        "department_memberships",
        ["organization_membership_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_department_memberships_organization_membership_id",
        table_name="department_memberships",
    )
    op.drop_index(
        "ix_department_memberships_department_id",
        table_name="department_memberships",
    )
    op.drop_table("department_memberships")

    op.drop_index(
        "ix_departments_organization_id",
        table_name="departments",
    )
    op.drop_table("departments")

    postgresql.ENUM(
        "active", "inactive", name="department_status"
    ).drop(op.get_bind(), checkfirst=True)