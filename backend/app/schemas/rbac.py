"""Pydantic v2 schemas for organization roles and the global permission catalogue.

Design rules enforced here:

- `is_system` is server-controlled. It appears only on response models and is
  never accepted from a client, so a caller cannot promote a custom role to a
  system role or demote a system role.
- `id` and `organization_id` are never accepted from a client on write models.
- Write models forbid unknown fields, so a typo or an attempt to smuggle
  server-owned fields fails loudly with 422 instead of being silently ignored.
- Update models are partial: use `model_fields_set` to distinguish "omitted"
  from "explicitly set to null".
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


ROLE_NAME_MAX_LENGTH = 255
ROLE_DESCRIPTION_MAX_LENGTH = 2000


class PermissionResponse(BaseModel):
    """A single entry from the global permission catalogue."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str | None


class RoleResponse(BaseModel):
    """An organization role without its permission set.

    Used for list responses, where returning every permission for every role
    would repeat the same global catalogue rows once per role.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    name: str
    description: str | None
    is_system: bool
    created_at: datetime
    updated_at: datetime


class RoleDetailResponse(RoleResponse):
    """An organization role together with its resolved permissions."""

    permissions: list[PermissionResponse]


def _validate_role_name(value: str) -> str:
    if not value:
        raise ValueError("Role name cannot be empty.")

    return value


class RoleCreate(BaseModel):
    """Create a custom (non-system) role.

    The organization comes from the URL path, and `is_system` is always False
    for a role created through this endpoint.
    """

    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
    )

    name: str = Field(
        min_length=1,
        max_length=ROLE_NAME_MAX_LENGTH,
    )
    description: str | None = Field(
        default=None,
        max_length=ROLE_DESCRIPTION_MAX_LENGTH,
    )
    permissions: list[UUID] = Field(
        default_factory=list,
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_role_name(value)

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        if value is None:
            return None

        trimmed = value.strip()

        return trimmed or None

    @field_validator("permissions")
    @classmethod
    def validate_permissions(cls, value: list[UUID]) -> list[UUID]:
        # Preserve request order while removing duplicates, so a repeated id is
        # never inserted twice and never trips the composite primary key.
        unique: list[UUID] = []
        seen: set[UUID] = set()

        for permission_id in value:
            if permission_id in seen:
                continue
            seen.add(permission_id)
            unique.append(permission_id)

        return unique


class RoleUpdate(BaseModel):
    """Partially update a custom role.

    Omitted fields are left untouched. `description` may be explicitly set to
    null to clear it. `permissions` replaces the whole set when provided.
    """

    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
    )

    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=ROLE_NAME_MAX_LENGTH,
    )
    description: str | None = Field(
        default=None,
        max_length=ROLE_DESCRIPTION_MAX_LENGTH,
    )
    permissions: list[UUID] | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None

        return _validate_role_name(value)

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        if value is None:
            return None

        trimmed = value.strip()

        return trimmed or None

    @field_validator("permissions")
    @classmethod
    def validate_permissions(cls, value: list[UUID] | None) -> list[UUID] | None:
        if value is None:
            return None

        unique: list[UUID] = []
        seen: set[UUID] = set()

        for permission_id in value:
            if permission_id in seen:
                continue
            seen.add(permission_id)
            unique.append(permission_id)

        return unique


class PermissionListResponse(BaseModel):
    permissions: list[PermissionResponse]


class RoleListResponse(BaseModel):
    roles: list[RoleResponse]


class RoleMutationResponse(BaseModel):
    """Returned by create, update and delete.

    `detail` states the outcome in words so the frontend never has to infer
    success from an empty body.
    """

    message: str
    role: RoleDetailResponse | None = None