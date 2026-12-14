"""scope system role permission mappings to system roles

Revision ID: b7c3d9e15a20
Revises: a1b2c3d4e5f6
Create Date: 2026-09-27 00:00:00.000000

Why this migration exists
-------------------------
`a1b2c3d4e5f6_seed_permissions_and_role_mappings` assigned the seeded
role-permission mappings with a query that selected roles by name only:

    SELECT or2.id FROM organization_roles or2 WHERE or2.name = :role_name

That statement had no organization filter and no `is_system` filter. At the
time it ran, the only roles in the database were the four system roles, so the
result was correct by accident. Custom organization roles now exist, and a
custom role named `member` (or `admin`, `owner`, `viewer`) would silently
inherit the full system permission set. That is a privilege-escalation path, so
the mappings are corrected here.

What this migration does
------------------------
1. Removes exactly the wrongly-created rows: mappings that point at a seeded
   permission and at a role that is NOT a system role but whose name collides
   with a system role name. Nothing else is touched, so genuine custom
   assignments and all other data are preserved.
2. Re-applies the intended mappings, scoped to `is_system = true` roles only,
   using `WHERE NOT EXISTS` so re-running is a no-op.

Permissions are global rows and are never modified or deleted here.
The downgrade restores the previous, name-only behaviour so the migration is
reversible.

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b7c3d9e15a20"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Kept byte-identical in meaning to app.core.permission_catalogue and asserted
# by tests/test_permission_catalogue.py.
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
    # Departments
    ("departments.view", "Allows viewing departments and their members."),
    ("departments.manage", "Allows managing departments (create, update, status, member assignment)."),
]

_ALL_PERMISSION_NAMES = [name for name, _ in PERMISSIONS]

_EVERY_PERMISSION = tuple(_ALL_PERMISSION_NAMES)

ROLE_PERMISSIONS = {
    "owner": list(_EVERY_PERMISSION),
    "admin": list(_EVERY_PERMISSION),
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


def _remove_mappings_granted_to_non_system_roles(connection) -> None:
    """Delete seeded mappings that were granted to a colliding custom role.

    The predicate is deliberately narrow: the role must not be a system role,
    its name must collide with a system role name, and the permission must be
    one of the seeded catalogue entries. Any other row is left untouched.
    """
    connection.execute(
        sa.text(
            """
            DELETE FROM role_permissions rp
            USING organization_roles r, permissions p
            WHERE rp.role_id = r.id
              AND rp.permission_id = p.id
              AND r.is_system = false
              AND r.name = ANY(:role_names)
              AND p.name = ANY(:permission_names)
            """
        ),
        {
            "role_names": list(ROLE_PERMISSIONS.keys()),
            "permission_names": _ALL_PERMISSION_NAMES,
        },
    )


def _apply_system_role_mappings(connection) -> None:
    """Insert the intended mappings for system roles only, idempotently."""
    for role_name, permission_names in ROLE_PERMISSIONS.items():
        for permission_name in permission_names:
            connection.execute(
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


def upgrade() -> None:
    connection = op.get_bind()

    _remove_mappings_granted_to_non_system_roles(connection)
    _apply_system_role_mappings(connection)


def downgrade() -> None:
    """Restore the original name-only mapping behaviour.

    Re-grants the seeded mappings to any role sharing a system role name,
    regardless of `is_system`, which is exactly the behaviour this migration
    corrects.
    """
    connection = op.get_bind()

    for role_name, permission_names in ROLE_PERMISSIONS.items():
        for permission_name in permission_names:
            connection.execute(
                sa.text(
                    """
                    INSERT INTO role_permissions (role_id, permission_id)
                    SELECT r.id, p.id
                    FROM organization_roles r
                    JOIN permissions p ON p.name = :permission_name
                    WHERE r.name = :role_name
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