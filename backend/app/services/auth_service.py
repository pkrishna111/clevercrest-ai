import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.permission_catalogue import (
    PERMISSION_CATALOGUE,
    PERMISSION_NAMES,
    SYSTEM_ROLE_NAMES,
    SYSTEM_ROLE_PERMISSION_NAMES,
)
from app.core.security import (
    create_access_token,
    hash_password,
    verify_password,
)
from app.core.tokens import generate_token, hash_token
from app.models.email_verification_token import EmailVerificationToken
from app.models.password_reset_token import PasswordResetToken
from app.models.organization import Organization
from app.models.organization_membership import (
    OrganizationMembership,
    OrganizationMembershipRole,
    OrganizationMembershipStatus,
)
from app.models.organization_role import OrganizationRole
from app.models.permission import Permission
from app.models.role_permission import RolePermission
from app.models.user import User, UserStatus



class RegistrationError(Exception):
    """Base exception for registration failures."""


class EmailAlreadyRegisteredError(RegistrationError):
    """Raised when an email address is already registered."""

class InvalidCredentialsError(Exception):
    """Raised when login credentials are invalid."""


class EmailNotVerifiedError(Exception):
    """Raised when a user tries to log in before verifying their email."""


class InactiveUserError(Exception):
    """Raised when an inactive user tries to log in."""


class SuspendedUserError(Exception):
    """Raised when a suspended user tries to log in."""

class EmailVerificationError(Exception):
    """Raised when an email verification token is invalid or expired."""

class PasswordResetError(Exception):
    """Raised when a password reset token is invalid or expired."""


@dataclass(frozen=True)
class RegistrationResult:
    user: User
    organization: Organization | None
    verification_token: str

@dataclass(frozen=True)
class LoginResult:
    user: User
    access_token: str

@dataclass(frozen=True)
class PasswordResetRequestResult:
    user: User
    reset_token: str


def normalize_email(email: str) -> str:
    return email.strip().lower()


