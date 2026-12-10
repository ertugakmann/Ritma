"""Constraint tests against real PostgreSQL (`pytest -m integration`).

Tables are created in a throwaway schema, so the dev database and future Alembic
migrations are never touched. The schema is applied with schema_translate_map,
which only translates ORM/Core constructs: never use raw text() SQL on the
model tables here, it would hit the default (public) schema.
"""
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.models  # noqa: F401
from app.models import (
    Exercise, Programme, ProgrammeDay, ProgrammeExercise, User,
    WorkoutSession, WorkoutSessionExercise, WorkoutSet,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def db(scoped_engine: Engine) -> Iterator[Session]:
    with Session(scoped_engine) as session:
        yield session
        session.rollback()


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


# --- Phase 4.4: one active workout session per user (uq_workout_sessions_one_active_per_user) ----------

def finished(user_id: int) -> WorkoutSession:
    started = datetime.now(UTC) - timedelta(hours=2)
    return WorkoutSession(user_id=user_id, status="completed", started_at=started, completed_at=started + timedelta(hours=1))


def test_second_in_progress_session_for_a_user_is_rejected(db: Session) -> None:
    user = make_user(db)
    db.add(WorkoutSession(user_id=user.id))
    db.flush()
    db.add(WorkoutSession(user_id=user.id))  # status defaults to in_progress
    with pytest.raises(IntegrityError) as exc:
        db.flush()
    assert exc.value.orig.sqlstate == "23505"
    assert exc.value.orig.diag.constraint_name == "uq_workout_sessions_one_active_per_user"


def test_completed_and_in_progress_sessions_coexist(db: Session) -> None:
    user = make_user(db)
    db.add_all([finished(user.id), WorkoutSession(user_id=user.id)])
    db.flush()
    assert db.scalar(select(func.count()).where(WorkoutSession.user_id == user.id)) == 2


def test_many_completed_and_abandoned_sessions_coexist(db: Session) -> None:
    user = make_user(db)
    db.add_all([finished(user.id), finished(user.id), finished(user.id),
                WorkoutSession(user_id=user.id, status="abandoned")])
    db.flush()
    assert db.scalar(select(func.count()).where(WorkoutSession.user_id == user.id)) == 4


def test_different_users_may_each_have_an_active_session(db: Session) -> None:
    u1, u2 = make_user(db, "a@example.com"), make_user(db, "b@example.com")
    db.add_all([WorkoutSession(user_id=u1.id), WorkoutSession(user_id=u2.id)])
    db.flush()
    assert db.scalar(select(func.count()).where(WorkoutSession.status == "in_progress")) == 2


def test_ending_the_active_session_frees_the_slot(db: Session) -> None:
    user = make_user(db)
    active = WorkoutSession(user_id=user.id)
    db.add(active)
    db.flush()
    active.status, active.completed_at = "completed", datetime.now(UTC) + timedelta(minutes=1)
    db.flush()
    db.add(WorkoutSession(user_id=user.id))  # a new active session is allowed again
    db.flush()


# --- Phase 4.4: title, completed and target snapshots ------------------------------------------------

def session_exercise(db: Session, **values) -> WorkoutSessionExercise:
    session = WorkoutSession(user_id=make_user(db).id)
    db.add(session)
    db.flush()
    row = WorkoutSessionExercise(workout_session_id=session.id, name_snapshot="Squat", position=0, **values)
    db.add(row)
    return row


def test_completed_defaults_to_false_in_the_database(db: Session) -> None:
    from sqlalchemy import insert

    session = WorkoutSession(user_id=make_user(db).id)
    db.add(session)
    db.flush()
    table = WorkoutSessionExercise.__table__
    completed = db.execute(  # a raw insert without the column: the server default applies
        insert(table).values(workout_session_id=session.id, name_snapshot="Squat", position=0).returning(table.c.completed)
    ).scalar_one()
    assert completed is False


def test_title_and_targets_may_be_null_and_store_values(db: Session) -> None:
    row = session_exercise(db, target_sets=None, target_reps=None, target_weight=None)
    db.flush()
    row.workout_session.title = "Push day"
    row.target_sets, row.target_reps, row.target_weight, row.completed = 5, 5, 62.5, True
    db.flush()
    db.expire_all()
    stored = db.get(WorkoutSessionExercise, row.id)
    assert (stored.target_sets, stored.target_reps, str(stored.target_weight), stored.completed) == (5, 5, "62.50", True)
    assert stored.workout_session.title == "Push day"


def test_untitled_session_is_stored_as_null(db: Session) -> None:
    session = WorkoutSession(user_id=make_user(db).id)
    db.add(session)
    db.flush()
    db.expire_all()
    assert db.get(WorkoutSession, session.id).title is None


@pytest.mark.parametrize(("values", "constraint"), [
    ({"target_sets": 0}, "ck_workout_session_exercises_target_sets"),
    ({"target_sets": -1}, "ck_workout_session_exercises_target_sets"),
    ({"target_reps": 0}, "ck_workout_session_exercises_target_reps"),
    ({"target_weight": -0.01}, "ck_workout_session_exercises_target_weight"),
])
def test_invalid_target_snapshots_are_rejected(db: Session, values: dict, constraint: str) -> None:
    session_exercise(db, **values)
    with pytest.raises(IntegrityError) as exc:
        db.flush()
    assert exc.value.orig.diag.constraint_name == constraint


def test_boundary_target_snapshots_are_accepted(db: Session) -> None:
    session_exercise(db, target_sets=1, target_reps=1, target_weight=0)
    db.flush()
