"""Login without a database: rate-limit ordering, dummy verification, 401/429/503 mapping."""
import logging
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.rate_limit import AuthRateLimiter
from app.core.security import PasswordHashingBusyError
from app.db.session import get_db
from app.main import create_app

ORIGIN = {"Origin": "https://ritma.app"}
PASSWORD = "Sup3r-Secret-Passphrase!"
EMAIL = "person@example.com"
BODY = {"email": EMAIL, "password": PASSWORD}
GENERIC_401 = {"detail": "Invalid email or password"}


class FakeSession:
    """Looks a user up (or not) and records any write."""

    def __init__(self, user: object | None) -> None:
        self.user = user
        self.writes: list[str] = []
        self.lookups = 0

    def scalar(self, _statement: object) -> object | None:
        self.lookups += 1
        return self.user

    def add(self, _obj: object) -> None:
        self.writes.append("add")

    def execute(self, *_a: object, **_k: object) -> None:
        self.writes.append("execute")

    def commit(self) -> None:
        self.writes.append("commit")

    def flush(self) -> None:
        self.writes.append("flush")


class Calls:
    def __init__(self, verify_result: bool = False, error: Exception | None = None) -> None:
        self.verify: list[tuple[str, str]] = []
        self.dummy: list[str] = []
        self.verify_result, self.error = verify_result, error

    def verify_password(self, password: str, password_hash: str) -> bool:
        self.verify.append((password, password_hash))
        if self.error:
            raise self.error
        return self.verify_result

    def verify_dummy_password(self, password: str) -> None:
        self.dummy.append(password)
        if self.error:
            raise self.error


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Calls:
    recorder = Calls()
    monkeypatch.setattr("app.api.routes.auth.verify_password", recorder.verify_password)
    monkeypatch.setattr("app.api.routes.auth.verify_dummy_password", recorder.verify_dummy_password)
    return recorder


def make_client(session: FakeSession | None = None, **limits: int) -> tuple[TestClient, object]:
    app = create_app()
    app.state.rate_limiter = AuthRateLimiter(**({
        "login_email_attempts": 5, "login_ip_attempts": 20, "login_window_seconds": 900,
        "register_ip_attempts": 5, "register_window_seconds": 3600, "max_keys": 100} | limits))
    fake = session or FakeSession(None)
    app.dependency_overrides[get_db] = lambda: fake
    return TestClient(app, raise_server_exceptions=False), app


def post(client: TestClient, body: dict | None = None):
    return client.post("/auth/login", json=body or BODY, headers=ORIGIN)


USER = SimpleNamespace(id=1, email=EMAIL, timezone="UTC", password_hash="$argon2id$stored")


# --- rate limits run first ---------------------------------------------------------------------

def test_ip_and_email_limit_runs_before_the_lookup_and_any_argon2(calls: Calls) -> None:
    session = FakeSession(USER)
    client, app = make_client(session)
    for _ in range(5):
        app.state.rate_limiter.check_login("unknown", EMAIL)  # this client's quota
    response = post(client)
    assert response.status_code == 429 and "retry-after" in response.headers
    assert (calls.verify, calls.dummy, session.lookups) == ([], [], 0)


def test_general_ip_limit_runs_before_the_lookup_and_any_argon2(calls: Calls) -> None:
    session = FakeSession(USER)
    client, app = make_client(session, login_ip_attempts=3)
    for i in range(3):
        app.state.rate_limiter.check_login("unknown", f"other{i}@example.com")
    response = post(client)  # a fresh email, but the IP is out of attempts
    assert response.status_code == 429
    assert (calls.verify, calls.dummy, session.lookups) == ([], [], 0)


def test_rate_limited_unknown_email_gets_no_dummy_verification(calls: Calls) -> None:
    client, app = make_client(FakeSession(None), login_email_attempts=1)
    assert post(client).status_code == 401
    assert len(calls.dummy) == 1
    assert post(client).status_code == 429
    assert len(calls.dummy) == 1  # the rejected request did no Argon2 work


def test_429_leaks_nothing(calls: Calls) -> None:
    client, app = make_client(FakeSession(USER), login_email_attempts=1)
    post(client)
    response = post(client)
    assert response.status_code == 429
    for leaked in (EMAIL, PASSWORD, "unknown", "person"):
        assert leaked not in response.text


# --- unknown email vs wrong password ---------------------------------------------------------------

def test_unknown_email_runs_dummy_verification_and_nothing_else(calls: Calls) -> None:
    session = FakeSession(None)
    client, _ = make_client(session)
    response = post(client)
    assert (response.status_code, response.json()) == (401, GENERIC_401)
    assert calls.dummy == [PASSWORD] and calls.verify == []
    assert session.writes == []  # no user, no session, no commit
    assert "set-cookie" not in response.headers


def test_wrong_password_verifies_for_real_and_returns_the_same_401(calls: Calls) -> None:
    session = FakeSession(USER)
    client, _ = make_client(session)
    wrong = post(client)
    assert calls.verify == [(PASSWORD, "$argon2id$stored")] and calls.dummy == []
    assert session.writes == [] and "set-cookie" not in wrong.headers

    unknown_client, _ = make_client(FakeSession(None))
    unknown = post(unknown_client)
    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json()) == (401, GENERIC_401)
    assert wrong.headers.get("content-type") == unknown.headers.get("content-type")


# --- 503 is never an authentication failure ----------------------------------------------------------

@pytest.mark.parametrize("user", [None, USER], ids=["unknown-email", "existing-email"])
def test_argon2_saturation_is_503_not_401(calls: Calls, user, caplog) -> None:
    calls.error = PasswordHashingBusyError("busy")
    session = FakeSession(user)
    client, _ = make_client(session)
    with caplog.at_level(logging.DEBUG):
        response = post(client)
    assert response.status_code == 503
    assert response.json() == {"detail": "Service temporarily busy. Please try again shortly."}
    assert response.headers["access-control-allow-origin"] == "https://ritma.app"
    assert session.writes == []
    assert PASSWORD not in response.text + caplog.text


def test_unexpected_errors_are_generic(calls: Calls) -> None:
    calls.error = RuntimeError("postgresql://user:dbsecret@host SELECT * FROM users")
    client, _ = make_client(FakeSession(USER))
    response = post(client)
    assert response.status_code == 500
    for leaked in ("dbsecret", "SELECT", "postgresql", PASSWORD, EMAIL):
        assert leaked not in response.text


# --- input handling ----------------------------------------------------------------------------------

def test_invalid_body_is_422_without_echoing_the_password(calls: Calls, caplog) -> None:
    client, _ = make_client()
    with caplog.at_level(logging.DEBUG):
        response = client.post("/auth/login", json={"email": "nope", "password": PASSWORD}, headers=ORIGIN)
    assert response.status_code == 422
    assert PASSWORD not in response.text + caplog.text
    assert calls.verify == [] and calls.dummy == []


def test_email_is_normalized_before_limiting_and_lookup(calls: Calls) -> None:
    client, app = make_client(FakeSession(None), login_email_attempts=2)
    for variant in ("  Person@Example.COM ", "PERSON@example.com"):
        assert post(client, {"email": variant, "password": PASSWORD}).status_code == 401
    assert post(client, {"email": EMAIL, "password": PASSWORD}).status_code == 429  # same key


def test_login_needs_an_allowed_origin(calls: Calls) -> None:
    client, _ = make_client()
    assert client.post("/auth/login", json=BODY).status_code == 403
    assert client.post("/auth/login", json=BODY, headers={"Origin": "https://evil.example"}).status_code == 403
    assert calls.verify == [] and calls.dummy == []
