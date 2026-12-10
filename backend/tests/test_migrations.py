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
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings

pytestmark = pytest.mark.integration

BACKEND_DIR = Path(__file__).resolve().parents[1]
EXPECTED_TABLES = {
    "users", "auth_sessions", "programmes", "programme_days", "exercises",
    "programme_exercises", "workout_sessions", "workout_session_exercises", "workout_sets",
    "schedule_history",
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


HEAD = "0004"


def execute(db: str, sql: str, **params: object) -> None:
    engine = create_engine(get_settings().database_url.set(database=db), connect_args={"connect_timeout": 3})
    with engine.begin() as conn:
        conn.execute(text(sql), params)
    engine.dispose()


def schema(db: str) -> dict[str, list]:
    """The application schema as PostgreSQL sees it: columns, constraints and indexes."""
    return {
        "columns": query(db, """
            SELECT table_name, column_name, data_type, character_maximum_length, numeric_precision,
                   numeric_scale, is_nullable, column_default
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name <> 'alembic_version'
            ORDER BY table_name, column_name"""),
        "constraints": query(db, """
            SELECT rel.relname, con.conname, pg_get_constraintdef(con.oid)
            FROM pg_constraint con JOIN pg_class rel ON rel.oid = con.conrelid
            JOIN pg_namespace ns ON ns.oid = rel.relnamespace
            WHERE ns.nspname = 'public' AND rel.relname <> 'alembic_version'
            ORDER BY rel.relname, con.conname"""),
        "indexes": query(db, """
            SELECT tablename, indexname, indexdef FROM pg_indexes
            WHERE schemaname = 'public' AND tablename <> 'alembic_version'
            ORDER BY tablename, indexname"""),
    }


def test_upgrade_downgrade_upgrade(temp_db: str) -> None:
    alembic(temp_db, "upgrade", "0001")
    schema_0001 = schema(temp_db)

    alembic(temp_db, "upgrade", "0002")
    schema_0002 = schema(temp_db)

    alembic(temp_db, "upgrade", "0003")
    schema_0003 = schema(temp_db)

    alembic(temp_db, "upgrade", "head")
    assert tables(temp_db) == EXPECTED_TABLES
    assert f"{HEAD} (head)" in alembic(temp_db, "current")
    assert schema(temp_db) not in (schema_0001, schema_0002, schema_0003)

    alembic(temp_db, "downgrade", "-1")  # back to exactly the 0003 schema, nothing left over
    assert "0003" in alembic(temp_db, "current")
    assert schema(temp_db) == schema_0003
    alembic(temp_db, "downgrade", "-1")  # then 0002
    assert "0002" in alembic(temp_db, "current")
    assert schema(temp_db) == schema_0002
    alembic(temp_db, "downgrade", "-1")  # and then to exactly the 0001 schema
    assert "0001" in alembic(temp_db, "current")
    assert schema(temp_db) == schema_0001

    alembic(temp_db, "downgrade", "base")
    assert tables(temp_db) == set()

    alembic(temp_db, "upgrade", "head")
    assert tables(temp_db) == EXPECTED_TABLES
    assert f"{HEAD} (head)" in alembic(temp_db, "current")


def test_0002_adds_only_the_approved_schema(temp_db: str) -> None:
    alembic(temp_db, "upgrade", "0001")
    before = schema(temp_db)
    alembic(temp_db, "upgrade", "0002")
    after = schema(temp_db)
    added = {kind: sorted(set(map(tuple, after[kind])) - set(map(tuple, before[kind]))) for kind in after}
    removed = {kind: sorted(set(map(tuple, before[kind])) - set(map(tuple, after[kind]))) for kind in after}
    assert removed == {"columns": [], "constraints": [], "indexes": []}  # nothing existing changed
    assert [(t, c) for t, c, *_ in added["columns"]] == [
        ("workout_session_exercises", "completed"),
        ("workout_session_exercises", "target_reps"),
        ("workout_session_exercises", "target_sets"),
        ("workout_session_exercises", "target_weight"),
        ("workout_sessions", "title"),
    ]
    assert [name for _, name, _ in added["constraints"]] == [
        "ck_workout_session_exercises_target_reps",
        "ck_workout_session_exercises_target_sets",
        "ck_workout_session_exercises_target_weight",
    ]
    assert [name for _, name, _ in added["indexes"]] == [
        "ix_workout_sessions_user_started_id",
        "uq_workout_sessions_one_active_per_user",
    ]


def test_0002_migrates_existing_rows_safely(temp_db: str) -> None:
    alembic(temp_db, "upgrade", "0001")
    execute(temp_db, "INSERT INTO users (id, email, password_hash, timezone) VALUES (1, 'a@example.com', 'h', 'UTC')")
    execute(temp_db, "INSERT INTO workout_sessions (id, user_id, status) VALUES (1, 1, 'in_progress')")
    execute(temp_db, "INSERT INTO workout_session_exercises (id, workout_session_id, name_snapshot, position) "
                     "VALUES (1, 1, 'Squat', 0), (2, 1, 'Row', 1)")
    alembic(temp_db, "upgrade", "head")
    assert query(temp_db, "SELECT title FROM workout_sessions") == [(None,)]
    assert query(temp_db, "SELECT id, completed, target_sets, target_reps, target_weight "
                          "FROM workout_session_exercises ORDER BY id") == [
        (1, False, None, None, None),
        (2, False, None, None, None),
    ]


def violated_constraint(db: str, sql: str) -> str | None:
    """Run one statement in its own transaction; the constraint it violated, or None if it succeeded."""
    try:
        execute(db, sql)
    except IntegrityError as exc:
        return exc.orig.diag.constraint_name
    return None


def test_0002_constraints_and_defaults_behave_in_the_migrated_schema(temp_db: str) -> None:
    """Against the schema built by the migrations (`alembic check` compares neither CHECK bodies
    nor server defaults, and the model tests use create_all)."""
    alembic(temp_db, "upgrade", "head")
    execute(temp_db, "INSERT INTO users (id, email, password_hash, timezone) VALUES "
                     "(1, 'a@example.com', 'h', 'UTC'), (2, 'b@example.com', 'h', 'UTC')")
    execute(temp_db, "INSERT INTO workout_sessions (user_id, status) VALUES (1, 'in_progress')")
    [(session,)] = query(temp_db, "SELECT id FROM workout_sessions")

    # completed: the server default creates false.
    execute(temp_db, "INSERT INTO workout_session_exercises (workout_session_id, name_snapshot, position) "
                     f"VALUES ({session}, 'Squat', 0)")
    assert query(temp_db, "SELECT completed FROM workout_session_exercises") == [(False,)]

    entry = ("INSERT INTO workout_session_exercises (workout_session_id, name_snapshot, position, {column}) "
             "VALUES ({session}, 'X', 1, {value})")
    for column, value, constraint in (
        ("target_sets", "0", "ck_workout_session_exercises_target_sets"),
        ("target_sets", "-1", "ck_workout_session_exercises_target_sets"),
        ("target_reps", "0", "ck_workout_session_exercises_target_reps"),
        ("target_reps", "-1", "ck_workout_session_exercises_target_reps"),
        ("target_weight", "-0.01", "ck_workout_session_exercises_target_weight"),
    ):
        assert violated_constraint(temp_db, entry.format(session=session, column=column, value=value)) == constraint, (column, value)
    for column, value in (("target_sets", "1"), ("target_reps", "1"), ("target_weight", "0"),
                          ("target_weight", "99999.99"), ("target_sets", "NULL")):
        assert violated_constraint(temp_db, entry.format(session=session, column=column, value=value)) is None, (column, value)
    with pytest.raises(IntegrityError) as not_null:  # completed is NOT NULL
        execute(temp_db, "INSERT INTO workout_session_exercises (workout_session_id, name_snapshot, position, completed) "
                         f"VALUES ({session}, 'X', 2, NULL)")
    assert not_null.value.orig.sqlstate == "23502"
    assert query(temp_db, "SELECT count(*) FROM workout_session_exercises WHERE completed IS NULL") == [(0,)]

    # The partial unique index: one in_progress session per user, any number of finished ones.
    one_active = "uq_workout_sessions_one_active_per_user"
    assert violated_constraint(temp_db, "INSERT INTO workout_sessions (user_id, status) VALUES (1, 'in_progress')") == one_active
    for status in ("completed", "completed", "abandoned", "abandoned"):
        completed_at = "now()" if status == "completed" else "NULL"
        assert violated_constraint(temp_db, f"INSERT INTO workout_sessions (user_id, status, completed_at) "
                                            f"VALUES (1, '{status}', {completed_at})") is None
    assert violated_constraint(temp_db, "INSERT INTO workout_sessions (user_id, status) VALUES (2, 'in_progress')") is None
    execute(temp_db, f"UPDATE workout_sessions SET status = 'completed', completed_at = now() WHERE id = {session}")
    assert violated_constraint(temp_db, "INSERT INTO workout_sessions (user_id, status) VALUES (1, 'in_progress')") is None


def test_0003_adds_only_the_approved_schema(temp_db: str) -> None:
    alembic(temp_db, "upgrade", "0002")
    before = schema(temp_db)
    alembic(temp_db, "upgrade", "0003")
    after = schema(temp_db)
    removed = {kind: sorted(set(map(tuple, before[kind])) - set(map(tuple, after[kind]))) for kind in after}
    assert removed == {"columns": [], "constraints": [], "indexes": []}
    added = {kind: sorted(set(map(tuple, after[kind])) - set(map(tuple, before[kind]))) for kind in after}
    assert [(t, c) for t, c, *_ in added["columns"] if t == "workout_sessions"] == [("workout_sessions", "is_planned")]
    assert {t for t, *_ in added["columns"]} == {"workout_sessions", "schedule_history"}
    assert sorted(n for t, n, _ in added["constraints"] if t == "schedule_history") == [
        "ck_schedule_history_weekdays", "schedule_history_pkey", "schedule_history_user_id_fkey",
        "uq_schedule_history_user_effective"]


def test_0003_migrates_existing_data(temp_db: str) -> None:
    alembic(temp_db, "upgrade", "0002")
    execute(temp_db, "INSERT INTO users (id, email, password_hash, timezone) VALUES "
                     "(1, 'a@example.com', 'h', 'Pacific/Auckland'), (2, 'b@example.com', 'h', 'UTC'), "
                     "(3, 'c@example.com', 'h', 'UTC'), (4, 'd@example.com', 'h', 'UTC')")
    execute(temp_db, "INSERT INTO programmes (id, user_id, name, status) VALUES "
                     "(1, 1, 'Active', 'active'), (2, 2, 'Draft', 'draft'), (3, 3, 'Old', 'archived'), (4, 4, 'Empty', 'active')")
    execute(temp_db, "INSERT INTO programme_days (id, programme_id, day_of_week, name) VALUES "
                     "(1, 1, 4, 'Fri'), (2, 1, 0, 'Mon'), (3, 2, 1, 'Tue'), (4, 3, 2, 'Wed')")
    execute(temp_db, "INSERT INTO workout_sessions (id, user_id, programme_day_id, status, completed_at) VALUES "
                     "(1, 1, 1, 'completed', now()), (2, 1, NULL, 'completed', now()), (3, 3, NULL, 'completed', now())")
    alembic(temp_db, "upgrade", "head")
    assert query(temp_db, "SELECT id, is_planned FROM workout_sessions ORDER BY id") == [(1, True), (2, False), (3, False)]
    # Only users with an active programme get a row: weekdays sorted, effective from today in their timezone.
    rows = query(temp_db, "SELECT h.user_id, h.weekdays, h.effective_from = (now() AT TIME ZONE u.timezone)::date "
                          "FROM schedule_history h JOIN users u ON u.id = h.user_id ORDER BY h.user_id")
    assert rows == [(1, [0, 4], True), (4, [], True)]


def test_0003_constraints(temp_db: str) -> None:
    alembic(temp_db, "upgrade", "0003")
    execute(temp_db, "INSERT INTO users (id, email, password_hash, timezone) VALUES (1, 'a@example.com', 'h', 'UTC')")
    insert = "INSERT INTO schedule_history (user_id, effective_from, weekdays) VALUES (1, '2026-12-01', '{{{}}}')"
    assert violated_constraint(temp_db, insert.format("0,6")) is None
    assert violated_constraint(temp_db, insert.format("1")) == "uq_schedule_history_user_effective"  # replaced in 0004
    for weekdays in ("7", "-1", "0,7"):
        assert violated_constraint(temp_db, insert.format(weekdays).replace("2026-12-01", "2026-12-02")) == \
            "ck_schedule_history_weekdays", weekdays
    assert violated_constraint(temp_db, insert.format("").replace("2026-12-01", "2026-12-03")) is None  # no plan
    execute(temp_db, "DELETE FROM users WHERE id = 1")
    assert query(temp_db, "SELECT count(*) FROM schedule_history") == [(0,)]  # cascades with the user


def test_0004_allows_several_rows_per_date_and_keeps_existing_ones(temp_db: str) -> None:
    alembic(temp_db, "upgrade", "0003")
    execute(temp_db, "INSERT INTO users (id, email, password_hash, timezone) VALUES "
                     "(1, 'a@example.com', 'h', 'UTC'), (2, 'b@example.com', 'h', 'UTC')")
    execute(temp_db, "INSERT INTO schedule_history (user_id, effective_from, weekdays) VALUES "
                     "(1, '2026-12-01', '{0,2}'), (2, '2026-12-01', '{}')")
    alembic(temp_db, "upgrade", "0004")
    assert query(temp_db, "SELECT user_id, effective_from::text, weekdays FROM schedule_history ORDER BY user_id") == [
        (1, "2026-12-01", [0, 2]), (2, "2026-12-01", [])]  # existing data untouched
    indexes = dict(query(temp_db, "SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'schedule_history'"))
    assert "uq_schedule_history_user_effective" not in indexes
    assert indexes["ix_schedule_history_user_effective"] == (
        "CREATE INDEX ix_schedule_history_user_effective ON public.schedule_history "
        "USING btree (user_id, effective_from, id)")
    insert = "INSERT INTO schedule_history (user_id, effective_from, weekdays) VALUES (1, '2026-12-01', '{{{}}}')"
    assert violated_constraint(temp_db, insert.format("4")) is None   # the same date again
    assert violated_constraint(temp_db, insert.format("")) is None
    assert violated_constraint(temp_db, insert.format("9")) == "ck_schedule_history_weekdays"  # still validated

    alembic(temp_db, "downgrade", "0003")  # keeps the last row per user and date, then the constraint returns
    assert query(temp_db, "SELECT user_id, effective_from::text, weekdays FROM schedule_history ORDER BY user_id") == [
        (1, "2026-12-01", []), (2, "2026-12-01", [])]
    assert violated_constraint(temp_db, insert.format("1")) == "uq_schedule_history_user_effective"


def test_partial_indexes_created_with_where_clauses(temp_db: str) -> None:
    alembic(temp_db, "upgrade", "head")
    indexes = dict(query(temp_db, "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'"))
    assert "WHERE ((status)::text = 'active'::text)" in indexes["uq_programmes_one_active_per_user"]
    assert "UNIQUE" in indexes["uq_programmes_one_active_per_user"]
    assert "WHERE (user_id IS NULL)" in indexes["uq_exercises_shared_name"]
    assert "WHERE (user_id IS NOT NULL)" in indexes["uq_exercises_user_name"]
    assert "lower(" in indexes["uq_users_email_lower"]
    # Exact definitions: `alembic check` does not compare partial-index predicates, so a wrong
    # WHERE clause in the migration would otherwise go unnoticed.
    assert indexes["uq_workout_sessions_one_active_per_user"] == (
        "CREATE UNIQUE INDEX uq_workout_sessions_one_active_per_user ON public.workout_sessions "
        "USING btree (user_id) WHERE ((status)::text = 'in_progress'::text)"
    )
    assert indexes["ix_workout_sessions_user_started_id"] == (
        "CREATE INDEX ix_workout_sessions_user_started_id ON public.workout_sessions "
        "USING btree (user_id, started_at DESC, id DESC)"
    )


def test_migrations_match_models(temp_db: str) -> None:
    """`alembic check` fails if the models changed without a new migration."""
    alembic(temp_db, "upgrade", "head")
    assert "No new upgrade operations detected" in alembic(temp_db, "check")
