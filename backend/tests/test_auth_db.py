"""Registration, sessions and the current-user dependency against real PostgreSQL.

Everything runs in a throwaway schema (see the scoped_engine fixture).
"""
import logging
import threading
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.security import hash_token, verify_password
from app.core.sessions import MAX_ACTIVE_SESSIONS, SESSION_COOKIE_NAME, create_session
from app.models import AuthSession, User
from tests.auth_helpers import ORIGIN, PASSWORD, count, me, register, token_of

pytestmark = pytest.mark.integration

# --- registration ---------------------------------------------------------------------------

def test_registration_creates_the_user_and_a_session(client: TestClient, db: Session, caplog) -> None:
    with caplog.at_level(logging.DEBUG):
        response = register(client)
    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"id", "email", "timezone"}
    assert (body["email"], body["timezone"]) == ("person@example.com", "Europe/London")

    user = db.scalar(select(User))
    assert user.id == body["id"]
    assert user.password_hash.startswith("$argon2id$") and PASSWORD not in user.password_hash
    assert verify_password(PASSWORD, user.password_hash)

    token = token_of(response)
    session = db.scalar(select(AuthSession))
    assert session.user_id == user.id and session.token_hash == hash_token(token) != token
    assert session.expires_at > datetime.now(UTC) + timedelta(days=29)

    for secret in (token, PASSWORD, user.password_hash, session.token_hash):
        assert secret not in response.text
        assert secret not in caplog.text


def test_raw_token_and_password_are_not_stored_in_any_column(client: TestClient, db: Session) -> None:
    response = register(client)
    token = token_of(response)
    stored = [str(v) for row in db.execute(select(User)).scalars() for v in vars(row).values()]
    stored += [str(v) for row in db.execute(select(AuthSession)).scalars() for v in vars(row).values()]
    assert not any(token in value or PASSWORD in value for value in stored)


def test_cookie_over_the_real_endpoint_in_production(client: TestClient) -> None:
    header = register(client).headers["set-cookie"]
    parts = {p.strip().lower() for p in header.split(";")}
    assert {"httponly", "secure", "samesite=lax", "path=/", "max-age=2592000"} <= parts
    assert not any(p.startswith("domain") for p in parts)


def test_cookie_is_not_secure_in_explicit_development(build_app) -> None:
    app = build_app(environment="development", origin="http://localhost:3000")
    client = TestClient(app, raise_server_exceptions=False)
    client.cookies.clear()
    response = client.post(
        "/auth/register", headers={"Origin": "http://localhost:3000"},
        json={"email": "dev@example.com", "password": PASSWORD, "timezone": "UTC"},
    )
    assert response.status_code == 201
    parts = {p.strip().lower() for p in response.headers["set-cookie"].split(";")}
    assert "secure" not in parts and "httponly" in parts


def test_email_is_normalized_and_cannot_bypass_uniqueness(client: TestClient, db: Session) -> None:
    assert register(client, "  Person@Example.COM  ").status_code == 201
    assert db.scalar(select(User.email)) == "person@example.com"
    for variant in ("person@example.com", "PERSON@EXAMPLE.COM", " Person@example.com\t"):
        assert register(client, variant).status_code == 409
    assert count(db, User) == 1 and count(db, AuthSession) == 1


def test_duplicate_email_response_is_generic_and_leaks_nothing(client: TestClient, caplog) -> None:
    register(client)
    with caplog.at_level(logging.DEBUG):
        response = register(client)
    assert response.status_code == 409
    assert response.json() == {"detail": "Could not create the account"}
    assert "set-cookie" not in response.headers
    for leaked in ("person@example.com", PASSWORD, "uq_users", "INSERT", "constraint", "argon2"):
        assert leaked not in response.text
        assert leaked not in caplog.text


def test_concurrent_duplicate_registrations_yield_one_account(app: FastAPI, db: Session) -> None:
    start = threading.Barrier(2)
    statuses: list[int] = []

    def attempt() -> None:
        client = TestClient(app, raise_server_exceptions=False)
        start.wait(timeout=5)
        statuses.append(register(client, "race@example.com").status_code)

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(statuses) == [201, 409]
    assert count(db, User) == 1 and count(db, AuthSession) == 1


