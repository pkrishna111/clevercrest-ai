"""Pydantic v2 schemas for department management.

Design rules enforced here, matching `app/schemas/rbac.py` and
`app/schemas/member.py`:

- The organization always comes from the URL path, never from the request body.
- Write models forbid unknown fields, so a client cannot smuggle a server-owned
  value (`organization_id`, `department_id`, `status`) past validation.
- Responses expose exactly the identity the UI needs. No ORM relationship objects.
- `DepartmentStatus` is exposed as a lowercase string in every response, matching
  the ORM enum's `.value`.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


DEPARTMENT_NAME_MAX_LENGTH = 255
DEPARTMENT_DESCRIPTION_MAX_LENGTH = 2000

# Accepted lifecycle statuses, mirroring DepartmentStatus exactly.
DepartmentStatusValue = str


def _validate_name(value: str) -> str:
    if not value or not value.strip():
        raise ValueError("Department name cannot be empty.")

    return value.strip()


class DepartmentResponse(BaseModel):
    """One department within an organization."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    name: str
    description: str | None
    status: str
    created_at: datetime
    updated_at: datetime
    member_count: int = 0


class DepartmentDetailResponse(DepartmentResponse):
    """A department together with its member count."""

    member_count: int = 0


class DepartmentListResponse(BaseModel):
    """Every department in the organization, including inactive ones."""

    departments: list[DepartmentResponse]


class DepartmentMutationResponse(BaseModel):
    """Returned by create, update and status transitions.

    `detail` states the outcome in words so the frontend never has to infer
    success from an empty body, and always returns the refreshed department so
    the list can update from the same response that confirmed the change.
    """

    message: str
    department: DepartmentDetailResponse | None = None


class DepartmentCreate(BaseModel):
    """Create a new department.

    `organization_id` and `status` are server-controlled and intentionally
    absent from this contract so they cannot be set from the client.
    """

    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
    )

    name: str = Field(
        min_length=1,
        max_length=DEPARTMENT_NAME_MAX_LENGTH,
    )
    description: str | None = Field(
        default=None,
        max_length=DEPARTMENT_DESCRIPTION_MAX_LENGTH,
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _validate_name(value)

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        if value is None:
            return None

        trimmed = value.strip()

        return trimmed or None


class DepartmentUpdate(BaseModel):
    """Partially update a department.

    Omitted fields are left untouched. `description` may be explicitly set to
    null to clear it.
    """

    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
    )

    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=DEPARTMENT_NAME_MAX_LENGTH,
    )
    description: str | None = Field(
        default=None,
        max_length=DEPARTMENT_DESCRIPTION_MAX_LENGTH,
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None

        return _validate_name(value)

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        if value is None:
            return None

        trimmed = value.strip()

        return trimmed or None


class DepartmentStatusUpdate(BaseModel):
    """Transition a department between active and inactive."""

    model_config = ConfigDict(extra="forbid")

    status: DepartmentStatusValue = Field(
        description="The department status to apply.",
    )


class DepartmentMemberResponse(BaseModel):
    """One organization membership assigned to a department."""

    model_config = ConfigDict(from_attributes=True)

    membership_id: UUID
    user_id: UUID
    email: str | None = None
    first_name: str
    last_name: str | None
    role_id: UUID
    role_name: str
    role_is_system: bool
    membership_status: str
    joined_at: datetime
    is_email_verified: bool | None = None
    is_primary: bool = False


class DepartmentMemberListResponse(BaseModel):
    """Every membership assigned to a department."""

    members: list[DepartmentMemberResponse]


class DepartmentMemberAssignment(BaseModel):
    """Assign an existing organization membership to a department.

    The organization membership is identified by its **membership** id, the same
    id the Members UI returns. The service layer validates that the membership
    belongs to the department's organization before insert.
    """

    model_config = ConfigDict(extra="forbid")

    organization_membership_id: UUID