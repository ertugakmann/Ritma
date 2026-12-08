"""Registration plumbing that needs no database: ordering, 429/503, cookie flags, config, 401s."""
import logging

import pytest
from fastapi import Response
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.deps import CurrentUser, set_session_cookie
from app.core import sessions
from app.core.config import Settings, get_settings
from app.core.security import PasswordHashingBusyError
from app.main import create_app

ORIGIN = {"Origin": "https://ritma.app"}
PASSWORD = "Sup3r-Secret-Passphrase!"
BODY = {"email": "person@example.com", "password": PASSWORD, "timezone": "Europe/London"}


def make_settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, postgres_user="u", postgres_password="p", postgres_db="d", **overrides)  # type: ignore[call-arg]


@pytest.fixture
def app():
    app = create_app()

    @app.get("/_me")
    def me(user: CurrentUser) -> dict[str, str]:
        return {"email": user.email}

    return app


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


# --- rate limit first, 503, safe errors ------------------------------------------------

def test_rate_limit_rejects_before_any_password_hashing(app, client, monkeypatch: pytest.MonkeyPatch) -> None:
    hashed: list[str] = []
    monkeypatch.setattr("app.api.routes.auth.hash_password", lambda password: hashed.append(password) or "x")
    for _ in range(app.state.rate_limiter._register_ip.attempts):  # use up this client's quota
        app.state.rate_limiter.check_register("unknown")
    response = client.post("/auth/register", json=BODY, headers=ORIGIN)
    assert response.status_code == 429
    assert hashed == []  # Argon2 never ran
    assert "retry-after" in response.headers
    assert PASSWORD not in response.text and "person@example.com" not in response.text


def test_argon2_saturation_returns_a_safe_503_with_cors_headers(client, monkeypatch: pytest.MonkeyPatch, caplog) -> None:
    def busy(password: str) -> str:
        raise PasswordHashingBusyError(f"internal detail for {password}")

    monkeypatch.setattr("app.api.routes.auth.hash_password", busy)
    with caplog.at_level(logging.DEBUG):
        response = client.post("/auth/register", json=BODY, headers=ORIGIN)
    assert response.status_code == 503
    assert response.json() == {"detail": "Service temporarily busy. Please try again shortly."}
    assert response.headers["retry-after"] == "5"
    assert response.headers["access-control-allow-origin"] == "https://ritma.app"
    assert "internal detail" not in response.text and PASSWORD not in response.text
    assert PASSWORD not in caplog.text


