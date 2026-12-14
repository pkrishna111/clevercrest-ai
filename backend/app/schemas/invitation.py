"""Pydantic v2 schemas for organization invitations.

An invitation is created by someone holding `members.manage`, addressed to an
email address, and carries the authoritative `organization_role_id` that the
membership will receive on acceptance. The legacy
`OrganizationInvitationRole` enum cannot express a custom role and is never part
of this contract.

Token handling
--------------
The raw invitation token exists in exactly two places: the emailed URL and the
request body of the acceptance call. It is never persisted and never returned by
any endpoint, so no response schema has a field for it. `token_hash` is a
server-internal detail and is not exposed either.
"""

import re
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


# Deliberately stricter than the `"@" in value` check the auth schemas use: an
# invitation is addressed to a stranger, so a malformed address would silently
# become an undeliverable pending invitation that then blocks a retry with 409.
# Requires a non-empty local part, a non-empty domain with a dot, and no
# whitespace anywhere.
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$")


# Derived for the client so the UI can render one pending/accepted/revoked/
# expired label without reimplementing the precedence rules. Derived values are
# not stored: `state` is computed from the timestamps on every read.
InvitationState = str


class InvitationCreate(BaseModel):
    """Invite one email address into the organization with a chosen role."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
    )

    email: str = Field(
        min_length=3,
        max_length=320,
    )

    role_id: UUID

    department_id: UUID | None = Field(
        default=None,
        description="Optional primary department ID to assign to the invited member upon acceptance.",
    )

    expires_in_days: int | None = Field(
        default=None,
        ge=1,
        description=(
            "How long the invitation stays valid. Omit to use the configured "
            "default. The value can never exceed the configured maximum, so a "
            "caller cannot mint a long-lived invitation link."
        ),
    )

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        normalized = value.lower()

        if not EMAIL_PATTERN.match(normalized):
            raise ValueError("Invalid email address.")

        return normalized


class InvitationResponse(BaseModel):
    """One invitation as the organization sees it."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    email: str
    role_id: UUID
    role_name: str
    role_is_system: bool
    department_id: UUID | None = None
    department_name: str | None = None
    invited_by_user_id: UUID | None
    invited_by_email: str | None
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime
    state: InvitationState


class InvitationListResponse(BaseModel):
    invitations: list[InvitationResponse]


class InvitationCreateResponse(BaseModel):
    """Confirmation that the invitation was created and the email was sent.

    The raw token is intentionally absent: it exists only in the emailed link.
    """

    message: str
    invitation: InvitationResponse


class InvitationRevokeResponse(BaseModel):
    message: str
    invitation: InvitationResponse


class InvitationAcceptRequest(BaseModel):
    """Accept an invitation using the raw token or an invitation_id for an authenticated user."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
    )

    token: str | None = Field(
        default=None,
        min_length=1,
        max_length=512,
    )
    invitation_id: UUID | None = None


class PendingUserInvitationResponse(BaseModel):
    """A pending invitation addressed to the authenticated user's email."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    organization_name: str
    organization_slug: str
    role_id: UUID
    role_name: str
    role_is_system: bool
    department_id: UUID | None = None
    department_name: str | None = None
    invited_by_email: str | None
    expires_at: datetime
    created_at: datetime


class PendingUserInvitationsListResponse(BaseModel):
    invitations: list[PendingUserInvitationResponse]


class InvitationAcceptResponse(BaseModel):
    """Outcome of accepting an invitation.

    Carries enough detail for the UI to confirm what just happened without a
    follow-up request: which organization was joined, under which role, and
    from which original join date when an existing membership was reactivated.
    """

    message: str
    organization_id: UUID
    organization_name: str
    organization_slug: str
    role_id: UUID
    role_name: str
    department_id: UUID | None = None
    department_name: str | None = None
    membership_status: str
    joined_at: datetime
    membership_reactivated: bool


class InvitationDetailsResponse(BaseModel):
    """Public details of an invitation token for landing / registration UI."""

    model_config = ConfigDict(from_attributes=True)

    organization_id: UUID
    organization_name: str
    email: str
    role_name: str
    role_is_system: bool
    department_id: UUID | None = None
    department_name: str | None = None
    expires_at: datetime
