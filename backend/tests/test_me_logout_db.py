"""/auth/me and /auth/logout against real PostgreSQL (throwaway schema)."""
import logging
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, select, update
from sqlalchemy.orm import Session

from app.core.security import hash_token
from app.core.sessions import SESSION_COOKIE_NAME, SESSION_TTL
from app.models import AuthSession, User
from tests.auth_helpers import ORIGIN, PASSWORD, count, login, register, token_of

pytestmark = pytest.mark.integration


def get_me(client: TestClient, token: str | None):
    client.cookies.clear()
    headers = {"Cookie": f"{SESSION_COOKIE_NAME}={token}"} if token is not None else {}
    return client.get("/auth/me", headers=headers)


def logout(client: TestClient, token: str | None = None):
    client.cookies.clear()
    headers = {**ORIGIN, **({"Cookie": f"{SESSION_COOKIE_NAME}={token}"} if token is not None else {})}
    return client.post("/auth/logout", headers=headers)


@pytest.fixture
def writes(scoped_engine: Engine):
    statements: list[str] = []

    def record(_c, _cur, statement, *_rest) -> None:
        if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
            statements.append(statement)

    event.listen(scoped_engine, "before_cursor_execute", record)
    yield statements
    event.remove(scoped_engine, "before_cursor_execute", record)


# --- GET /auth/me ------------------------------------------------------------------------------

def test_me_returns_the_current_user_with_only_safe_fields(client: TestClient, db: Session) -> None:
    token = token_of(register(client))
    response = get_me(client, token)
    assert response.status_code == 200
    assert response.json() == {"id": db.scalar(select(User.id)), "email": "person@example.com", "timezone": "Europe/London"}
    for secret in (token, hash_token(token), PASSWORD, "argon2"):
        assert secret not in response.text


def test_me_returns_the_right_user_for_each_session(client: TestClient) -> None:
    a, b = token_of(register(client, "a@example.com")), token_of(register(client, "b@example.com"))
    assert get_me(client, a).json()["email"] == "a@example.com"
    assert get_me(client, b).json()["email"] == "b@example.com"


@pytest.mark.parametrize("cookie", [None, "", "garbage", "A" * 43, "A" * 44])
def test_me_rejects_missing_invalid_and_unknown_tokens(client: TestClient, cookie: str | None) -> None:
    response = get_me(client, cookie)
    assert response.status_code == 401 and response.json() == {"detail": "Not authenticated"}


