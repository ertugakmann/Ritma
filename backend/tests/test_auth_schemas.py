"""Auth schemas: password policy, email and timezone normalization, safe responses."""
import pytest
from pydantic import ValidationError

from app.core.security import hash_password, normalize_password, verify_password
from app.models import User
from app.schemas.auth import LoginRequest, RegisterRequest, UserResponse


def register(**overrides: object) -> RegisterRequest:
    values = {"email": "a@example.com", "password": "x" * 12, "timezone": "Europe/London", **overrides}
    return RegisterRequest(**values)  # type: ignore[arg-type]


def test_minimum_and_maximum_password_lengths_are_valid() -> None:
    assert register(password="x" * 12).password == "x" * 12
    assert register(password="x" * 128).password == "x" * 128


@pytest.mark.parametrize("password", ["x" * 11, "", "x" * 129])
def test_password_outside_12_to_128_is_rejected(password: str) -> None:
    with pytest.raises(ValidationError):
        register(password=password)


def test_raw_password_over_512_characters_is_rejected_before_normalizing() -> None:
    with pytest.raises(ValidationError) as exc:
        register(password="x" * 513)
    assert exc.value.errors()[0]["type"] == "string_too_long"
    assert register(password="x" * 128)  # sanity: within the raw cap and the policy


def test_length_is_checked_after_nfkc_when_it_shrinks() -> None:
    # 12 code points (6 x "e" + combining acute) normalize to just 6 characters.
    decomposed = "é" * 6
    assert len(decomposed) == 12 and len(normalize_password(decomposed)) == 6
    with pytest.raises(ValidationError):
        register(password=decomposed)
    # 24 code points normalize to exactly 12: valid.
    assert len(register(password="é" * 12).password) == 12


def test_length_is_checked_after_nfkc_when_it_grows() -> None:
    # 60 ligatures are 60 characters raw, 120 after NFKC: valid. 70 become 140: too long.
    assert len(register(password="ﬁ" * 60).password) == 120
    with pytest.raises(ValidationError):
        register(password="ﬁ" * 70)


def test_register_returns_the_normalized_password_and_hashing_stays_consistent() -> None:
    raw = "café au lait 123"
    stored = register(password=raw).password
    assert stored == normalize_password(raw)
    hashed = hash_password(stored)
    assert verify_password(raw, hashed) and verify_password(stored, hashed)


def test_email_is_stripped_and_lowercased() -> None:
    assert register(email="  Some.One@Example.COM  ").email == "some.one@example.com"
    assert LoginRequest(email=" A@Example.com ", password="p").email == "a@example.com"


@pytest.mark.parametrize("email", ["not-an-email", "a@", "@example.com", "a b@example.com", "", "a@" + "x" * 320 + ".com"])
def test_invalid_email_is_rejected(email: str) -> None:
    with pytest.raises(ValidationError):
        register(email=email)


@pytest.mark.parametrize("timezone", [
    "Mars/Olympus", "", "../etc/passwd", "America", "x" * 65,
    "europe/london", "EUROPE/LONDON", "Europe/london", "posixrules", " Europe/London", "Europe/London\n",
])
def test_invalid_timezone_is_rejected(timezone: str) -> None:
    with pytest.raises(ValidationError):
        register(timezone=timezone)


@pytest.mark.parametrize("timezone", ["Europe/London", "UTC", "America/Argentina/Buenos_Aires", "Etc/GMT+5"])
def test_valid_timezone_is_accepted(timezone: str) -> None:
    assert register(timezone=timezone).timezone == timezone


def test_login_has_no_length_policy_but_a_raw_cap() -> None:
    assert LoginRequest(email="a@example.com", password="short").password == "short"
    with pytest.raises(ValidationError):
        LoginRequest(email="a@example.com", password="")
    with pytest.raises(ValidationError):
        LoginRequest(email="a@example.com", password="x" * 513)


def test_user_response_exposes_only_safe_fields() -> None:
    user = User(id=7, email="a@example.com", password_hash="$argon2id$secret", timezone="UTC")
    data = UserResponse.model_validate(user).model_dump()
    assert data == {"id": 7, "email": "a@example.com", "timezone": "UTC"}
    assert "secret" not in UserResponse.model_validate(user).model_dump_json()


def test_timezone_database_is_available() -> None:
    from zoneinfo import ZoneInfo, available_timezones

    assert ZoneInfo("UTC")
    assert {"UTC", "Europe/London"} <= available_timezones()
