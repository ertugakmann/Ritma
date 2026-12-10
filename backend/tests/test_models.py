"""Model tests that need no database: metadata, foreign keys, constraints, DDL."""
import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

import app.models  # noqa: F401
from app.db.base import Base
from app.models import Programme, User

TABLES = Base.metadata.tables


def test_all_tables_registered() -> None:
    assert set(TABLES) == {
        "users", "auth_sessions", "programmes", "programme_days", "exercises",
        "programme_exercises", "workout_sessions", "workout_session_exercises", "workout_sets",
        "schedule_history",
    }


def fk_actions(table: str) -> dict[str, tuple[str, str | None]]:
    return {
        fk.parent.name: (fk.column.table.name, fk.ondelete)
        for fk in TABLES[table].foreign_keys
    }


def test_foreign_key_delete_behaviour() -> None:
    assert fk_actions("auth_sessions") == {"user_id": ("users", "CASCADE")}
    assert fk_actions("programmes") == {"user_id": ("users", "CASCADE")}
    assert fk_actions("programme_days") == {"programme_id": ("programmes", "CASCADE")}
    assert fk_actions("programme_exercises") == {
        "programme_day_id": ("programme_days", "CASCADE"),
        "exercise_id": ("exercises", "RESTRICT"),
    }
    # History must survive plan and exercise changes.
    assert fk_actions("workout_sessions") == {
        "user_id": ("users", "CASCADE"),
        "programme_id": ("programmes", "SET NULL"),
        "programme_day_id": ("programme_days", "SET NULL"),
    }
    assert fk_actions("workout_session_exercises") == {
        "workout_session_id": ("workout_sessions", "CASCADE"),
        "exercise_id": ("exercises", "SET NULL"),
    }
    assert fk_actions("workout_sets") == {
        "workout_session_exercise_id": ("workout_session_exercises", "CASCADE")
    }


def test_history_columns_are_nullable_where_needed() -> None:
    ws = TABLES["workout_sessions"].c
    assert ws.programme_id.nullable and ws.programme_day_id.nullable and ws.scheduled_date.nullable
    assert TABLES["workout_session_exercises"].c.exercise_id.nullable
    assert not TABLES["workout_session_exercises"].c.name_snapshot.nullable
    assert TABLES["exercises"].c.user_id.nullable


def test_token_hash_unique() -> None:
    assert TABLES["auth_sessions"].c.token_hash.unique


def index_ddl(table: str, name: str) -> str:
    index = next(i for i in TABLES[table].indexes if i.name == name)
    return str(CreateIndex(index).compile(dialect=postgresql.dialect()))


def test_one_active_programme_partial_unique_index() -> None:
    ddl = index_ddl("programmes", "uq_programmes_one_active_per_user")
    assert "UNIQUE INDEX" in ddl and "(user_id)" in ddl and "WHERE status = 'active'" in ddl


def test_exercise_name_indexes_cover_shared_and_personal() -> None:
    shared = index_ddl("exercises", "uq_exercises_shared_name")
    personal = index_ddl("exercises", "uq_exercises_user_name")
    assert "WHERE user_id IS NULL" in shared and "lower(name)" in shared
    assert "WHERE user_id IS NOT NULL" in personal and "user_id, lower(name)" in personal


def test_email_unique_index_is_case_insensitive() -> None:
    assert "lower(email)" in index_ddl("users", "uq_users_email_lower")


# --- Phase 4.4: workout session tracking (migration 0002) --------------------------------------------

def test_one_active_workout_session_partial_unique_index() -> None:
    ddl = index_ddl("workout_sessions", "uq_workout_sessions_one_active_per_user")
    assert ddl.strip() == (
        "CREATE UNIQUE INDEX uq_workout_sessions_one_active_per_user ON workout_sessions (user_id) "
        "WHERE status = 'in_progress'"
    )


def test_session_history_index_orders_newest_first() -> None:
    ddl = index_ddl("workout_sessions", "ix_workout_sessions_user_started_id")
    assert ddl.strip() == (
        "CREATE INDEX ix_workout_sessions_user_started_id ON workout_sessions (user_id, started_at DESC, id DESC)"
    )


def test_session_title_is_an_optional_snapshot() -> None:
    title = TABLES["workout_sessions"].c.title
    assert title.nullable and title.type.length == 100 and title.server_default is None and title.default is None


def test_session_exercise_completed_flag() -> None:
    completed = TABLES["workout_session_exercises"].c.completed
    assert type(completed.type).__name__ == "Boolean" and not completed.nullable
    assert str(completed.server_default.arg) == "false"  # existing rows and raw inserts get false
    assert completed.default.arg is False


def test_session_exercise_target_snapshots_are_optional() -> None:
    columns = TABLES["workout_session_exercises"].c
    assert all(columns[name].nullable for name in ("target_sets", "target_reps", "target_weight"))
    assert type(columns.target_sets.type).__name__ == type(columns.target_reps.type).__name__ == "SmallInteger"
    assert (columns.target_weight.type.precision, columns.target_weight.type.scale) == (7, 2)


def test_session_exercise_target_checks_allow_null() -> None:
    checks = {c.name: str(c.sqltext) for c in TABLES["workout_session_exercises"].constraints
              if c.name and c.name.startswith("ck_workout_session_exercises_target")}
    assert checks == {
        "ck_workout_session_exercises_target_sets": "target_sets IS NULL OR target_sets > 0",
        "ck_workout_session_exercises_target_reps": "target_reps IS NULL OR target_reps > 0",
        "ck_workout_session_exercises_target_weight": "target_weight IS NULL OR target_weight >= 0",
    }


def test_ddl_compiles_for_postgresql() -> None:
    for table in TABLES.values():
        CreateTable(table).compile(dialect=postgresql.dialect())


def test_user_has_no_plaintext_password_column() -> None:
    assert "password" not in TABLES["users"].c
    assert "password_hash" in TABLES["users"].c


def test_timezone_must_be_valid_iana_name() -> None:
    user = User(email="a@example.com", password_hash="x", timezone="Europe/London")
    assert user.timezone == "Europe/London"
    with pytest.raises(ValueError):
        User(email="a@example.com", password_hash="x", timezone="Mars/Olympus")


def test_relationships_configure() -> None:
    from sqlalchemy.orm import configure_mappers

    configure_mappers()
    assert Programme.days.property.mapper.class_.__name__ == "ProgrammeDay"
