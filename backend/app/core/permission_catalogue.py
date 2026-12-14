"""Single source of truth for the CleverCrest permission catalogue.

The permission catalogue is a GLOBAL definition set: `Permission` rows are not
owned by any organization. Organizations only map those global permissions onto
their own roles through `role_permissions`.

Why this module exists
----------------------
The catalogue used to be declared twice: once inside the Alembic seed migration
``a1b2c3d4e5f6_seed_permissions_and_role_mappings`` and once inside
``app.services.auth_service``. That duplication meant a permission added to one
copy silently failed to reach organizations created through the other path.

This module is now the authoritative runtime definition:

- ``app.services.auth_service`` imports from here when provisioning a new
  organization.
- ``app.services.rbac_service`` imports from here when validating that a
  requested permission exists.
- ``tests/test_permission_catalogue.py`` asserts that the historical seed
  migration still declares exactly the same catalogue, so the two can never
  drift apart again.

Migrations remain self-contained by design (a migration must not import
application code, because it has to keep working against historical schemas).
The parity test is what protects that duplication.

No wildcard permissions exist. Every permission is an explicit leaf key of the
form ``<resource>.<action>``.
"""

from types import MappingProxyType


# The four roles every organization receives at creation time. These names are
# reserved: a custom role may not reuse one of them, because role names are
# unique per organization and the seeded mappings are keyed by these names.
SYSTEM_ROLE_NAMES: tuple[str, ...] = (
    "owner",
    "admin",
    "member",
    "viewer",
)


# (name, description) for every permission in the catalogue.
PERMISSION_CATALOGUE: tuple[tuple[str, str], ...] = (
        # Organization
        ("organization.view", "Allows viewing organization details and profile."),
        ("organization.manage", "Allows managing organization settings and configuration."),
        # Members
        ("members.view", "Allows viewing organization members and their roles."),
        ("members.manage", "Allows managing organization members (invite, remove, change roles)."),
        # Roles
        ("roles.view", "Allows viewing organization roles and their permission assignments."),
        ("roles.manage", "Allows managing organization roles and permission assignments."),
        # Documents
        ("documents.view", "Allows viewing documents within the organization."),
        ("documents.manage", "Allows managing documents (upload, update, replace, archive, delete)."),
        ("documents.upload", "Allows uploading new documents."),
        ("documents.delete", "Allows deleting documents."),
        ("documents.download", "Allows downloading authorized document binary files."),
        ("documents.review", "Allows reviewing documents (e.g., review workflow)."),
        ("documents.approve", "Allows approving documents."),
        ("documents.reject", "Allows rejecting documents."),
        # Processing & Operations
        ("processing.view", "Allows viewing processing jobs and operational queue metrics."),
        ("processing.manage", "Allows managing processing operations."),
        ("processing.retry", "Allows retrying eligible failed processing jobs."),
        # Collections
        ("collections.view", "Allows viewing collections within the organization."),
        ("collections.manage", "Allows managing collections (create, edit, delete)."),
        # Audit
        ("audit_logs.view", "Allows viewing audit logs for the organization."),
        # Settings
        ("settings.view", "Allows viewing organization settings."),
        ("settings.manage", "Allows managing organization settings."),
        # Departments
        ("departments.view", "Allows viewing departments and their members."),
        ("departments.manage", "Allows managing departments (create, update, status, member assignment)."),
    )


def _build_permission_names() -> frozenset[str]:
    return frozenset(name for name, _ in PERMISSION_CATALOGUE)


def _build_permission_descriptions() -> MappingProxyType[str, str]:
    return MappingProxyType({name: description for name, description in PERMISSION_CATALOGUE})


PERMISSION_NAMES: frozenset[str] = _build_permission_names()

PERMISSION_DESCRIPTIONS: MappingProxyType[str, str] = _build_permission_descriptions()


def _build_system_role_permissions() -> MappingProxyType[str, tuple[str, ...]]:
    every_permission = tuple(name for name, _ in PERMISSION_CATALOGUE)

    return MappingProxyType(
        {
            "owner": every_permission,
            "admin": tuple(
                p for p in every_permission
                if p not in ("organization.manage", "roles.manage")
            ),
            "member": (
                "organization.view",
                "members.view",
                "documents.view",
                "collections.view",
                "settings.view",
                "departments.view",
            ),
            "viewer": (
                "organization.view",
                "members.view",
                "documents.view",
                "collections.view",
                "departments.view",
            ),
        }
    )


SYSTEM_ROLE_PERMISSION_NAMES: MappingProxyType[str, tuple[str, ...]] = (
    _build_system_role_permissions()
)


def is_system_role_name(name: str) -> bool:
    """Whether `name` is one of the four reserved system role names."""
    return name in SYSTEM_ROLE_NAMES


def is_known_permission(name: str) -> bool:
    """Whether `name` exists in the global permission catalogue."""
    return name in PERMISSION_NAMES