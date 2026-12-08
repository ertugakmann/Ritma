"""Plain helpers shared by the auth integration tests."""
import re

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.sessions import SESSION_COOKIE_NAME

ORIGIN = {"Origin": "https://ritma.app"}
PASSWORD = "Sup3r-Secret-Passphrase!"


def _headers(cookie: str | None) -> dict[str, str]:
    return {**ORIGIN, **({"Cookie": f"{SESSION_COOKIE_NAME}={cookie}"} if cookie else {})}


def register(client: TestClient, email: str = "person@example.com", cookie: str | None = None, **overrides: str):
    client.cookies.clear()  # send only what the test asks for, never the client's jar
    body = {"email": email, "password": PASSWORD, "timezone": "Europe/London", **overrides}
    return client.post("/auth/register", json=body, headers=_headers(cookie))


def login(client: TestClient, email: str = "person@example.com", password: str = PASSWORD, cookie: str | None = None):
    client.cookies.clear()
    return client.post("/auth/login", json={"email": email, "password": password}, headers=_headers(cookie))


def token_of(response) -> str:
    match = re.match(rf"{SESSION_COOKIE_NAME}=([^;]+)", response.headers["set-cookie"])
    assert match
    return match.group(1)


def me(client: TestClient, token: str | None):
    client.cookies.clear()
    headers = {"Cookie": f"{SESSION_COOKIE_NAME}={token}"} if token else {}
    return client.get("/_me", headers=headers)


def count(db: Session, model) -> int:
    db.expire_all()
    return db.scalar(select(func.count()).select_from(model))
