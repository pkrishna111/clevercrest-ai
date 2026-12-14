from datetime import datetime

from pydantic import BaseModel, Field


class OrganizationResponse(BaseModel):
    id: str
    name: str
    slug: str
    description: str | None
    logo_url: str | None
    status: str
    created_at: datetime
    updated_at: datetime


class OrganizationUpdateRequest(BaseModel):
    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
    )
    description: str | None = None
    logo_url: str | None = Field(
        default=None,
        max_length=500,
    )


class OrganizationSummaryResponse(BaseModel):
    """An organization the caller is a member of, plus that membership's role.

    The role is exposed as a name rather than an id because this is a
    discovery endpoint: it is how a client learns which organization id to use
    for the organization-scoped endpoints that follow.
    """

    id: str
    name: str
    slug: str
    status: str
    logo_url: str | None = None
    role_id: str
    role_name: str
    role_is_system: bool
    permissions: list[str] = Field(default_factory=list)


class OrganizationListResponse(BaseModel):
    organizations: list[OrganizationSummaryResponse]


class OrganizationSettingsResponse(BaseModel):
    settings: dict


class OrganizationSettingsUpdateRequest(BaseModel):
    settings: dict | None = Field(
        default=None,
    )


class OrganizationStatusUpdateRequest(BaseModel):
    status: str = Field(
        ...,
        pattern="^(active|inactive|suspended)$",
    )