def test_unexpected_errors_are_generic_and_leak_nothing(client, monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(password: str) -> str:
        raise RuntimeError("postgresql://user:dbsecret@host/db INSERT INTO users")

    monkeypatch.setattr("app.api.routes.auth.hash_password", explode)
    response = client.post("/auth/register", json=BODY, headers=ORIGIN)
    assert response.status_code == 500
    for leaked in ("dbsecret", "INSERT", "postgresql", PASSWORD, "person@example.com"):
        assert leaked not in response.text


def test_register_validation_errors_do_not_echo_credentials(client, caplog) -> None:
    with caplog.at_level(logging.DEBUG):
        response = client.post(
            "/auth/register", headers=ORIGIN,
            json={"email": "person@example.com", "password": "short-pw", "timezone": "Nowhere/Land"},
        )
    assert response.status_code == 422
    assert "short-pw" not in response.text and "short-pw" not in caplog.text


def test_register_requires_an_allowed_origin(client) -> None:
    assert client.post("/auth/register", json=BODY).status_code == 403
    assert client.post("/auth/register", json=BODY, headers={"Origin": "https://evil.example"}).status_code == 403


def test_engine_hides_sql_parameters() -> None:
    from app.db.session import get_engine

    assert get_engine().hide_parameters is True


# --- cookie flags ---------------------------------------------------------------------

def cookie_header(settings: Settings, token: str = "t" * 43) -> str:
    response = Response()
    set_session_cookie(response, token, settings)
    return response.headers["set-cookie"]


@pytest.mark.parametrize("environment", ["production", "development"])
def test_cookie_is_host_only_httponly_lax_for_30_days(environment: str) -> None:
    header = cookie_header(make_settings(environment=environment, frontend_origins="https://ritma.app"))
    assert header.startswith(f"{sessions.SESSION_COOKIE_NAME}=")
    parts = {p.strip().lower() for p in header.split(";")}
    assert {"httponly", "samesite=lax", "path=/", "max-age=2592000"} <= parts
    assert not any(p.startswith("domain") for p in parts)  # host-only


def test_cookie_is_secure_in_production() -> None:
    assert "secure" in cookie_header(make_settings(environment="production")).lower().split("; ")


def test_cookie_is_not_secure_only_when_explicitly_development() -> None:
    header = cookie_header(make_settings(environment="development", frontend_origins="http://localhost:3000"))
    assert "secure" not in header.lower().split("; ")


def test_environment_defaults_to_production_and_refuses_http_origins() -> None:
    assert make_settings().environment == "production"
    assert make_settings().session_cookie_secure is True
    with pytest.raises(ValidationError):
        make_settings(frontend_origins="http://localhost:3000")
    with pytest.raises(ValidationError):
        make_settings(frontend_origins="https://ritma.app, http://localhost:3000")
    assert make_settings(frontend_origins="http://localhost:3000", environment="development").allowed_origins


def test_unknown_environment_value_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(environment="staging")


# --- current-user dependency, cases that need no database -----------------------------------

@pytest.mark.parametrize("cookie", [None, "", "garbage", "x" * 42, "x" * 44, "x" * 43 + "!", "a b" * 15])
def test_missing_or_malformed_token_is_401_without_touching_the_database(client, cookie: str | None) -> None:
    headers = {} if cookie is None else {"Cookie": f"{sessions.SESSION_COOKIE_NAME}={cookie}"}
    response = client.get("/_me", headers=headers)
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


def test_token_shape_check_matches_what_new_token_produces() -> None:
    from app.core.security import new_token

    assert all(sessions.looks_like_token(new_token()) for _ in range(50))
    assert not sessions.looks_like_token(None) and not sessions.looks_like_token("")


# --- which IntegrityError means "duplicate email" ------------------------------------------------

class FakeSession:
    """Just enough Session for the register route up to the failing flush."""

    def __init__(self, error: Exception) -> None:
        self.error = error
        self.rolled_back = False

    def add(self, _obj: object) -> None: ...

    def flush(self) -> None:
        raise self.error

    def rollback(self) -> None:
        self.rolled_back = True


class FakeOrig(Exception):
    def __init__(self, constraint_name: str | None) -> None:
        super().__init__("raw driver message with person@example.com and a hash")
        self.diag = type("Diag", (), {"constraint_name": constraint_name})()


def register_with_flush_error(app, orig: Exception):
    from sqlalchemy.exc import IntegrityError

    from app.db.session import get_db

    session = FakeSession(IntegrityError("INSERT INTO users ...", {"email": "person@example.com"}, orig))
    app.dependency_overrides[get_db] = lambda: session
    response = TestClient(app, raise_server_exceptions=False).post("/auth/register", json=BODY, headers=ORIGIN)
    return response, session


def test_only_the_email_index_violation_is_a_409(app) -> None:
    response, session = register_with_flush_error(app, FakeOrig("uq_users_email_lower"))
    assert response.status_code == 409
    assert response.json() == {"detail": "Could not create the account"}
    assert session.rolled_back
    for leaked in ("person@example.com", "INSERT", "driver message", PASSWORD):
        assert leaked not in response.text


@pytest.mark.parametrize("orig", [FakeOrig("some_other_constraint"), FakeOrig(None), Exception("no diag at all")])
def test_other_integrity_errors_are_not_reported_as_duplicate_emails(app, orig: Exception) -> None:
    response, session = register_with_flush_error(app, orig)
    assert response.status_code == 500  # a bug, not "email taken"
    assert session.rolled_back
    for leaked in ("person@example.com", "INSERT", "driver message", PASSWORD):
        assert leaked not in response.text
