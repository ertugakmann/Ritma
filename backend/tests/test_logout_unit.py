"""Logout without a database."""
import logging

import pytest
from fastapi import Response
from fastapi.testclient import TestClient

from app.api.deps import delete_session_cookie, set_session_cookie
from app.core.config import Settings
from app.db.session import get_db
from app.main import create_app

ORIGIN = {"Origin": "https://ritma.app"}
TOKEN = "T" * 43


class FakeSession:
    def __init__(self, fail_commit: bool = False) -> None:
        self.statements, self.commits, self.fail_commit = [], 0, fail_commit

    def execute(self, statement: object) -> None:
        self.statements.append(statement)

    def commit(self) -> None:
        if self.fail_commit:
            raise RuntimeError("postgresql://user:dbsecret@host connection lost")
        self.commits += 1


def make(session: FakeSession) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: session
    return TestClient(app, raise_server_exceptions=False)


def logout(client: TestClient, cookie: str | None = None):
    headers = {**ORIGIN, **({"Cookie": f"ritma_session={cookie}"} if cookie is not None else {})}
    return client.post("/auth/logout", headers=headers)


@pytest.mark.parametrize("cookie", [None, "", "garbage", "x" * 42, "x" * 43 + "!", "a b" * 15])
def test_missing_or_malformed_cookie_is_204_cleared_and_never_touches_the_database(cookie) -> None:
    session = FakeSession()
    response = logout(make(session), cookie)
    assert response.status_code == 204 and response.content == b""
    assert session.statements == []
    assert "ritma_session=" in response.headers["set-cookie"] and "max-age=0" in response.headers["set-cookie"].lower()


def test_well_formed_token_issues_one_delete_and_commits_before_the_204() -> None:
    session = FakeSession()
    response = logout(make(session), TOKEN)
    assert response.status_code == 204
    assert len(session.statements) == 1 and session.commits == 1


def test_commit_failure_is_a_generic_500_and_does_not_clear_the_cookie(caplog) -> None:
    with caplog.at_level(logging.DEBUG):
        response = logout(make(FakeSession(fail_commit=True)), TOKEN)
    assert response.status_code == 500
    assert "set-cookie" not in response.headers  # no false "you are logged out"
    for leaked in ("dbsecret", "postgresql", TOKEN):
        assert leaked not in response.text and leaked not in caplog.text


def test_logout_needs_an_allowed_origin() -> None:
    client = make(FakeSession())
    assert client.post("/auth/logout").status_code == 403
    assert client.post("/auth/logout", headers={"Origin": "https://evil.example"}).status_code == 403


def test_logout_logs_nothing_sensitive(caplog) -> None:
    with caplog.at_level(logging.DEBUG):
        logout(make(FakeSession()), TOKEN)
    assert TOKEN not in caplog.text


@pytest.mark.parametrize(
    "environment, origin", [("production", "https://ritma.app"), ("development", "http://localhost:3000")]
)
def test_clearing_cookie_attributes_match_the_original_cookie(environment: str, origin: str) -> None:
    settings = Settings(_env_file=None, postgres_user="u", postgres_password="p", postgres_db="d",
                        environment=environment, frontend_origins=origin)  # type: ignore[call-arg]
    set_response, clear_response = Response(), Response()
    set_session_cookie(set_response, TOKEN, settings)
    delete_session_cookie(clear_response, settings)

    def attrs(response: Response) -> dict[str, str]:
        parts = [p.strip() for p in response.headers["set-cookie"].split(";")]
        name, _, value = parts[0].partition("=")
        out = {"name": name, "value": value}
        for part in parts[1:]:
            key, _, val = part.partition("=")
            out[key.lower()] = val.lower()
        return out

    original, cleared = attrs(set_response), attrs(clear_response)
    for key in ("name", "path", "samesite", "httponly", "secure", "domain"):
        assert original.get(key) == cleared.get(key), key
    assert cleared["max-age"] == "0" and cleared["value"] in ("", '""') and "domain" not in cleared
    assert ("secure" in cleared) == (environment == "production")
