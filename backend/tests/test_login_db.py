"""Login against real PostgreSQL (throwaway schema): sessions, cookies, fixation, cap, concurrency."""
import logging
import threading
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.rate_limit import AuthRateLimiter
from app.core.security import PasswordHashingBusyError, hash_token
from app.core.sessions import MAX_ACTIVE_SESSIONS
from app.models import AuthSession, User
from tests.auth_helpers import PASSWORD, count, login, me, register, token_of

pytestmark = pytest.mark.integration

GENERIC_401 = {"detail": "Invalid email or password"}


@pytest.fixture
def account(client: TestClient) -> str:
    """A registered user; returns the token from registration."""
    return token_of(register(client))


def session_hashes(db: Session) -> set[str]:
    db.expire_all()
    return set(db.scalars(select(AuthSession.token_hash)))


# --- credentials -------------------------------------------------------------------------------

def test_valid_credentials_return_200_with_only_safe_fields(client: TestClient, account: str, caplog) -> None:
    with caplog.at_level(logging.DEBUG):
        response = login(client)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"id", "email", "timezone"}
    assert (body["email"], body["timezone"]) == ("person@example.com", "Europe/London")
    token = token_of(response)
    for secret in (token, PASSWORD, hash_token(token)):
        assert secret not in response.text
        assert secret not in caplog.text
    assert "person@example.com" not in caplog.text


def test_wrong_password_and_unknown_email_are_indistinguishable(client: TestClient, db: Session, account: str) -> None:
    sessions_before, users_before = count(db, AuthSession), count(db, User)
    wrong = login(client, password="not the password!!")
    unknown = login(client, email="nobody@example.com")
    for response in (wrong, unknown):
        assert (response.status_code, response.json()) == (401, GENERIC_401)
        assert "set-cookie" not in response.headers
    assert wrong.text == unknown.text and wrong.headers["content-type"] == unknown.headers["content-type"]
    assert (count(db, AuthSession), count(db, User)) == (sessions_before, users_before)  # nothing created


def test_error_bodies_do_not_reveal_whether_an_email_exists(client: TestClient, account: str) -> None:
    known = login(client, password="wrong password!!")
    unknown = login(client, email="ghost@example.com", password="wrong password!!")
    assert known.text == unknown.text
    for text in (known.text, unknown.text):
        assert "person@example.com" not in text and "ghost" not in text and "exist" not in text.lower()


@pytest.mark.parametrize("variant", ["PERSON@EXAMPLE.COM", "  Person@Example.com  ", "person@example.com\t"])
def test_email_is_normalized_like_registration(client: TestClient, account: str, variant: str) -> None:
    assert login(client, email=variant).status_code == 200


def test_password_normalization_matches_registration(client: TestClient) -> None:
    register(client, "unicode@example.com", password="café au lait 123")  # decomposed
    assert login(client, "unicode@example.com", "café au lait 123").status_code == 200  # composed


def test_login_uses_the_real_security_utilities(client: TestClient, account: str, monkeypatch) -> None:
    import app.api.routes.auth as routes

    seen = {"verify": 0, "dummy": 0}
    real_verify, real_dummy = routes.verify_password, routes.verify_dummy_password
    monkeypatch.setattr(routes, "verify_password", lambda *a: (seen.__setitem__("verify", seen["verify"] + 1), real_verify(*a))[1])
    monkeypatch.setattr(routes, "verify_dummy_password", lambda *a: (seen.__setitem__("dummy", seen["dummy"] + 1), real_dummy(*a))[1])
    assert login(client).status_code == 200
    assert seen == {"verify": 1, "dummy": 0}
    assert login(client, email="ghost@example.com").status_code == 401
    assert seen == {"verify": 1, "dummy": 1}


def test_the_dummy_hash_is_not_regenerated_per_request(client: TestClient, monkeypatch) -> None:
    from app.core import security

    security._dummy_password_hash.cache_clear()
    security.warm_up_dummy_hash()
    built = security._dummy_password_hash.cache_info().misses
    for _ in range(3):
        assert login(client, email="ghost@example.com").status_code == 401
    assert security._dummy_password_hash.cache_info().misses == built


# --- sessions and cookie -----------------------------------------------------------------------------

def test_login_creates_a_new_session_storing_only_the_hash(client: TestClient, db: Session, account: str) -> None:
    response = login(client)
    token = token_of(response)
    assert token != account
    hashes = session_hashes(db)
    assert hash_token(token) in hashes and token not in hashes and len(hashes) == 2
    session = db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_token(token)))
    assert timedelta(days=29) < session.expires_at - datetime.now(UTC) <= timedelta(days=30)
    assert me(client, token).json() == {"email": "person@example.com"}


def test_cookie_flags(client: TestClient, account: str) -> None:
    header = login(client).headers["set-cookie"]
    parts = {p.strip().lower() for p in header.split(";")}
    assert header.startswith("ritma_session=")
    assert {"httponly", "secure", "samesite=lax", "path=/", "max-age=2592000"} <= parts
    assert not any(p.startswith("domain") for p in parts)


def test_cookie_is_not_secure_only_in_explicit_development(build_app) -> None:
    app = build_app(environment="development", origin="http://localhost:3000")
    client = TestClient(app, raise_server_exceptions=False)
    headers = {"Origin": "http://localhost:3000"}
    creds = {"email": "dev@example.com", "password": PASSWORD}
    client.post("/auth/register", json={**creds, "timezone": "UTC"}, headers=headers)
    client.cookies.clear()
    parts = {p.strip().lower() for p in client.post("/auth/login", json=creds, headers=headers).headers["set-cookie"].split(";")}
    assert "secure" not in parts and "httponly" in parts