def create_base_slug(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii")
    ascii_value = ascii_value.lower()

    slug = re.sub(r"[^a-z0-9]+", "-", ascii_value)
    slug = slug.strip("-")

    return slug or "organization"


def generate_unique_organization_slug(
    db: Session,
    organization_name: str,
) -> str:
    base_slug = create_base_slug(organization_name)

    candidate = base_slug
    suffix = 2

    while True:
        existing = db.scalar(
            select(Organization.id).where(
                Organization.slug == candidate,
            )
        )

        if existing is None:
            return candidate

        candidate = f"{base_slug}-{suffix}"
        suffix += 1


ROLE_NAME_TO_MEMBERSHIP_ROLE = {
    "owner": OrganizationMembershipRole.OWNER,
    "admin": OrganizationMembershipRole.ADMIN,
    "member": OrganizationMembershipRole.MEMBER,
    "viewer": OrganizationMembershipRole.VIEWER,
}

# The permission catalogue and the system role mappings live in
# `app.core.permission_catalogue`, which is the single source of truth shared
# with `app.services.rbac_service`. They used to be duplicated here and in the
# seed migration; `tests/test_permission_catalogue.py` now asserts the
# migration and this module still agree, so they cannot drift apart silently.
SYSTEM_ROLE_PERMISSIONS = SYSTEM_ROLE_PERMISSION_NAMES


def _ensure_permissions(db: Session) -> dict[str, Permission]:
    """Ensure all permissions exist and return a name->Permission mapping.

    Permissions are global rows with a unique name, so an existing row is
    always reused and never duplicated.
    """
    permission_map: dict[str, Permission] = {}

    all_permissions = PERMISSION_NAMES

    existing = db.query(Permission).filter(
        Permission.name.in_(all_permissions)
    ).all()
    existing_by_name = {p.name: p for p in existing}

    for name, description in PERMISSION_CATALOGUE:
        if name in existing_by_name:
            permission_map[name] = existing_by_name[name]
            continue

        perm = Permission(name=name, description=description)
        db.add(perm)
        db.flush()
        permission_map[name] = perm

    return permission_map


def _create_system_roles_with_permissions(
    db: Session,
    organization_id: uuid.UUID,
) -> dict[str, OrganizationRole]:
    """Create the four system roles for an organization and assign
    the Step 2 permission mappings. Returns a dict of role_name -> OrganizationRole.
    """
    permission_map = _ensure_permissions(db)

    roles: dict[str, OrganizationRole] = {}

    for role_name in SYSTEM_ROLE_NAMES:
        role = OrganizationRole(
            organization_id=organization_id,
            name=role_name,
            is_system=True,
        )
        db.add(role)
        db.flush()
        roles[role_name] = role

        for perm_name in SYSTEM_ROLE_PERMISSIONS[role_name]:
            perm = permission_map[perm_name]
            rp = RolePermission(role_id=role.id, permission_id=perm.id)
            db.add(rp)

    return roles


def register_user(
    db: Session,
    *,
    email: str,
    password: str,
    first_name: str,
    last_name: str | None,
    organization_name: str | None = None,
    invitation_token: str | None = None,
) -> RegistrationResult:
    normalized_email = normalize_email(email)

    existing_user = db.scalar(
        select(User).where(
            User.email == normalized_email,
        )
    )

    if existing_user is not None:
        raise EmailAlreadyRegisteredError(
            "An account with this email already exists."
        )

    if invitation_token:
        from app.services import invitation_service
        invitation = invitation_service.get_invitation_by_token(db, invitation_token)
        if normalize_email(invitation.email) != normalized_email:
            raise invitation_service.InvitationEmailMismatchError(
                "This invitation was issued to a different email address."
            )

        user = User(
            email=normalized_email,
            password_hash=hash_password(password),
            first_name=first_name,
            last_name=last_name,
            is_email_verified=False,
        )
        db.add(user)
        db.flush()

        raw_verification_token = generate_token()
        verification_token = EmailVerificationToken(
            user_id=user.id,
            token_hash=hash_token(raw_verification_token),
            expires_at=(
                datetime.now(timezone.utc)
                + timedelta(hours=settings.email_verification_token_expire_hours)
            ),
        )
        db.add(verification_token)

        try:
            db.commit()
        except Exception:
            db.rollback()
            raise

        db.refresh(user)

        return RegistrationResult(
            user=user,
            organization=None,
            verification_token=raw_verification_token,
        )

    if not organization_name:
        raise ValueError("Organization name is required when not registering with an invitation.")

    organization_slug = generate_unique_organization_slug(
        db,
        organization_name,
    )

    organization = Organization(
        name=organization_name,
        slug=organization_slug,
        settings={},
    )

    user = User(
        email=normalized_email,
        password_hash=hash_password(password),
        first_name=first_name,
        last_name=last_name,
        is_email_verified=False,
    )

    db.add(organization)
    db.add(user)

    db.flush()

    system_roles = _create_system_roles_with_permissions(
        db,
        organization.id,
    )
    owner_role = system_roles["owner"]

    membership = OrganizationMembership(
        user_id=user.id,
        organization_id=organization.id,
        role=OrganizationMembershipRole.OWNER,
        status=OrganizationMembershipStatus.ACTIVE,
        organization_role_id=owner_role.id,
    )

    raw_verification_token = generate_token()

    verification_token = EmailVerificationToken(
        user_id=user.id,
        token_hash=hash_token(raw_verification_token),
        expires_at=(
            datetime.now(timezone.utc)
            + timedelta(
                hours=settings.email_verification_token_expire_hours,
            )
        ),
    )

    db.add(membership)
    db.add(verification_token)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()

        raise RegistrationError(
            "Registration could not be completed."
        ) from exc
    except Exception:
        db.rollback()
        raise

    db.refresh(user)
    db.refresh(organization)

    return RegistrationResult(
        user=user,
        organization=organization,
        verification_token=raw_verification_token,
    )

def request_password_reset(
    db: Session,
    *,
    email: str,
) -> PasswordResetRequestResult | None:
    normalized_email = normalize_email(email)

    user = db.scalar(
        select(User).where(
            User.email == normalized_email,
        )
    )

    if user is None:
        return None

    raw_reset_token = generate_token()

    reset_token = PasswordResetToken(
        user_id=user.id,
        token_hash=hash_token(raw_reset_token),
        expires_at=(
            datetime.now(timezone.utc)
            + timedelta(
                minutes=settings.password_reset_token_expire_minutes,
            )
        ),
    )

    db.add(reset_token)

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(user)

    return PasswordResetRequestResult(
        user=user,
        reset_token=raw_reset_token,
    )

def login_user(
    db: Session,
    *,
    email: str,
    password: str,
) -> LoginResult:
    normalized_email = normalize_email(email)

    user = db.scalar(
        select(User).where(
            User.email == normalized_email,
        )
    )

    if user is None or user.password_hash is None:
        raise InvalidCredentialsError(
            "Invalid email or password."
        )

    if not verify_password(
        password,
        user.password_hash,
    ):
        raise InvalidCredentialsError(
            "Invalid email or password."
        )

    if not user.is_email_verified:
        raise EmailNotVerifiedError(
            "Please verify your email before signing in."
        )

    if user.status == UserStatus.INACTIVE:
        raise InactiveUserError(
            "This account is inactive."
        )

    if user.status == UserStatus.SUSPENDED:
        raise SuspendedUserError(
            "This account is suspended."
        )

    user.last_login_at = datetime.now(timezone.utc)

    access_token = create_access_token(user.id)

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(user)

    return LoginResult(
        user=user,
        access_token=access_token,
    )

def verify_email(
    db: Session,
    *,
    raw_token: str,
) -> None:
    token_hash = hash_token(raw_token)
    now = datetime.now(timezone.utc)

    verification_token = db.scalar(
        select(EmailVerificationToken)
        .where(
            EmailVerificationToken.token_hash == token_hash,
        )
        .with_for_update()
    )

    if verification_token is None:
        raise EmailVerificationError(
            "Invalid or expired email verification link."
        )

    if verification_token.used_at is not None:
        raise EmailVerificationError(
            "Invalid or expired email verification link."
        )

    if verification_token.expires_at <= now:
        raise EmailVerificationError(
            "Invalid or expired email verification link."
        )

    user = db.get(User, verification_token.user_id)

    if user is None:
        raise EmailVerificationError(
            "Invalid or expired email verification link."
        )

    user.is_email_verified = True
    verification_token.used_at = now

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

def reset_password(
    db: Session,
    *,
    raw_token: str,
    new_password: str,
) -> None:
    token_hash = hash_token(raw_token)
    now = datetime.now(timezone.utc)

    reset_token = db.scalar(
        select(PasswordResetToken)
        .where(
            PasswordResetToken.token_hash == token_hash,
        )
        .with_for_update()
    )

    if reset_token is None:
        raise PasswordResetError(
            "Invalid or expired password reset link."
        )

    if reset_token.used_at is not None:
        raise PasswordResetError(
            "Invalid or expired password reset link."
        )

    if reset_token.expires_at <= now:
        raise PasswordResetError(
            "Invalid or expired password reset link."
        )

    user = db.get(
        User,
        reset_token.user_id,
    )

    if user is None:
        raise PasswordResetError(
            "Invalid or expired password reset link."
        )

    user.password_hash = hash_password(new_password)
    reset_token.used_at = now

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise