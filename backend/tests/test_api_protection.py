"""CORS, Origin check, safe validation errors and startup warm-up (no database)."""
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core import security
from app.core.config import Settings, get_settings
from app.main import create_app
from app.schemas.auth import RegisterRequest

ALLOWED = "https://ritma.app"
SECRET_PASSWORD = "SuperSecret-Password-123!"


class Echo(BaseModel):
    name: str


@pytest.fixture
def client() -> TestClient:
    app = create_app()

    @app.get("/_probe")
    def probe_get() -> dict[str, str]:
        return {"ok": "get"}

    for method in ("post", "put", "patch", "delete"):
        getattr(app, method)("/_probe")(lambda: {"ok": "unsafe"})

    @app.post("/_register")
    def probe_register(body: RegisterRequest) -> dict[str, str]:
        return {"ok": "registered"}

    return TestClient(app)


# --- Origin check -----------------------------------------------------------------

@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_unsafe_methods_with_allowed_origin_pass(client: TestClient, method: str) -> None:
    response = getattr(client, method)("/_probe", headers={"Origin": ALLOWED})
    assert response.status_code == 200


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
@pytest.mark.parametrize("origin", [
    "https://evil.example", "http://ritma.app", "https://ritma.app:8443", "https://ritma.app/",
    "https://api.ritma.app", "https://evil.ritma.app", "https://ritma.app.evil.example", "null", "",
])
def test_unsafe_methods_with_untrusted_origin_get_403(client: TestClient, method: str, origin: str) -> None:
    response = getattr(client, method)("/_probe", headers={"Origin": origin})
    assert response.status_code == 403
    assert response.json() == {"detail": "Origin not allowed"}


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_unsafe_methods_without_origin_get_403(client: TestClient, method: str) -> None:
    assert getattr(client, method)("/_probe").status_code == 403


def test_referer_is_not_a_fallback(client: TestClient) -> None:
    response = client.post("/_probe", headers={"Referer": f"{ALLOWED}/login"})
    assert response.status_code == 403


def test_safe_methods_need_no_origin(client: TestClient) -> None:
    assert client.get("/_probe").status_code == 200
    assert client.get("/_probe", headers={"Origin": "https://evil.example"}).status_code == 200
    assert client.head("/health").status_code != 403  # 405: no HEAD route, but not blocked by Origin
    assert client.options("/_probe").status_code != 403


@pytest.mark.parametrize("origins", [
    [ALLOWED, "https://evil.example"], ["https://evil.example", ALLOWED], [ALLOWED, ALLOWED],
])
def test_repeated_origin_headers_are_rejected_in_any_order(client: TestClient, origins: list[str]) -> None:
    headers = [("Origin", origin) for origin in origins]
    assert client.request("POST", "/_probe", headers=headers).status_code == 403


@pytest.mark.parametrize("method", ["PROPFIND", "TRACE", "LOCK"])
def test_every_non_safe_method_needs_an_origin(client: TestClient, method: str) -> None:
    assert client.request(method, "/_probe").status_code == 403
    assert client.request(method, "/_probe", headers={"Origin": "https://evil.example"}).status_code == 403
    # With a valid Origin the request gets past the check (no such route/method: 405).
    assert client.request(method, "/_probe", headers={"Origin": ALLOWED}).status_code == 405


def test_bad_origin_with_invalid_body_is_403_not_422(client: TestClient) -> None:
    for headers in ({"Origin": "https://evil.example"}, {}):
        response = client.post("/_register", headers=headers, json={"email": "nope"})
        assert response.status_code == 403
    assert client.post("/_register", headers={"Origin": ALLOWED}, json={"email": "nope"}).status_code == 422


