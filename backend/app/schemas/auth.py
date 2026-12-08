from functools import lru_cache
from typing import Annotated, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from pydantic import (
    BaseModel, BeforeValidator, ConfigDict, EmailStr, Field, field_validator,
)

from app.core.security import normalize_password

MAX_RAW_PASSWORD_LENGTH = 512  # cheap cap before normalizing
MIN_PASSWORD_LENGTH = 12  # applied to the NFKC-normalized password
MAX_PASSWORD_LENGTH = 128
MAX_EMAIL_LENGTH = 320  # matches users.email


def _normalize_email(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    value = value.strip().lower()
    if len(value) > MAX_EMAIL_LENGTH:
        raise ValueError("Email address is too long")
    return value


@lru_cache
def _canonical_timezones() -> frozenset[str]:
    """Exact IANA names. Cached because scanning the tz database takes ~20 ms."""
    return frozenset(available_timezones())


Email = Annotated[EmailStr, BeforeValidator(_normalize_email)]


class RegisterRequest(BaseModel):
    email: Email
    password: Annotated[str, Field(max_length=MAX_RAW_PASSWORD_LENGTH)]
    timezone: Annotated[str, Field(max_length=64)]  # IANA name, e.g. "Europe/London"

    @field_validator("password")
    @classmethod
    def _check_password(cls, value: str) -> str:
        # Length rules apply after NFKC, which can shorten or lengthen a password.
        normalized = normalize_password(value)
        if not MIN_PASSWORD_LENGTH <= len(normalized) <= MAX_PASSWORD_LENGTH:
            raise ValueError(
                f"Password must be {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters"
            )
        return normalized  # hashing normalizes again; NFKC is idempotent

    @field_validator("timezone")
    @classmethod
    def _check_timezone(cls, value: str) -> str:
        # Exact, case-sensitive membership: ZoneInfo alone accepts "europe/london" on
        # case-insensitive filesystems (macOS) and non-zone files like "posixrules".
        if value not in _canonical_timezones():
            raise ValueError("Unknown timezone")
        try:
            ZoneInfo(value)  # must also load
        except (ZoneInfoNotFoundError, ValueError, OSError):
            raise ValueError("Unknown timezone") from None
        return value


class LoginRequest(BaseModel):
    email: Email
    # No length policy at login: existing passwords must keep working. The cap only
    # bounds the work; verify_password normalizes.
    password: Annotated[str, Field(min_length=1, max_length=MAX_RAW_PASSWORD_LENGTH)]


class UserResponse(BaseModel):
    """The only user fields the API exposes."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    timezone: str
