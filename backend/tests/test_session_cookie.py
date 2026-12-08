"""The cookie re-issued by sliding expiry reaches the browser on every response (no database).

Two levels: SessionCookieMiddleware on its own, then the real app with the real
get_current_user over a fake session. The PostgreSQL version is in test_exercises_db.py.
"""
import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import Response
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.api.deps import set_session_cookie
from app.api.session_cookie import REFRESHED_SESSION_COOKIE, SessionCookieMiddleware
from app.core.config import get_settings
from app.core.sessions import SESSION_TTL
from app.db.session import get_db
from app.main import create_app
from app.models import AuthSession, Exercise, User

ORIGIN = {"Origin": "https://ritma.app"}
TOKEN = "T" * 43
COOKIE = b"ritma_session=" + TOKEN.encode() + b"; Max-Age=2592000; Path=/"


# --- the middleware on its own -------------------------------------------------------------------------

def run(app, scope: dict | None = None) -> list[dict]:
    """Calls the middleware around `app` and returns the messages it sent."""
    sent: list[dict] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b""}

    async def send(message: dict) -> None:
        sent.append(message)

    asyncio.run(SessionCookieMiddleware(app)(scope or {"type": "http"}, receive, send))
    return sent


def app_sending(headers: list[tuple[bytes, bytes]], *, refreshed: bytes | None):
    async def app(scope, _receive, send) -> None:
        if refreshed is not None:
            scope["state"][REFRESHED_SESSION_COOKIE] = refreshed  # what get_current_user does
        await send({"type": "http.response.start", "status": 404, "headers": headers})
        await send({"type": "http.response.body", "body": b"{}"})

    return app


def set_cookies(messages: list[dict]) -> list[bytes]:
    return [value for name, value in messages[0]["headers"] if name == b"set-cookie"]


def test_nothing_is_added_when_the_session_was_not_refreshed() -> None:
    messages = run(app_sending([(b"content-type", b"application/json")], refreshed=None))
    assert messages[0]["headers"] == [(b"content-type", b"application/json")]


def test_a_refreshed_cookie_is_added_exactly_once() -> None:
    messages = run(app_sending([(b"content-type", b"application/json")], refreshed=COOKIE))
    assert set_cookies(messages) == [COOKIE]
    assert messages[1] == {"type": "http.response.body", "body": b"{}"}  # body untouched


def test_a_session_cookie_set_by_the_route_itself_is_not_duplicated() -> None:
    own = b"ritma_session=other; Max-Age=0; Path=/"  # e.g. a route that clears it
    messages = run(app_sending([(b"Set-Cookie", own)], refreshed=COOKIE))
    assert [value for _, value in messages[0]["headers"]] == [own]


def test_other_cookies_do_not_count_as_the_session_cookie() -> None:
    other = b"ritma_session_hint=1; Path=/"
    messages = run(app_sending([(b"set-cookie", other)], refreshed=COOKIE))
    assert set_cookies(messages) == [other, COOKIE]


def test_state_created_downstream_is_shared_with_the_middleware() -> None:
    # The scope had no "state" yet: the middleware creates it before the app runs.
    scope: dict = {"type": "http"}
    assert set_cookies(run(app_sending([], refreshed=COOKIE), scope)) == [COOKIE]


def test_non_http_scopes_pass_straight_through() -> None:
    seen: list[dict] = []

    async def app(scope, _receive, _send) -> None:
        seen.append(scope)

    asyncio.run(SessionCookieMiddleware(app)({"type": "lifespan"}, None, None))
    assert seen == [{"type": "lifespan"}]  # no "state" added, nothing wrapped


# --- the real app and the real get_current_user ------------------------------------------------------

class FakeSession:
    """Serves get_current_user's lookups and the exercise routes' queries."""

    def __init__(self, *, remaining: timedelta, exercise: Exercise | None = None,
                 flush_error: Exception | None = None) -> None:
        self.auth_session = AuthSession(id=1, user_id=7, token_hash="h", expires_at=datetime.now(UTC) + remaining)
        self.user = User(id=7, email="person@example.com", password_hash="x", timezone="Europe/London")
        self.exercise, self.flush_error = exercise, flush_error
        self.commits = 0

    def scalar(self, statement):
        entity = statement.column_descriptions[0]["entity"]
        return self.auth_session if entity is AuthSession else self.exercise

    def scalars(self, _statement):
        return SimpleNamespace(all=lambda: [self.exercise] if self.exercise else [])

    def get(self, model, _ident):
        return self.user if model is User else None

    def add(self, obj) -> None:
        obj.id = 101

    def delete(self, _obj) -> None:
        pass

    def flush(self) -> None:
        if self.flush_error:
            raise self.flush_error

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        pass