def test_preflight_is_not_blocked_by_origin_check(client: TestClient) -> None:
    response = client.options("/_probe", headers={"Origin": ALLOWED, "Access-Control-Request-Method": "DELETE"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED


# --- CORS ----------------------------------------------------------------------------

def test_cors_allows_credentials_for_the_exact_origin_only(client: TestClient) -> None:
    ok = client.get("/_probe", headers={"Origin": ALLOWED})
    assert ok.headers["access-control-allow-origin"] == ALLOWED
    assert ok.headers["access-control-allow-credentials"] == "true"
    bad = client.get("/_probe", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in bad.headers


def test_cors_preflight_is_restricted(client: TestClient) -> None:
    preflight = client.options(
        "/_probe",
        headers={"Origin": ALLOWED, "Access-Control-Request-Method": "POST",
                 "Access-Control-Request-Headers": "content-type"},
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == ALLOWED
    assert preflight.headers["access-control-allow-credentials"] == "true"
    assert "*" not in preflight.headers["access-control-allow-origin"]

    other = client.options("/_probe", headers={"Origin": "https://evil.example",
                                                "Access-Control-Request-Method": "POST"})
    assert other.status_code == 400
    assert "access-control-allow-origin" not in other.headers

    header = client.options("/_probe", headers={"Origin": ALLOWED, "Access-Control-Request-Method": "POST",
                                                "Access-Control-Request-Headers": "x-custom"})
    assert header.status_code == 400


def test_development_origin_is_configurable_without_changing_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None, postgres_user="u", postgres_password="p", postgres_db="d").allowed_origins == [ALLOWED]  # type: ignore[call-arg]
    monkeypatch.setenv("ENVIRONMENT", "development")  # http origins are refused in production
    monkeypatch.setenv("FRONTEND_ORIGINS", f"{ALLOWED}, http://localhost:3000")
    get_settings.cache_clear()
    try:
        dev = TestClient(create_app())
        assert dev.get("/health", headers={"Origin": "http://localhost:3000"}).headers[
            "access-control-allow-origin"] == "http://localhost:3000"
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("value", [
    "*", "ritma.app", "https://ritma.app/", "https://ritma.app/path", "ftp://ritma.app",
    "https://a.com,*", "", "https://user@ritma.app", "https://user:pw@ritma.app", "https://ritma.app:",
    "https://ritma.app:abc", "HTTPS://ritma.app", "https://ritma.app?x=1", "https://ritma.app#x",
    "https://ritma.app,", "https://ritma .app", "https://*.ritma.app",
])
def test_invalid_origin_settings_are_rejected(value: str) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(_env_file=None, postgres_user="u", postgres_password="p", postgres_db="d", frontend_origins=value)  # type: ignore[call-arg]


# --- safe validation errors ------------------------------------------------------------

def test_422_does_not_echo_the_submitted_password(client: TestClient) -> None:
    response = client.post(
        "/_register", headers={"Origin": ALLOWED},
        json={"email": "not-an-email", "password": SECRET_PASSWORD[:8], "timezone": "Mars/Olympus"},
    )
    assert response.status_code == 422
    assert "Super" not in response.text and SECRET_PASSWORD[:8] not in response.text
    errors = response.json()["detail"]
    assert {tuple(e["loc"]) for e in errors} == {("body", "email"), ("body", "password"), ("body", "timezone")}
    for error in errors:
        assert set(error) == {"loc", "msg", "type"} and error["msg"]


def test_422_for_a_too_long_password_does_not_echo_it(client: TestClient) -> None:
    response = client.post(
        "/_register", headers={"Origin": ALLOWED},
        json={"email": "a@example.com", "password": SECRET_PASSWORD * 30, "timezone": "UTC"},
    )
    assert response.status_code == 422
    assert SECRET_PASSWORD not in response.text


def test_422_for_malformed_json_does_not_echo_the_body(client: TestClient) -> None:
    response = client.post(
        "/_register", headers={"Origin": ALLOWED, "Content-Type": "application/json"},
        content=f'{{"password": "{SECRET_PASSWORD}", ',
    )
    assert response.status_code == 422
    assert SECRET_PASSWORD not in response.text


def test_valid_request_passes(client: TestClient) -> None:
    response = client.post(
        "/_register", headers={"Origin": ALLOWED},
        json={"email": "a@example.com", "password": SECRET_PASSWORD, "timezone": "UTC"},
    )
    assert response.status_code == 200


# --- startup warm-up -------------------------------------------------------------------

def test_dummy_hash_is_built_at_startup_not_on_first_use(monkeypatch: pytest.MonkeyPatch) -> None:
    class Recorder:
        def __init__(self) -> None:
            self.hashed = 0

        def hash(self, password: str) -> str:
            self.hashed += 1
            return "stub-dummy-hash"

        def verify(self, password_hash: str, password: str) -> bool:
            return False

    stub = Recorder()
    monkeypatch.setattr(security, "_hasher", stub)
    security._dummy_password_hash.cache_clear()
    try:
        app = create_app()
        assert stub.hashed == 0  # creating the app (import time) does no hashing
        with TestClient(app):
            assert stub.hashed == 1  # startup warmed it
            security.verify_dummy_password("guess")
            security.verify_dummy_password("guess")
            assert stub.hashed == 1  # later dummy checks reuse it
    finally:
        security._dummy_password_hash.cache_clear()


def test_startup_does_not_open_database_connections(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.db import session

    def forbidden(*_a: object, **_k: object) -> None:
        raise AssertionError("startup must not touch the database")

    monkeypatch.setattr(session, "get_engine", forbidden)
    with TestClient(create_app()) as test_client:
        assert test_client.get("/health").status_code == 200


@pytest.mark.parametrize("value", [
    "https://ritma.app", "http://localhost:3000", "https://ritma.app, http://localhost:3000",
    "http://127.0.0.1:3000", "http://[::1]:3000",
])
def test_valid_origin_settings_are_accepted(value: str) -> None:
    settings = Settings(_env_file=None, postgres_user="u", postgres_password="p", postgres_db="d", frontend_origins=value, environment="development")  # type: ignore[call-arg]
    assert settings.allowed_origins == [origin.strip() for origin in value.split(",")]
