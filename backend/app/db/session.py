from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    """Create the engine once, on first use (no connection is opened here)."""
    return create_engine(
        get_settings().database_url,
        pool_pre_ping=True,  # detect connections dropped by the server
        hide_parameters=True,  # keep emails/password hashes out of error messages and logs
        connect_args={"connect_timeout": 3},  # fail fast when the DB is down
    )


@lru_cache
def _session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed."""
    with _session_factory()() as session:
        yield session
