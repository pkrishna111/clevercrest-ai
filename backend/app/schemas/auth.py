from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class RegisterRequest(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True,
    )

    first_name: str = Field(
        min_length=1,
        max_length=100,
    )

    last_name: str | None = Field(
        default=None,
        max_length=100,
    )

    email: str = Field(
        min_length=3,
        max_length=320,
    )

    password: str = Field(
        min_length=8,
        max_length=128,
    )

    organization_name: str | None = Field(
        default=None,
        max_length=255,
    )

    invitation_token: str | None = Field(
        default=None,
        max_length=512,
    )

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        value = value.lower()

        if "@" not in value:
            raise ValueError("Invalid email address.")

        return value

    @field_validator("first_name")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        if not value:
            raise ValueError("This field cannot be empty.")

        return value

    @model_validator(mode="after")
    def validate_org_or_invitation(self) -> "RegisterRequest":
        if not self.invitation_token and (not self.organization_name or not self.organization_name.strip()):
            raise ValueError("Organization name is required when not registering with an invitation.")
        return self

    @field_validator("last_name")
    @classmethod
    def validate_last_name(cls, value: str | None) -> str | None:
        if value == "":
            return None

        return value


class RegisterResponse(BaseModel):
    message: str

class LoginRequest(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True,
    )

    email: str = Field(
        min_length=3,
        max_length=320,
    )

    password: str = Field(
        min_length=8,
        max_length=128,
    )

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        value = value.lower()

        if "@" not in value:
            raise ValueError("Invalid email address.")

        return value


class LoginResponse(BaseModel):
    message: str

class VerifyEmailResponse(BaseModel):
    message: str

class ForgotPasswordRequest(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True,
    )

    email: str = Field(
        min_length=3,
        max_length=320,
    )

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        value = value.lower()

        if "@" not in value:
            raise ValueError("Invalid email address.")

        return value


class ForgotPasswordResponse(BaseModel):
    message: str


class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True,
    )

    token: str = Field(
        min_length=1,
        max_length=512,
    )

    password: str = Field(
        min_length=8,
        max_length=128,
    )


class ResetPasswordResponse(BaseModel):
    message: str


class CurrentUserResponse(BaseModel):
    id: str
    email: str
    first_name: str
    last_name: str | None
    is_email_verified: bool
    status: str