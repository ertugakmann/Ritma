"""Unexpected exceptions become a generic JSON 500 that still carries CORS headers."""
import asyncio
import logging

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.api.errors import UnhandledErrorMiddleware
from app.main import create_app

ALLOWED = "https://ritma.app"
SECRET = "postgresql://user:dbpassword@host/db INSERT INTO users (password_hash) VALUES ('$argon2id$x')"


class Body(BaseModel):
    name: str


@pytest.fixture
def client() -> TestClient:
    app = create_app()

    @app.get("/_boom")
    def boom_get() -> None:
        raise RuntimeError(SECRET)

    @app.post("/_boom")
    def boom_post(body: Body) -> None:
        raise ValueError(SECRET)

    @app.get("/_http")
    def http_error() -> None:
        raise HTTPException(418, "teapot")

    @app.post("/_validated")
    def validated(body: Body) -> dict[str, str]:
        return {"name": body.name}

    return TestClient(app, raise_server_exceptions=False)


# --- the 500 itself --------------------------------------------------------------------------

@pytest.mark.parametrize("method", ["get", "post"])
def test_unexpected_exception_is_a_generic_json_500(client: TestClient, method: str) -> None:
    kwargs = {"json": {"name": "x"}} if method == "post" else {}
    response = getattr(client, method)("/_boom", headers={"Origin": ALLOWED}, **kwargs)
    assert response.status_code == 500
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"detail": "Internal server error"}
    for leaked in ("dbpassword", "postgresql", "INSERT", "argon2", "RuntimeError", "ValueError", "Traceback"):
        assert leaked not in response.text


# --- CORS on the 500 ----------------------------------------------------------------------------

@pytest.mark.parametrize("method", ["get", "post"])
def test_500_for_an_allowed_origin_has_the_credentialed_cors_headers(client: TestClient, method: str) -> None:
    kwargs = {"json": {"name": "x"}} if method == "post" else {}
    response = getattr(client, method)("/_boom", headers={"Origin": ALLOWED}, **kwargs)
    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == ALLOWED  # exact origin, never "*"
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "origin" in response.headers["vary"].lower()


def test_500_for_a_disallowed_origin_gets_no_cors_headers(client: TestClient) -> None:
    for origin in ("https://evil.example", "http://ritma.app", "null"):
        response = client.get("/_boom", headers={"Origin": origin})
        assert response.status_code == 500
        # Without Allow-Origin the browser blocks the response. (Starlette always adds
        # Allow-Credentials on simple requests when credentials are enabled; that is
        # existing behaviour and harmless on its own.)
        assert "access-control-allow-origin" not in response.headers


def test_500_without_an_origin_header_has_no_cors_headers(client: TestClient) -> None:
    response = client.get("/_boom")
    assert response.status_code == 500 and "access-control-allow-origin" not in response.headers


def test_a_disallowed_unsafe_request_is_still_rejected_before_reaching_the_route(client: TestClient) -> None:
    for headers in ({"Origin": "https://evil.example"}, {}):
        response = client.post("/_boom", json={"name": "x"}, headers=headers)
        assert response.status_code == 403 and response.json() == {"detail": "Origin not allowed"}


# --- other behaviour is unchanged -------------------------------------------------------------------------

def test_handled_http_errors_and_validation_errors_are_untouched(client: TestClient) -> None:
    teapot = client.get("/_http", headers={"Origin": ALLOWED})
    assert (teapot.status_code, teapot.json()) == (418, {"detail": "teapot"})
    assert teapot.headers["access-control-allow-origin"] == ALLOWED

    invalid = client.post("/_validated", json={"nope": 1}, headers={"Origin": ALLOWED})
    assert invalid.status_code == 422
    assert set(invalid.json()["detail"][0]) == {"loc", "msg", "type"}  # still sanitized

    assert client.get("/missing", headers={"Origin": ALLOWED}).status_code == 404


def test_preflight_still_works(client: TestClient) -> None:
    response = client.options(
        "/_boom", headers={"Origin": ALLOWED, "Access-Control-Request-Method": "POST",
                           "Access-Control-Request-Headers": "content-type"},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED
    assert response.headers["access-control-allow-credentials"] == "true"
    bad = client.options("/_boom", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert bad.status_code == 400 and "access-control-allow-origin" not in bad.headers


# --- logging ---------------------------------------------------------------------------------------------------

def test_the_error_is_logged_without_message_body_cookies_or_query(client: TestClient, caplog) -> None:
    with caplog.at_level(logging.DEBUG):
        client.post(
            "/_boom?token=query-secret",
            json={"name": "body-secret-password"},
            headers={"Origin": ALLOWED, "Cookie": "ritma_session=cookie-secret-token", "Authorization": "Bearer hdr-secret"},
        )
    records = [r for r in caplog.records if r.name == "app.api.errors"]
    assert len(records) == 1 and records[0].levelno == logging.ERROR
    message = records[0].getMessage()
    assert "ValueError" in message and "POST /_boom" in message and "boom_post" in message
    assert records[0].exc_info is None  # a traceback would print the exception message
    ours = " ".join(f"{r.getMessage()} {r.exc_text or ''} {r.args}" for r in records)
    for secret in ("dbpassword", "INSERT", "argon2", "query-secret", "body-secret", "cookie-secret", "hdr-secret"):
        assert secret not in ours  # (the test client's own httpx log line is not ours)


# --- scope of what is caught ------------------------------------------------------------------------------------

def run_asgi(app, scope_type: str = "http") -> list[dict]:
    sent: list[dict] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        sent.append(message)

    asyncio.run(app({"type": scope_type, "method": "GET", "path": "/x", "headers": [], "query_string": b""}, receive, send))
    return sent


@pytest.mark.parametrize("error", [asyncio.CancelledError, KeyboardInterrupt, SystemExit])
def test_cancellation_and_process_level_exceptions_are_not_swallowed(error: type[BaseException]) -> None:
    async def inner(scope, receive, send) -> None:
        raise error()

    with pytest.raises(error):
        run_asgi(UnhandledErrorMiddleware(inner))


def test_an_error_after_the_response_started_is_re_raised_not_double_sent() -> None:
    sent: list[dict] = []

    async def inner(scope, receive, send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError("late")

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def collect(message: dict) -> None:
        sent.append(message)

    with pytest.raises(RuntimeError):
        asyncio.run(UnhandledErrorMiddleware(inner)({"type": "http", "method": "GET", "path": "/x"}, receive, collect))
    assert [m["type"] for m in sent] == ["http.response.start"]  # no second response


def test_non_http_scopes_pass_straight_through() -> None:
    seen: list[str] = []

    async def inner(scope, receive, send) -> None:
        seen.append(scope["type"])

    asyncio.run(UnhandledErrorMiddleware(inner)({"type": "lifespan"}, None, None))
    assert seen == ["lifespan"]
