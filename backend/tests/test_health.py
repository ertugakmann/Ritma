from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.db.session import get_db
from app.main import create_app


class FakeSession:
    """Stands in for a SQLAlchemy Session; no database involved."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.statements: list[str] = []

    def execute(self, statement: object) -> None:
        self.statements.append(str(statement))
        if self.error:
            raise self.error


def client_with_session(session: FakeSession) -> TestClient:
    app = create_app()

    def override() -> Iterator[FakeSession]:
        yield session

    app.dependency_overrides[get_db] = override
    return TestClient(app)


def test_app_starts_without_a_database() -> None:
    # Entering the context runs startup/shutdown; no DB connection may be needed.
    with TestClient(create_app()) as client:
        assert client.get("/health").status_code == 200


def test_health_returns_ok() -> None:
    client = TestClient(create_app())
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_db_ok_when_database_reachable() -> None:
    session = FakeSession()
    response = client_with_session(session).get("/health/db")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert session.statements == ["SELECT 1"]


def test_health_db_returns_503_without_leaking_details() -> None:
    secret_error = OperationalError(
        "SELECT 1",
        {},
        Exception(
            'connection to server at "db.internal" (10.0.0.5), port 5433 failed: '
            'password authentication failed for user "test_user" '
            "postgresql+psycopg://test_user:test-password-not-real@db.internal/test_db"
        ),
    )
    response = client_with_session(FakeSession(secret_error)).get("/health/db")

    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
    for leaked in ("test_user", "test-password-not-real", "db.internal", "10.0.0.5", "psycopg"):
        assert leaked not in response.text


@pytest.mark.integration
def test_health_db_against_real_postgres() -> None:
    """Needs PostgreSQL: `docker compose up -d postgres` and a root .env."""
    response = TestClient(create_app()).get("/health/db")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
