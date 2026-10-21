"""sync system role permissions across all organizations

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-10-15 16:55:00.000000

What this migration does
------------------------
1. Ensures all global permissions defined in the CleverCrest permission
   catalogue exist in the `permissions` table idempotently.
2. Ensures all system roles (`owner`, `admin`, `member`, `viewer`) across ALL
   existing organizations in the database have their authoritative role-permission
   mappings synchronized with the permission catalogue.
   Specifically, ensures that `departments.view`, `departments.manage`,
   `collections.view`, and `collections.manage` are present on existing system
   roles in older organizations created prior to those modules landing.
"""

import uuid
from alembic import op
import sqlalchemy as sa


revision = "f2a3b4c5d6e7"
down_revision = "e1f2a3b4c5d6"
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
    connection = op.get_bind()

    # 1. Ensure all permissions exist in permissions table
    for name, description in PERMISSIONS:
        existing = connection.execute(
            sa.text("SELECT id FROM permissions WHERE name = :name"),
            {"name": name},
        ).mappings().one_or_none()

        if existing is None:
            new_id = str(uuid.uuid4())
            connection.execute(
                sa.text(
                    """
                    INSERT INTO permissions (id, name, description, created_at)
                    VALUES (:id, :name, :description, now())
                    """
                ),
                {"id": new_id, "name": name, "description": description},
            )

    # 2. Synchronize all system roles across all organizations idempotently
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


def downgrade() -> None:
    # System role permission synchronization is idempotent and safe to preserve.
    pass