def test_a_presented_session_is_retired_and_replaced(client: TestClient, db: Session, account: str) -> None:
    response = login(client, cookie=account)
    new_token = token_of(response)
    assert new_token != account
    assert session_hashes(db) == {hash_token(new_token)}  # the old one is gone, not accumulated
    assert me(client, account).status_code == 401
    assert me(client, new_token).status_code == 200


@pytest.mark.parametrize("cookie", ["garbage", "x" * 43, "not a token!"])
def test_invalid_or_unknown_cookie_does_not_block_login(client: TestClient, db: Session, account: str, cookie: str) -> None:
    response = login(client, cookie=cookie)
    assert response.status_code == 200 and token_of(response) != cookie
    assert len(session_hashes(db)) == 2


def test_a_cookie_never_authenticates_the_login(client: TestClient, db: Session, account: str) -> None:
    # A valid session cookie plus wrong credentials must still fail, and must not log anyone out.
    response = login(client, password="wrong password!!", cookie=account)
    assert response.status_code == 401 and "set-cookie" not in response.headers
    assert session_hashes(db) == {hash_token(account)}
    # The identity comes from the credentials, not from the cookie of another user.
    other = token_of(register(client, "other@example.com"))
    response = login(client, cookie=other)  # logs in "person", presenting other's cookie
    assert me(client, token_of(response)).json() == {"email": "person@example.com"}
    assert hash_token(other) not in session_hashes(db)


def test_a_failed_login_keeps_the_existing_session(client: TestClient, account: str) -> None:
    assert login(client, email="ghost@example.com", cookie=account).status_code == 401
    assert me(client, account).status_code == 200


# --- session cap ------------------------------------------------------------------------------------------

def test_login_enforces_the_session_cap_oldest_first(client: TestClient, db: Session, account: str) -> None:
    tokens = [account] + [token_of(login(client)) for _ in range(MAX_ACTIVE_SESSIONS + 2)]
    hashes = session_hashes(db)
    assert len(hashes) == MAX_ACTIVE_SESSIONS
    assert hashes == {hash_token(t) for t in tokens[-MAX_ACTIVE_SESSIONS:]}  # the 3 oldest were evicted
    assert me(client, tokens[0]).status_code == 401 and me(client, tokens[-1]).status_code == 200


def test_expired_sessions_do_not_count_towards_the_cap(client: TestClient, db: Session, account: str) -> None:
    active = [account] + [token_of(login(client)) for _ in range(MAX_ACTIVE_SESSIONS - 2)]  # 9 active
    user_id = db.scalar(select(User.id))
    for i in range(4):
        db.add(AuthSession(user_id=user_id, token_hash=f"expired-{i}", expires_at=datetime.now(UTC) - timedelta(days=1)))
    db.commit()
    new = token_of(login(client))
    assert session_hashes(db) == {hash_token(t) for t in active + [new]}  # all 9 survive + the new one


def test_concurrent_logins_never_exceed_the_cap(app, db: Session, account: str) -> None:
    workers = 14
    start = threading.Barrier(workers)
    statuses: list[int] = []

    def attempt() -> None:
        thread_client = TestClient(app, raise_server_exceptions=False)
        start.wait(timeout=5)
        statuses.append(login(thread_client).status_code)

    threads = [threading.Thread(target=attempt) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert statuses.count(200) == workers
    assert count(db, AuthSession) == MAX_ACTIVE_SESSIONS


# --- rate limiting, 503, 500 against the real app -----------------------------------------------------------

def test_rate_limit_blocks_even_the_correct_password_and_skips_argon2(app, client: TestClient, account: str, monkeypatch) -> None:
    app.state.rate_limiter = AuthRateLimiter(
        login_email_attempts=3, login_ip_attempts=50, login_window_seconds=900,
        register_ip_attempts=10, register_window_seconds=3600, max_keys=100)
    for _ in range(3):
        assert login(client, password="wrong password!!").status_code == 401
    import app.api.routes.auth as routes

    called: list[str] = []
    monkeypatch.setattr(routes, "verify_password", lambda *a: called.append("verify") or True)
    monkeypatch.setattr(routes, "verify_dummy_password", lambda *a: called.append("dummy"))
    response = login(client)  # the correct password, but the limit is spent
    assert response.status_code == 429 and "set-cookie" not in response.headers
    assert called == []


def test_argon2_saturation_is_503_and_creates_nothing(client: TestClient, db: Session, account: str, monkeypatch) -> None:
    def busy(*_a):
        raise PasswordHashingBusyError("busy")

    monkeypatch.setattr("app.api.routes.auth.verify_password", busy)
    response = login(client)
    assert response.status_code == 503 and "set-cookie" not in response.headers
    assert session_hashes(db) == {hash_token(account)}


def test_a_failure_while_creating_the_session_is_generic_and_leaves_no_session(client: TestClient, db: Session, account: str, monkeypatch) -> None:
    def boom(*_a, **_k):
        raise RuntimeError("postgresql://user:dbsecret@host INSERT INTO auth_sessions")

    monkeypatch.setattr("app.api.routes.auth.create_session", boom)
    response = login(client, cookie=account)
    assert response.status_code == 500
    for leaked in ("dbsecret", "INSERT", "postgresql", PASSWORD):
        assert leaked not in response.text
    assert session_hashes(db) == {hash_token(account)}  # not even the retired old session was lost


def test_login_requires_an_allowed_origin(client: TestClient, account: str) -> None:
    body = {"email": "person@example.com", "password": PASSWORD}
    assert client.post("/auth/login", json=body).status_code == 403
    assert client.post("/auth/login", json=body, headers={"Origin": "https://evil.example"}).status_code == 403