def test_me_rejects_expired_sessions_and_deletes_them(client: TestClient, db: Session) -> None:
    token = token_of(register(client))
    db.execute(update(AuthSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    db.commit()
    assert get_me(client, token).status_code == 401
    assert count(db, AuthSession) == 0


def test_me_rejects_deleted_sessions_and_deleted_users(client: TestClient, db: Session) -> None:
    token = token_of(register(client))
    db.delete(db.scalar(select(AuthSession)))
    db.commit()
    assert get_me(client, token).status_code == 401
    token = token_of(register(client, "gone@example.com"))
    db.delete(db.scalar(select(User).where(User.email == "gone@example.com")))
    db.commit()
    assert get_me(client, token).status_code == 401


def test_me_extends_a_nearly_expired_session_and_reissues_the_cookie(client: TestClient, db: Session, writes) -> None:
    token = token_of(register(client))
    db.execute(update(AuthSession).values(expires_at=datetime.now(UTC) + SESSION_TTL / 2 - timedelta(minutes=1)))
    db.commit()
    response = get_me(client, token)
    assert response.status_code == 200 and response.json()["email"] == "person@example.com"
    assert token_of(response) == token  # same token, new Max-Age: not discarded by the endpoint
    parts = {p.strip().lower() for p in response.headers["set-cookie"].split(";")}
    assert {"httponly", "secure", "samesite=lax", "path=/", "max-age=2592000"} <= parts
    assert not any(p.startswith("domain") for p in parts)
    db.expire_all()
    assert db.scalar(select(AuthSession.expires_at)) - datetime.now(UTC) > timedelta(days=29)


def test_me_makes_no_writes_and_sets_no_cookie_when_no_extension_is_needed(client: TestClient, db: Session, writes) -> None:
    token = token_of(register(client))
    writes.clear()
    for _ in range(3):
        response = get_me(client, token)
        assert response.status_code == 200 and "set-cookie" not in response.headers
    assert writes == []


# --- POST /auth/logout ---------------------------------------------------------------------------

def test_logout_deletes_the_session_clears_the_cookie_and_returns_204(client: TestClient, db: Session, caplog) -> None:
    token = token_of(register(client))
    with caplog.at_level(logging.DEBUG):
        response = logout(client, token)
    assert response.status_code == 204 and response.content == b""
    header = response.headers["set-cookie"]
    assert header.startswith(f"{SESSION_COOKIE_NAME}=") and "max-age=0" in header.lower()
    assert count(db, AuthSession) == 0
    assert token not in caplog.text and hash_token(token) not in caplog.text and token not in header


def test_logout_cookie_attributes_match_the_login_cookie(client: TestClient) -> None:
    set_header = register(client).headers["set-cookie"]
    clear_header = logout(client, token_of(login(client))).headers["set-cookie"]

    def flags(header: str) -> set[str]:
        return {p.strip().lower() for p in header.split(";")[1:]} - {"max-age=0", "max-age=2592000"}

    cleared = flags(clear_header) - {p for p in flags(clear_header) if p.startswith("expires")}
    original = flags(set_header) - {p for p in flags(set_header) if p.startswith("expires")}
    assert cleared == original >= {"httponly", "secure", "samesite=lax", "path=/"}
    assert not any(p.startswith("domain") for p in cleared)


@pytest.mark.parametrize("cookie", [None, "", "garbage", "x" * 43, "x" * 44, "not a token!"])
def test_logout_without_a_usable_session_still_returns_204_and_clears(client: TestClient, db: Session, cookie) -> None:
    survivor = token_of(register(client))
    response = logout(client, cookie)
    assert response.status_code == 204 and "max-age=0" in response.headers["set-cookie"].lower()
    assert count(db, AuthSession) == 1 and get_me(client, survivor).status_code == 200  # others untouched


def test_logout_is_idempotent_and_works_for_an_already_revoked_session(client: TestClient) -> None:
    token = token_of(register(client))
    assert [logout(client, token).status_code for _ in range(3)] == [204, 204, 204]


def test_logout_clears_an_expired_session(client: TestClient, db: Session) -> None:
    token = token_of(register(client))
    db.execute(update(AuthSession).values(expires_at=datetime.now(UTC) - timedelta(days=1)))
    db.commit()
    response = logout(client, token)  # no get_current_user: expired sessions are still clearable
    assert response.status_code == 204 and count(db, AuthSession) == 0


def test_logout_only_revokes_the_presented_session(client: TestClient, db: Session) -> None:
    first = token_of(register(client))
    second = token_of(login(client))
    assert logout(client, first).status_code == 204
    assert get_me(client, first).status_code == 401
    assert get_me(client, second).status_code == 200
    assert count(db, AuthSession) == 1


def test_logout_does_not_touch_other_users(client: TestClient) -> None:
    alice, bob = token_of(register(client, "alice@example.com")), token_of(register(client, "bob@example.com"))
    logout(client, alice)
    assert get_me(client, bob).json()["email"] == "bob@example.com"


def test_logout_requires_an_allowed_origin(client: TestClient, db: Session) -> None:
    token = token_of(register(client))
    assert client.post("/auth/logout", headers={"Cookie": f"{SESSION_COOKIE_NAME}={token}"}).status_code == 403
    assert client.post("/auth/logout", headers={"Origin": "https://evil.example",
                                                "Cookie": f"{SESSION_COOKIE_NAME}={token}"}).status_code == 403
    assert count(db, AuthSession) == 1  # a cross-site POST cannot log anyone out


# --- full flows --------------------------------------------------------------------------------------------

def test_register_me_logout_me(client: TestClient, db: Session) -> None:
    token = token_of(register(client))
    assert get_me(client, token).status_code == 200
    assert logout(client, token).status_code == 204
    assert get_me(client, token).status_code == 401
    assert count(db, AuthSession) == 0


def test_login_me_logout_me(client: TestClient) -> None:
    register(client)
    token = token_of(login(client))
    assert get_me(client, token).json()["email"] == "person@example.com"
    logout(client, token)
    assert get_me(client, token).status_code == 401
    assert login(client).status_code == 200  # the account itself still works