def request(session: FakeSession, method: str, path: str, *, origin: bool = True, cookie: str | None = TOKEN, **kwargs):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: session
    client = TestClient(app, raise_server_exceptions=False)
    headers = {**(ORIGIN if origin else {}), **({"Cookie": f"ritma_session={cookie}"} if cookie else {})}
    return client.request(method, path, headers=headers, **kwargs)


def login_cookie() -> str:
    """The cookie login issues, for comparison: the refreshed one must be identical."""
    response = Response()
    set_session_cookie(response, TOKEN, get_settings())
    return response.headers["set-cookie"]


def own_exercise() -> Exercise:
    return Exercise(id=5, user_id=7, name="Row")


AGEING = SESSION_TTL / 2 - timedelta(minutes=1)  # qualifies for sliding refresh

CASES = [
    pytest.param("GET", "/auth/me", {}, own_exercise(), None, 200, id="200-me"),
    pytest.param("GET", "/exercises", {}, own_exercise(), None, 200, id="200-list"),
    pytest.param("POST", "/exercises", {"json": {"name": "Squat"}}, None, None, 201, id="201"),
    pytest.param("DELETE", "/exercises/5", {}, own_exercise(), None, 204, id="204"),
    pytest.param("PATCH", "/exercises/1", {"json": {"name": "X"}}, Exercise(id=1, user_id=None, name="Squat"), None, 403, id="403-shared"),
    pytest.param("GET", "/exercises/5", {}, None, None, 404, id="404"),
    pytest.param("POST", "/exercises", {"json": {"name": "Squat"}}, None,
                 IntegrityError("INSERT", {}, SimpleNamespace(sqlstate="23505", diag=SimpleNamespace(constraint_name="uq_exercises_user_name"))),
                 409, id="409"),
    pytest.param("POST", "/exercises", {"json": {"name": "Squat", "user_id": 1}}, None, None, 422, id="422"),
    pytest.param("POST", "/exercises", {"json": {"name": "Squat"}}, None, RuntimeError("db exploded"), 500, id="500"),
]


@pytest.mark.parametrize(("method", "path", "kwargs", "exercise", "flush_error", "expected"), CASES)
def test_refreshed_cookie_is_sent_once_whatever_the_response(method, path, kwargs, exercise, flush_error, expected) -> None:
    session = FakeSession(remaining=AGEING, exercise=exercise, flush_error=flush_error)
    response = request(session, method, path, **kwargs)
    assert response.status_code == expected
    cookies = response.headers.get_list("set-cookie")
    assert cookies == [login_cookie()]  # exactly one, byte-for-byte the login cookie
    parts = {part.strip().lower() for part in cookies[0].split(";")}
    assert {f"ritma_session={TOKEN}".lower(), "httponly", "secure", "samesite=lax", "path=/", "max-age=2592000"} <= parts
    assert not any(part.startswith("domain") for part in parts)
    # The database extension the cookie describes really happened.
    assert session.commits >= 1
    assert session.auth_session.expires_at - datetime.now(UTC) > SESSION_TTL - timedelta(minutes=1)


@pytest.mark.parametrize(("method", "path", "kwargs", "exercise", "flush_error", "expected"), CASES)
def test_a_fresh_session_gets_no_cookie_whatever_the_response(method, path, kwargs, exercise, flush_error, expected) -> None:
    session = FakeSession(remaining=SESSION_TTL, exercise=exercise, flush_error=flush_error)
    response = request(session, method, path, **kwargs)
    assert response.status_code == expected
    assert "set-cookie" not in response.headers


def test_no_cookie_when_authentication_fails_or_never_runs() -> None:
    session = FakeSession(remaining=AGEING)
    unauthenticated = request(session, "GET", "/exercises", cookie=None)
    assert unauthenticated.status_code == 401 and "set-cookie" not in unauthenticated.headers
    blocked = request(session, "POST", "/exercises", origin=False, json={"name": "Squat"})
    assert blocked.status_code == 403 and "set-cookie" not in blocked.headers  # Origin check runs first
    assert session.commits == 0  # nothing was extended


def test_an_expired_session_is_rejected_without_a_cookie() -> None:
    session = FakeSession(remaining=timedelta(seconds=-1))
    response = request(session, "GET", "/exercises")
    assert response.status_code == 401 and "set-cookie" not in response.headers
