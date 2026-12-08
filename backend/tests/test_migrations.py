"""Alembic migrations against real PostgreSQL (`pytest -m integration`).

Runs in a throwaway database (never the dev one). Alembic runs as a subprocess
with POSTGRES_DB overridden, because env.py uses the app's cached engine.
"""
import os
import subprocess
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from app.core.config import get_settings

pytestmark = pytest.mark.integration

BACKEND_DIR = Path(__file__).resolve().parents[1]
EXPECTED_TABLES = {
    "users", "auth_sessions", "programmes", "programme_days", "exercises",
    "programme_exercises", "workout_sessions", "workout_session_exercises", "workout_sets",
}


@pytest.fixture
def temp_db() -> Iterator[str]:
    name = f"ritma_migration_test_{uuid.uuid4().hex[:8]}"
    # connect_timeout like the app's engine: without it, a host that resolves to an
    # unreachable address first (e.g. localhost -> ::1) can make a connect wait forever.
    admin = create_engine(
        get_settings().database_url.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": 3},
    )
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    yield name
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


def alembic(db: str, *args: str) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_DIR, env={**os.environ, "POSTGRES_DB": db},
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout + result.stderr


def query(db: str, sql: str) -> list:
    engine = create_engine(get_settings().database_url.set(database=db), connect_args={"connect_timeout": 3})
    with engine.connect() as conn:
        rows = conn.execute(text(sql)).all()
    engine.dispose()
    return rows


def tables(db: str) -> set[str]:
    rows = query(db, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    return {r[0] for r in rows} - {"alembic_version"}


def test_upgrade_downgrade_upgrade(temp_db: str) -> None:
    alembic(temp_db, "upgrade", "head")
    assert tables(temp_db) == EXPECTED_TABLES
    assert "0001 (head)" in alembic(temp_db, "current")

    alembic(temp_db, "downgrade", "-1")
    assert tables(temp_db) == set()

    alembic(temp_db, "upgrade", "head")
    assert tables(temp_db) == EXPECTED_TABLES


def test_partial_indexes_created_with_where_clauses(temp_db: str) -> None:
    alembic(temp_db, "upgrade", "head")
    indexes = dict(query(temp_db, "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'"))
    assert "WHERE ((status)::text = 'active'::text)" in indexes["uq_programmes_one_active_per_user"]
    assert "UNIQUE" in indexes["uq_programmes_one_active_per_user"]
    assert "WHERE (user_id IS NULL)" in indexes["uq_exercises_shared_name"]
    assert "WHERE (user_id IS NOT NULL)" in indexes["uq_exercises_user_name"]
    assert "lower(" in indexes["uq_users_email_lower"]


def test_migrations_match_models(temp_db: str) -> None:
    """`alembic check` fails if the models changed without a new migration."""
    alembic(temp_db, "upgrade", "head")
    assert "No new upgrade operations detected" in alembic(temp_db, "check")