def test_user_and_session_are_created_atomically(app: FastAPI, client: TestClient, db: Session, monkeypatch) -> None:
    def failing_session(*_args, **_kwargs):
        raise RuntimeError("session creation failed")

    monkeypatch.setattr("app.api.routes.auth.create_session", failing_session)
    response = client.post("/auth/register", headers=ORIGIN, json={
        "email": "atomic@example.com", "password": PASSWORD, "timezone": "UTC"})
    assert response.status_code == 500
    assert count(db, User) == 0 and count(db, AuthSession) == 0  # the user did not survive


def test_existing_session_cookie_is_invalidated_and_a_new_token_issued(client: TestClient, db: Session) -> None:
    first = register(client, "first@example.com")
    old_token = token_of(first)
    second = register(client, "second@example.com", cookie=old_token)
    assert second.status_code == 201
    new_token = token_of(second)
    assert new_token != old_token
    hashes = set(db.scalars(select(AuthSession.token_hash)))
    assert hashes == {hash_token(new_token)}  # the presented session is gone
    new_user = db.scalar(select(User).where(User.email == "second@example.com"))
    assert db.scalar(select(AuthSession.user_id)) == new_user.id
    assert client.get("/_me", headers={"Cookie": f"{SESSION_COOKIE_NAME}={old_token}"}).status_code == 401


@pytest.mark.parametrize("cookie", ["garbage", "x" * 43, "not a token!"])
def test_invalid_or_unknown_cookie_does_not_block_registration(client: TestClient, db: Session, cookie: str) -> None:
    response = register(client, cookie=cookie)
    assert response.status_code == 201
    assert count(db, AuthSession) == 1 and token_of(response) != cookie


def test_duplicate_registration_keeps_the_presented_session(client: TestClient, db: Session) -> None:
    token = token_of(register(client, "keep@example.com"))
    assert register(client, "keep@example.com", cookie=token).status_code == 409
    assert db.scalar(select(AuthSession.token_hash)) == hash_token(token)  # rolled back, untouched


# --- current-user dependency ------------------------------------------------------------------

def test_valid_token_returns_the_right_user(client: TestClient) -> None:
    token_a = token_of(register(client, "a@example.com"))
    token_b = token_of(register(client, "b@example.com"))
    assert me(client, token_a).json() == {"email": "a@example.com"}
    assert me(client, token_b).json() == {"email": "b@example.com"}


def test_missing_unknown_and_tampered_tokens_are_401(client: TestClient) -> None:
    token = token_of(register(client))
    tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
    for candidate in (None, "A" * 43, tampered):
        response = me(client, candidate)
        assert response.status_code == 401
        assert response.json() == {"detail": "Not authenticated"}
    assert me(client, token).status_code == 200


