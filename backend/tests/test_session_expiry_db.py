"""Sliding expiry in get_current_user (real PostgreSQL, throwaway schema)."""
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, select, update
from sqlalchemy.orm import Session

from app.core.sessions import SESSION_TTL
from app.models import AuthSession
from tests.auth_helpers import count, me, register, token_of

pytestmark = pytest.mark.integration


@pytest.fixture
def writes(scoped_engine: Engine):
    statements: list[str] = []

    def record(_conn, _cursor, statement, *_rest) -> None:
        if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
            statements.append(statement)

    event.listen(scoped_engine, "before_cursor_execute", record)
    yield statements
    event.remove(scoped_engine, "before_cursor_execute", record)


def remaining(db: Session) -> timedelta:
    db.expire_all()
    return db.scalar(select(AuthSession.expires_at)) - datetime.now(UTC)


def set_remaining(db: Session, left: timedelta) -> None:
    db.execute(update(AuthSession).values(expires_at=datetime.now(UTC) + left))
    db.commit()


@pytest.fixture
def token(client: TestClient) -> str:
    return token_of(register(client))


def test_a_fresh_session_causes_no_write_and_no_cookie(client: TestClient, db: Session, token: str, writes: list[str]) -> None:
    writes.clear()
    for _ in range(3):
        response = me(client, token)
        assert response.status_code == 200 and "set-cookie" not in response.headers
    assert writes == []  # authenticated requests don't write


def test_more_than_half_left_is_not_extended(client: TestClient, db: Session, token: str, writes: list[str]) -> None:
    left = SESSION_TTL / 2 + timedelta(minutes=1)
    set_remaining(db, left)
    before = db.scalar(select(AuthSession.expires_at))
    writes.clear()
    response = me(client, token)
    assert response.status_code == 200 and "set-cookie" not in response.headers
    assert writes == []
    db.expire_all()
    assert db.scalar(select(AuthSession.expires_at)) == before


def test_less_than_half_left_extends_to_a_full_lifetime_and_reissues_the_cookie(
    client: TestClient, db: Session, token: str, writes: list[str]
) -> None:
    set_remaining(db, SESSION_TTL / 2 - timedelta(minutes=1))
    writes.clear()
    response = me(client, token)
    assert response.status_code == 200
    assert timedelta(days=29, hours=23) < remaining(db) <= SESSION_TTL
    assert len([w for w in writes if w.upper().startswith("UPDATE")]) == 1
    # The browser cookie is refreshed too, with the same token and the usual flags.
    header = response.headers["set-cookie"]
    assert token_of(response) == token
    parts = {p.strip().lower() for p in header.split(";")}
    assert {"httponly", "secure", "samesite=lax", "path=/", "max-age=2592000"} <= parts
    assert not any(p.startswith("domain") for p in parts)
    # Now it is fresh again: no further writes, no further cookie.
    writes.clear()
    again = me(client, token)
    assert again.status_code == 200 and "set-cookie" not in again.headers and writes == []


def test_extension_keeps_a_single_session_row(client: TestClient, db: Session, token: str) -> None:
    set_remaining(db, timedelta(days=1))
    assert me(client, token).status_code == 200
    assert count(db, AuthSession) == 1


def test_an_expired_session_is_rejected_deleted_and_never_extended(client: TestClient, db: Session, token: str) -> None:
    set_remaining(db, timedelta(seconds=-1))
    response = me(client, token)
    assert response.status_code == 401 and "set-cookie" not in response.headers
    assert count(db, AuthSession) == 0
    assert me(client, token).status_code == 401


def test_a_session_one_second_from_expiry_is_extended_not_rejected(client: TestClient, db: Session, token: str) -> None:
    set_remaining(db, timedelta(seconds=30))
    assert me(client, token).status_code == 200
    assert remaining(db) > timedelta(days=29)
