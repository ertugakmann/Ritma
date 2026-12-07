"""Constraint tests against real PostgreSQL (`pytest -m integration`).

Tables are created in a throwaway schema, so the dev database and future Alembic
migrations are never touched. The schema is applied with schema_translate_map,
which only translates ORM/Core constructs: never use raw text() SQL on the
model tables here, it would hit the default (public) schema.
"""
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.models  # noqa: F401
from app.db.base import Base
from app.db.session import get_engine
from app.models import (
    Exercise, Programme, ProgrammeDay, ProgrammeExercise, User,
    WorkoutSession, WorkoutSessionExercise, WorkoutSet,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def db() -> Iterator[Session]:
    schema = f"test_{uuid.uuid4().hex[:8]}"
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped = engine.execution_options(schema_translate_map={None: schema})
    Base.metadata.create_all(scoped)
    with Session(scoped) as session:
        yield session
        session.rollback()
    with engine.begin() as conn:
        conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


def make_user(db: Session, email: str = "a@example.com") -> User:
    user = User(email=email, password_hash="hash", timezone="Europe/London")
    db.add(user)
    db.flush()
    return user


def test_email_unique_case_insensitive(db: Session) -> None:
    make_user(db, "a@example.com")
    with pytest.raises(IntegrityError):
        make_user(db, "A@Example.com")


def test_only_one_active_programme_per_user(db: Session) -> None:
    user = make_user(db)
    db.add_all([Programme(user_id=user.id, name="old", status="archived"),
                Programme(user_id=user.id, name="draft"),
                Programme(user_id=user.id, name="a1", status="active")])
    db.flush()
    db.add(Programme(user_id=user.id, name="a2", status="active"))
    with pytest.raises(IntegrityError):
        db.flush()


def test_other_user_can_have_active_programme(db: Session) -> None:
    u1, u2 = make_user(db, "a@example.com"), make_user(db, "b@example.com")
    db.add_all([Programme(user_id=u1.id, name="p", status="active"),
                Programme(user_id=u2.id, name="p", status="active")])
    db.flush()


def test_invalid_programme_status_rejected(db: Session) -> None:
    user = make_user(db)
    db.add(Programme(user_id=user.id, name="p", status="bogus"))
    with pytest.raises(IntegrityError):
        db.flush()


def test_duplicate_weekday_and_invalid_weekday_rejected(db: Session) -> None:
    user = make_user(db)
    prog = Programme(user_id=user.id, name="p")
    db.add(prog)
    db.flush()
    db.add(ProgrammeDay(programme_id=prog.id, day_of_week=0, name="Push"))
    db.flush()
    db.add(ProgrammeDay(programme_id=prog.id, day_of_week=0, name="Pull"))
    with pytest.raises(IntegrityError):
        db.flush()


def test_weekday_out_of_range_rejected(db: Session) -> None:
    user = make_user(db)
    prog = Programme(user_id=user.id, name="p")
    db.add(prog)
    db.flush()
    db.add(ProgrammeDay(programme_id=prog.id, day_of_week=7, name="x"))
    with pytest.raises(IntegrityError):
        db.flush()


def test_exercise_name_unique_per_scope(db: Session) -> None:
    u1, u2 = make_user(db, "a@example.com"), make_user(db, "b@example.com")
    db.add_all([Exercise(name="Squat"), Exercise(user_id=u1.id, name="Squat"),
                Exercise(user_id=u2.id, name="Squat")])  # allowed: different scopes
    db.flush()
    db.add(Exercise(name="squat"))  # duplicate shared
    with pytest.raises(IntegrityError):
        db.flush()


def test_duplicate_personal_exercise_rejected(db: Session) -> None:
    u1 = make_user(db)
    db.add(Exercise(user_id=u1.id, name="Row"))
    db.flush()
    db.add(Exercise(user_id=u1.id, name="ROW"))
    with pytest.raises(IntegrityError):
        db.flush()


@pytest.mark.parametrize(
    "values",
    [{"target_sets": 0}, {"target_reps": 0}, {"target_weight": -1}, {"rest_seconds": -1}],
)
def test_invalid_programme_exercise_values_rejected(db: Session, values: dict) -> None:
    user = make_user(db)
    prog = Programme(user_id=user.id, name="p")
    ex = Exercise(name="Bench")
    db.add_all([prog, ex])
    db.flush()
    day = ProgrammeDay(programme_id=prog.id, day_of_week=0, name="Push")
    db.add(day)
    db.flush()
    row = {"programme_day_id": day.id, "exercise_id": ex.id, "target_sets": 3,
           "target_reps": 8, "position": 0} | values
    db.add(ProgrammeExercise(**row))
    with pytest.raises(IntegrityError):
        db.flush()


def test_workout_history_survives_programme_and_exercise_deletion(db: Session) -> None:
    user = make_user(db)
    prog = Programme(user_id=user.id, name="p")
    ex = Exercise(name="Bench")
    db.add_all([prog, ex])
    db.flush()
    day = ProgrammeDay(programme_id=prog.id, day_of_week=0, name="Push")
    db.add(day)
    db.flush()
    now = datetime.now(UTC)
    ws = WorkoutSession(user_id=user.id, programme_id=prog.id, programme_day_id=day.id,
                        status="completed", started_at=now, completed_at=now + timedelta(hours=1))
    db.add(ws)
    db.flush()
    wse = WorkoutSessionExercise(workout_session_id=ws.id, exercise_id=ex.id,
                                 name_snapshot="Bench", position=0)
    db.add(wse)
    db.flush()
    db.add(WorkoutSet(workout_session_exercise_id=wse.id, set_number=1, reps=5, weight=60))
    db.flush()

    db.execute(delete(Exercise).where(Exercise.id == ex.id))
    db.execute(delete(Programme).where(Programme.id == prog.id))
    db.expire_all()

    assert ws.programme_id is None and ws.programme_day_id is None
    assert wse.exercise_id is None and wse.name_snapshot == "Bench"
    assert len(wse.sets) == 1


def test_deleting_user_deletes_sessions_and_data(db: Session) -> None:
    user = make_user(db)
    db.add(WorkoutSession(user_id=user.id))
    db.flush()
    db.execute(delete(User).where(User.id == user.id))
    assert db.scalar(select(func.count()).select_from(WorkoutSession)) == 0


def test_duplicate_set_number_rejected_but_unfinished_set_allowed(db: Session) -> None:
    user = make_user(db)
    ws = WorkoutSession(user_id=user.id)
    db.add(ws)
    db.flush()
    wse = WorkoutSessionExercise(workout_session_id=ws.id, name_snapshot="Squat", position=0)
    db.add(wse)
    db.flush()
    db.add(WorkoutSet(workout_session_exercise_id=wse.id, set_number=1))  # nothing logged yet
    db.flush()
    db.add(WorkoutSet(workout_session_exercise_id=wse.id, set_number=1, reps=5))
    with pytest.raises(IntegrityError):
        db.flush()


def test_completed_session_requires_completed_at(db: Session) -> None:
    user = make_user(db)
    db.add(WorkoutSession(user_id=user.id, status="completed"))
    with pytest.raises(IntegrityError):
        db.flush()