def test_expired_session_is_401_and_deleted(client: TestClient, db: Session) -> None:
    token = token_of(register(client))
    db.execute(update(AuthSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    db.commit()
    response = me(client, token)
    assert response.status_code == 401 and response.json() == {"detail": "Not authenticated"}
    assert count(db, AuthSession) == 0  # the delete was committed despite the HTTP error
    assert me(client, token).status_code == 401


def test_deleted_session_or_user_cannot_authenticate(client: TestClient, db: Session) -> None:
    token = token_of(register(client))
    db.delete(db.scalar(select(AuthSession)))
    db.commit()
    assert me(client, token).status_code == 401

    token = token_of(register(client, "other@example.com"))
    db.delete(db.scalar(select(User).where(User.email == "other@example.com")))
    db.commit()
    assert count(db, AuthSession) == 0  # cascade
    assert me(client, token).status_code == 401


def test_dependency_does_not_modify_a_valid_session(client: TestClient, db: Session) -> None:
    token = token_of(register(client))
    before = db.execute(select(AuthSession.id, AuthSession.expires_at, AuthSession.token_hash)).one()
    for _ in range(3):
        assert me(client, token).status_code == 200
    db.expire_all()
    assert db.execute(select(AuthSession.id, AuthSession.expires_at, AuthSession.token_hash)).one() == before


# --- session cap ------------------------------------------------------------------------------------

def make_user(db: Session, email: str = "cap@example.com") -> User:
    user = User(email=email, password_hash="hash", timezone="UTC")
    db.add(user)
    db.commit()
    return user


def sessions_of(db: Session, user: User) -> list[AuthSession]:
    db.expire_all()
    return list(db.scalars(select(AuthSession).where(AuthSession.user_id == user.id).order_by(AuthSession.id)))


def test_at_most_ten_active_sessions_and_the_oldest_is_removed(db: Session) -> None:
    user = make_user(db)
    tokens = []
    for _ in range(MAX_ACTIVE_SESSIONS):
        tokens.append(create_session(db, user.id))
        db.commit()  # distinct created_at per session
    assert len(sessions_of(db, user)) == MAX_ACTIVE_SESSIONS

    eleventh = create_session(db, user.id)
    db.commit()
    hashes = {s.token_hash for s in sessions_of(db, user)}
    assert len(hashes) == MAX_ACTIVE_SESSIONS
    assert hash_token(tokens[0]) not in hashes  # oldest evicted
    assert {hash_token(t) for t in tokens[1:]} | {hash_token(eleventh)} == hashes

    for _ in range(5):
        create_session(db, user.id)
        db.commit()
    assert len(sessions_of(db, user)) == MAX_ACTIVE_SESSIONS


def test_eviction_is_deterministic_when_created_at_ties(db: Session) -> None:
    user = make_user(db)
    tokens = [create_session(db, user.id) for _ in range(MAX_ACTIVE_SESSIONS)]  # one transaction: same now()
    db.commit()
    assert len({s.created_at for s in sessions_of(db, user)}) == 1
    create_session(db, user.id)
    db.commit()
    hashes = {s.token_hash for s in sessions_of(db, user)}
    assert hash_token(tokens[0]) not in hashes  # lowest id goes first
    assert all(hash_token(t) in hashes for t in tokens[1:])


def test_expired_sessions_do_not_count_and_are_removed(db: Session) -> None:
    user = make_user(db)
    past = datetime.now(UTC) - timedelta(days=1)
    active = [create_session(db, user.id) for _ in range(MAX_ACTIVE_SESSIONS - 1)]
    for i in range(5):
        db.add(AuthSession(user_id=user.id, token_hash=f"expired-{i}", expires_at=past))
    db.commit()
    new = create_session(db, user.id)
    db.commit()
    hashes = {s.token_hash for s in sessions_of(db, user)}
    assert hashes == {hash_token(t) for t in active} | {hash_token(new)}  # nothing active was evicted
    assert not any(h.startswith("expired-") for h in hashes)


def test_cap_is_per_user(db: Session) -> None:
    alice, bob = make_user(db, "alice@example.com"), make_user(db, "bob@example.com")
    for _ in range(MAX_ACTIVE_SESSIONS + 3):
        create_session(db, alice.id)
        db.commit()
    for _ in range(3):
        create_session(db, bob.id)
        db.commit()
    assert len(sessions_of(db, alice)) == MAX_ACTIVE_SESSIONS and len(sessions_of(db, bob)) == 3


def test_failed_session_creation_leaves_nothing_behind(db: Session, monkeypatch) -> None:
    user = make_user(db)
    create_session(db, user.id)
    db.commit()
    monkeypatch.setattr("app.core.sessions.new_token", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        create_session(db, user.id)
    db.rollback()
    assert len(sessions_of(db, user)) == 1


def test_registration_applies_the_same_session_policy(client: TestClient, db: Session) -> None:
    response = register(client)
    assert len(list(db.scalars(select(AuthSession)))) == 1
    assert db.scalar(select(AuthSession.expires_at)) <= datetime.now(UTC) + timedelta(days=30)
    assert response.status_code == 201
