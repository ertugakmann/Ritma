import os
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session


def pytest_configure(config: pytest.Config) -> None:
    """Make unit tests independent of a developer's .env.

    Fake, non-secret values let Settings load. Integration tests (-m integration)
    are the exception: they must use the real settings from .env.
    """
    if "integration" in (config.getoption("markexpr") or "").replace("not integration", ""):
        return
    os.environ["POSTGRES_USER"] = "test_user"
    os.environ["POSTGRES_PASSWORD"] = "test-password-not-real"
    os.environ["POSTGRES_DB"] = "test_db"
    os.environ["FRONTEND_ORIGINS"] = "https://ritma.app"
    os.environ["ENVIRONMENT"] = "production"
    os.environ["TRUSTED_PROXIES"] = ""
    os.environ["ARGON2_MAX_CONCURRENCY"] = "2"
    os.environ["ARGON2_ACQUIRE_TIMEOUT_SECONDS"] = "5"


@pytest.fixture
def scoped_engine() -> Iterator[Engine]:
    """Real PostgreSQL with all tables in a throwaway schema (integration tests only).

    schema_translate_map only affects ORM/Core constructs, so never run raw text() SQL
    against model tables with this engine.
    """
    import app.models  # noqa: F401  (registers the tables)
    from app.db.base import Base
    from app.db.session import get_engine

    schema = f"test_{uuid.uuid4().hex[:8]}"
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped = engine.execution_options(schema_translate_map={None: schema})
    Base.metadata.create_all(scoped)
    yield scoped  # type: ignore[misc]
    with engine.begin() as conn:
        conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


@pytest.fixture
def build_app(scoped_engine: Engine, monkeypatch: pytest.MonkeyPatch):
    """Factory for an app wired to the throwaway schema (integration tests only)."""
    from fastapi import FastAPI

    from app.api.deps import CurrentUser
    from app.core.config import get_settings
    from app.db.session import get_db
    from app.main import create_app

    def build(environment: str = "production", origin: str = "https://ritma.app") -> FastAPI:
        monkeypatch.setenv("ENVIRONMENT", environment)
        monkeypatch.setenv("FRONTEND_ORIGINS", origin)
        monkeypatch.setenv("TRUSTED_PROXIES", "")
        monkeypatch.setenv("RATE_LIMIT_REGISTER_IP_ATTEMPTS", "10000")
        monkeypatch.setenv("RATE_LIMIT_LOGIN_EMAIL_ATTEMPTS", "10000")
        monkeypatch.setenv("RATE_LIMIT_LOGIN_IP_ATTEMPTS", "10000")
        get_settings.cache_clear()
        app = create_app()

        def db_per_request() -> Iterator[Session]:
            with Session(scoped_engine, autoflush=False, expire_on_commit=False) as session:
                yield session

        app.dependency_overrides[get_db] = db_per_request

        @app.get("/_me")
        def me(user: CurrentUser) -> dict[str, str]:
            return {"email": user.email}

        return app

    yield build
    get_settings.cache_clear()


@pytest.fixture
def app(build_app):
    return build_app()


@pytest.fixture
def client(app):
    from fastapi.testclient import TestClient

    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def db(scoped_engine: Engine) -> Iterator[Session]:
    with Session(scoped_engine) as session:
        yield session
