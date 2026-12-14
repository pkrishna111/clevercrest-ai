"""Pydantic v2 schemas for organization member management.

Design rules enforced here, matching `app/schemas/rbac.py`:

- Write models forbid unknown fields, so a client cannot smuggle a server-owned
  value (`organization_id`, `membership_status` through the wrong endpoint, or
  the legacy `role` enum) past validation.
- The organization always comes from the URL path, never from the request body.
- Responses expose exactly the identity the Members UI needs. No password hash,
  no token hash, no verification token, no ORM relationship objects.

`MemberResponse.id` is the **membership** id, not the user id. The membership is
the row that every mutation in this module acts on, and the endpoint path
(`/members/{member_id}/role`, `/members/{member_id}/status`) uses it, so the
frontend never has to translate between two identifiers. The underlying
`user_id` is still returned because the UI displays account-level facts such as
email verification.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


# The only membership states this module can write. Deliberately a `Literal`
# rather than the ORM enum: a value outside this set must fail validation with
# 422 before any query runs, and a new enum member must not silently become an
# accepted lifecycle transition.
MembershipStatusValue = Literal["active", "suspended", "removed"]


class DepartmentAssignmentSummary(BaseModel):
    """A department assignment summary for a member."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    is_primary: bool


class MemberResponse(BaseModel):
    """One organization membership with the identity and role behind it."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    email: str | None = None
    first_name: str
    last_name: str | None
    membership_status: str
    role_id: UUID
    role_name: str
    role_is_system: bool
    joined_at: datetime
    is_email_verified: bool | None = None
    department_id: UUID | None = None
    department_name: str | None = None
    departments: list[DepartmentAssignmentSummary] = Field(default_factory=list)


class MemberDepartmentUpdate(BaseModel):
    """Assign or unassign a member's primary department."""

    model_config = ConfigDict(extra="forbid")

    department_id: UUID | None = Field(
        default=None,
        description="The primary department ID to assign, or None to unassign.",
    )


class MemberListResponse(BaseModel):
    """Every membership in the organization, including suspended and removed.

    Removal is a soft operation, so a removed member keeps a row. The list does
    not filter by status: an administrator has to be able to see who was
    removed in order to reactivate them.
    """

    members: list[MemberResponse]


class MemberRoleUpdate(BaseModel):
    """Point a membership at another organization role.

    Only `organization_role_id` is ever written. The legacy
    `OrganizationMembership.role` enum is intentionally absent from this contract
    so it cannot be set from the client.
    """

    model_config = ConfigDict(extra="forbid")

    role_id: UUID


class MemberStatusUpdate(BaseModel):
    """Move a membership between active, suspended and removed."""

    model_config = ConfigDict(extra="forbid")

    status: MembershipStatusValue = Field(
        description="The membership status to apply.",
    )


class MemberMutationResponse(BaseModel):
    """Returned by the role and status endpoints.

    `detail` states the outcome in words so the frontend never has to infer
    success from an empty body, and always returns the refreshed member so the
    table can update from the same response that confirmed the change.
    """

    message: str
    member: MemberResponse