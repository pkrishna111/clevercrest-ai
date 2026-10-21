"""Guards the permission catalogue against drift.

`app.core.permission_catalogue` is the runtime source of truth, and the seed
migrations are self-contained by design (a migration must not import application
code). That makes duplication unavoidable, so this test asserts the two agree
exactly. If a permission is added to one place and not the other, this fails.

It also asserts the seeded system-role mappings are identical, which is what
guarantees an organization created by registration ends up with the same access
as an organization created before the seed existed.
"""

import importlib.util
import unittest
from pathlib import Path

from app.core.permission_catalogue import (
    PERMISSION_CATALOGUE,
    SYSTEM_ROLE_NAMES,
    SYSTEM_ROLE_PERMISSION_NAMES,
)


VERSIONS_DIR = Path(__file__).resolve().parents[1] / "alembic" / "versions"

SEED_MIGRATION = "a1b2c3d4e5f6_seed_permissions_and_role_mappings"
SCOPING_MIGRATION = "b7c3d9e15a20_scope_system_role_permission_mappings"
SYNC_MIGRATION = "f2a3b4c5d6e7_sync_system_role_permissions"
DOCUMENTS_MIGRATION = "a7b8c9d0e1f2_add_documents"


def load_migration_module(filename: str):
    """Load a migration file by path, since `versions` is not a package."""
    path = VERSIONS_DIR / f"{filename}.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PermissionCatalogueParityTests(unittest.TestCase):
    def test_seed_migration_declares_the_same_catalogue(self) -> None:
        module = load_migration_module(SEED_MIGRATION)

        self.assertEqual(
            sorted(module.PERMISSIONS),
            sorted(PERMISSION_CATALOGUE),
        )

    def test_seed_migration_declares_the_same_system_role_mappings(self) -> None:
        module = load_migration_module(SEED_MIGRATION)

        self.assertEqual(
            {name: sorted(values) for name, values in module.ROLE_PERMISSIONS.items()},
            {
                name: sorted(values)
                for name, values in SYSTEM_ROLE_PERMISSION_NAMES.items()
            },
        )

    def test_scoping_migration_declares_the_same_catalogue(self) -> None:
        module = load_migration_module(SCOPING_MIGRATION)

        self.assertEqual(
            sorted(module.PERMISSIONS),
            sorted(PERMISSION_CATALOGUE),
        )
        self.assertEqual(
            {name: sorted(values) for name, values in module.ROLE_PERMISSIONS.items()},
            {
                name: sorted(values)
                for name, values in SYSTEM_ROLE_PERMISSION_NAMES.items()
            },
        )

    def test_sync_migration_declares_the_same_catalogue_and_roles(self) -> None:
        module = load_migration_module(SYNC_MIGRATION)

        self.assertEqual(
            sorted(module.PERMISSIONS),
            sorted(PERMISSION_CATALOGUE),
        )
        self.assertEqual(
            {name: sorted(values) for name, values in module.ROLE_PERMISSIONS.items()},
            {
                name: sorted(values)
                for name, values in SYSTEM_ROLE_PERMISSION_NAMES.items()
            },
        )

    def test_documents_migration_declares_the_same_catalogue_and_roles(self) -> None:
        module = load_migration_module(DOCUMENTS_MIGRATION)

        self.assertEqual(
            sorted(module.PERMISSIONS),
            sorted(PERMISSION_CATALOGUE),
        )
        self.assertEqual(
            {name: sorted(values) for name, values in module.ROLE_PERMISSIONS.items()},
            {
                name: sorted(values)
                for name, values in SYSTEM_ROLE_PERMISSION_NAMES.items()
            },
        )

    def test_catalogue_names_are_dotted_lowercase_pairs(self) -> None:
        for name, _ in PERMISSION_CATALOGUE:
            resource, separator, action = name.partition(".")

            self.assertTrue(separator, f"{name} must be resource.action")
            self.assertTrue(resource, f"{name} must have a resource")
            self.assertTrue(action, f"{name} must have an action")
            self.assertEqual(name, name.lower())

    def test_catalogue_contains_no_wildcards(self) -> None:
        for name, _ in PERMISSION_CATALOGUE:
            self.assertNotIn("*", name)

    def test_catalogue_names_are_unique(self) -> None:
        names = [name for name, _ in PERMISSION_CATALOGUE]

        self.assertEqual(len(names), len(set(names)))

    def test_every_system_role_maps_only_to_catalogue_permissions(self) -> None:
        catalogue_names = {name for name, _ in PERMISSION_CATALOGUE}

        for role_name, permission_names in SYSTEM_ROLE_PERMISSION_NAMES.items():
            self.assertTrue(set(permission_names).issubset(catalogue_names))

    def test_system_role_names_match_mapping_keys(self) -> None:
        self.assertEqual(
            set(SYSTEM_ROLE_NAMES),
            set(SYSTEM_ROLE_PERMISSION_NAMES),
        )

    def test_owner_and_admin_receive_every_permission(self) -> None:
        every = {name for name, _ in PERMISSION_CATALOGUE}

        self.assertEqual(set(SYSTEM_ROLE_PERMISSION_NAMES["owner"]), every)
        self.assertEqual(set(SYSTEM_ROLE_PERMISSION_NAMES["admin"]), every)

    def test_viewer_permissions_are_a_subset_of_member_permissions(self) -> None:
        self.assertTrue(
            set(SYSTEM_ROLE_PERMISSION_NAMES["viewer"]).issubset(
                set(SYSTEM_ROLE_PERMISSION_NAMES["member"])
            )
        )


if __name__ == "__main__":
    unittest.main()