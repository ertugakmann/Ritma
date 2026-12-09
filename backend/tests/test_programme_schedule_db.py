"""Weekly schedule (GET detail, PUT schedule) against real PostgreSQL: `pytest -m integration`.

Throwaway schema per test. Users and programmes go through the API; exercises, days and
workout history that the API cannot create are inserted directly.

Concurrency tests hold a real request's transaction open with a test-only "gated" session
(a second app whose commit() waits for the test), and detect other requests waiting on its
locks through pg_stat_activity. Nothing in the application is changed for this.
"""
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, func, select, text
from sqlalchemy.orm import Session

from app.core.sessions import SESSION_COOKIE_NAME
from app.db.session import get_db
from app.models import (
    Exercise, Programme, ProgrammeDay, ProgrammeExercise, User,
    WorkoutSession, WorkoutSessionExercise, WorkoutSet,
)
from tests.auth_helpers import ORIGIN, register, token_of

pytestmark = pytest.mark.integration

NOT_FOUND = {"detail": "Programme not found"}
TIMEOUT = 15  # seconds; every wait in this file is bounded


# --- helpers ----------------------------------------------------------------------------------------------

def call(client: TestClient, token: str, method: str, path: str, **kwargs):
    client.cookies.clear()
    return client.request(method, path, headers={**ORIGIN, "Cookie": f"{SESSION_COOKIE_NAME}={token}"}, **kwargs)


def create_programme(client: TestClient, token: str, name: str = "Plan") -> int:
    response = call(client, token, "POST", "/programmes", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def put_schedule(client: TestClient, token: str, programme_id: int, days: list[dict]):
    return call(client, token, "PUT", f"/programmes/{programme_id}/schedule", json={"days": days})


def planned(exercise_id: int, sets: int = 3, reps: int = 5, **extra) -> dict:
    return {"exercise_id": exercise_id, "target_sets": sets, "target_reps": reps, **extra}


def user_id(db: Session, email: str) -> int:
    return db.scalar(select(User.id).where(User.email == email))


def add_exercise(db: Session, name: str, owner: int | None = None) -> int:
    exercise = Exercise(name=name, user_id=owner)
    db.add(exercise)
    db.commit()
    return exercise.id


def stored_schedule(engine: Engine, programme_id: int) -> list[tuple]:
    """What the database holds, read with a fresh session:
    [(day_id, weekday, name, [(planned_id, position, exercise_id, sets, reps, weight, rest), ...]), ...]"""
    with Session(engine) as fresh:
        days = fresh.execute(
            select(ProgrammeDay.id, ProgrammeDay.day_of_week, ProgrammeDay.name)
            .where(ProgrammeDay.programme_id == programme_id).order_by(ProgrammeDay.day_of_week)
        ).all()
        result = []
        for day_id, weekday, name in days:
            rows = fresh.execute(
                select(ProgrammeExercise.id, ProgrammeExercise.position, ProgrammeExercise.exercise_id,
                       ProgrammeExercise.target_sets, ProgrammeExercise.target_reps,
                       ProgrammeExercise.target_weight, ProgrammeExercise.rest_seconds)
                .where(ProgrammeExercise.programme_day_id == day_id).order_by(ProgrammeExercise.position)
            ).all()
            result.append((day_id, weekday, name, [tuple(r) for r in rows]))
        return result


def stored_updated_at(engine: Engine, programme_id: int) -> datetime:
    with Session(engine) as fresh:
        return fresh.scalar(select(Programme.updated_at).where(Programme.id == programme_id))


def exercise_rows(engine: Engine) -> list[tuple]:
    with Session(engine) as fresh:
        return [tuple(r) for r in fresh.execute(
            select(Exercise.id, Exercise.user_id, Exercise.name, Exercise.muscle_group, Exercise.equipment)
            .order_by(Exercise.id)).all()]


@contextmanager
def recorded_statements(engine: Engine) -> Iterator[list[str]]:
    seen: list[str] = []

    def record(_conn, _cursor, statement, *_rest) -> None:
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", record)


def selects(statements: list[str]) -> int:
    return sum(s.lstrip().upper().startswith("SELECT") for s in statements)


def key_share_lookups(statements: list[str]) -> int:
    """The exercise check is the only statement that takes FOR KEY SHARE."""
    return sum("FOR KEY SHARE" in s.upper() for s in statements)


@pytest.fixture
def alice(client: TestClient) -> str:
    return token_of(register(client, "alice@example.com"))


@pytest.fixture
def bob(client: TestClient) -> str:
    return token_of(register(client, "bob@example.com"))


@pytest.fixture
def exercises(db: Session, alice: str, bob: str) -> dict[str, int]:
    return {
        "shared": add_exercise(db, "Back squat"),
        "shared2": add_exercise(db, "Bench press"),
        "alice": add_exercise(db, "Alice row", user_id(db, "alice@example.com")),
        "bob": add_exercise(db, "Bob curl", user_id(db, "bob@example.com")),
    }


# --- concurrency helpers ---------------------------------------------------------------------------------

class Gate:
    """Holds a request's transaction open at its first flush() or commit() until released.

    `statements` records every SQL statement the gated request's own connection executes;
    `before_gate` is the snapshot taken at the moment the gate was reached."""

    def __init__(self, at: str = "commit") -> None:
        assert at in ("flush", "commit")
        self.at = at
        self.reached = threading.Event()
        self.release = threading.Event()
        self.statements: list[str] = []
        self.before_gate: list[str] | None = None

    def pause(self) -> None:
        self.before_gate = list(self.statements)
        self.reached.set()
        if not self.release.wait(TIMEOUT):
            raise RuntimeError("test gate was never released")


def is_planned_exercise_insert(statement: str) -> bool:
    words = statement.split()
    return len(words) >= 3 and words[0].upper() == "INSERT" and words[2].split(".")[-1].strip('"') == "programme_exercises"


@pytest.fixture
def gated_app(build_app, scoped_engine: Engine):
    """A second app on the same throwaway schema whose sessions pause at the gate.

    Gate("flush") pauses before the session writes anything (after the endpoint's reads and
    locks); Gate("commit") pauses with every write done but uncommitted."""

    def make(gate: Gate):
        app = build_app()

        def gated_db() -> Iterator[Session]:
            session = Session(scoped_engine, autoflush=False, expire_on_commit=False)
            real = getattr(session, gate.at)
            watched: list = []

            def record(_conn, _cursor, statement, *_rest) -> None:
                gate.statements.append(statement)

            def watch(_session, _transaction, connection) -> None:
                # The connection this request's transaction really uses: record only its SQL.
                if not any(connection is seen for seen in watched):
                    event.listen(connection, "before_cursor_execute", record)
                    watched.append(connection)

            event.listen(session, "after_begin", watch)

            def paused(*args, **kwargs):
                if not gate.reached.is_set():
                    gate.pause()
                return real(*args, **kwargs)

            setattr(session, gate.at, paused)
            try:
                yield session
            finally:
                session.close()
                event.remove(session, "after_begin", watch)
                for connection in watched:
                    event.remove(connection, "before_cursor_execute", record)

        app.dependency_overrides[get_db] = gated_db
        return app

    return make


def wait_for_lock_wait(engine: Engine, like: str) -> int:
    """Bounded wait until PostgreSQL shows a statement matching `like` blocked on a lock."""
    with engine.connect() as observer:
        deadline = time.monotonic() + TIMEOUT
        while time.monotonic() < deadline:
            waiting = observer.execute(text(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                "AND wait_event_type = 'Lock' AND query LIKE :like"), {"like": like}).scalar()
            observer.rollback()
            if waiting:
                return waiting
            time.sleep(0.02)  # paces the polling only; results never depend on timing
    return 0


def in_thread(target) -> tuple[threading.Thread, dict]:
    result: dict = {}

    def run() -> None:
        try:
            result["value"] = target()
        except BaseException as error:  # surfaced by the test instead of vanishing with the thread
            result["error"] = error

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, result


# --- A. GET detail ---------------------------------------------------------------------------------------

def test_detail_orders_days_and_exercises_from_the_database(
    client: TestClient, db: Session, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    pid = create_programme(client, alice)
    # Inserted deliberately out of order: ids ascend while weekdays and positions do not.
    days = [ProgrammeDay(programme_id=pid, day_of_week=w, name=f"W{w}") for w in (5, 0, 3)]
    db.add_all(days)
    db.flush()
    friday, monday, _ = days
    db.add_all([
        ProgrammeExercise(programme_day_id=monday.id, exercise_id=exercises["alice"], target_sets=3, target_reps=8, position=2),
        ProgrammeExercise(programme_day_id=monday.id, exercise_id=exercises["shared"], target_sets=5, target_reps=5,
                          target_weight=Decimal("60.00"), position=0),
        ProgrammeExercise(programme_day_id=monday.id, exercise_id=exercises["shared"], target_sets=3, target_reps=10, position=1),
        ProgrammeExercise(programme_day_id=friday.id, exercise_id=exercises["alice"], target_sets=4, target_reps=6,
                          target_weight=Decimal("62.5"), position=0),
    ])
    db.commit()

    response = call(client, alice, "GET", f"/programmes/{pid}")
    assert response.status_code == 200
    body = response.json()
    assert [d["day_of_week"] for d in body["days"]] == [0, 3, 5]
    monday_out = body["days"][0]["exercises"]
    assert [e["position"] for e in monday_out] == [0, 1, 2]
    assert [e["exercise"]["id"] for e in monday_out] == [exercises["shared"], exercises["shared"], exercises["alice"]]
    assert monday_out[0]["target_weight"] == "60.00"  # real Numeric(7,2) value, two decimals
    assert body["days"][2]["exercises"][0]["target_weight"] == "62.50"
    assert body["days"][1]["exercises"] == []
    assert monday_out[0]["exercise"] == {"id": exercises["shared"], "name": "Back squat", "muscle_group": None,
                                         "equipment": None, "is_shared": True}
    assert monday_out[2]["exercise"]["is_shared"] is False
    for day in body["days"]:
        for item in day["exercises"]:
            assert set(item["exercise"]) == {"id", "name", "muscle_group", "equipment", "is_shared"}
    assert "user_id" not in response.text


def test_detail_of_an_empty_programme(client: TestClient, alice: str) -> None:
    pid = create_programme(client, alice)
    assert call(client, alice, "GET", f"/programmes/{pid}").json()["days"] == []


def test_another_users_scheduled_programme_is_the_same_404(client: TestClient, alice: str, bob: str, exercises: dict) -> None:
    pid = create_programme(client, alice)
    assert put_schedule(client, alice, pid, [{"day_of_week": 0, "name": "Mon", "exercises": [planned(exercises["shared"])]}]).status_code == 200
    foreign = call(client, bob, "GET", f"/programmes/{pid}")
    missing = call(client, bob, "GET", f"/programmes/{pid + 100000}")
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json() == NOT_FOUND


def test_detail_select_count_does_not_grow_with_the_schedule(
    client: TestClient, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    small = create_programme(client, alice, "Small")
    large = create_programme(client, alice, "Large")
    put_schedule(client, alice, small, [{"day_of_week": 0, "name": "D", "exercises": [planned(exercises["shared"])]}])
    big = [{"day_of_week": d, "name": f"D{d}", "exercises": [planned(exercises["shared" if i % 2 else "alice"]) for i in range(30)]}
           for d in range(7)]
    assert put_schedule(client, alice, large, big).status_code == 200

    counts = {}
    for name, pid in (("small", small), ("large", large)):
        with recorded_statements(scoped_engine) as seen:
            assert call(client, alice, "GET", f"/programmes/{pid}").status_code == 200
        counts[name] = selects(seen)
    # 1 planned exercise vs 210: the same, small number of SELECTs (auth + 3 for the detail).
    assert counts["small"] == counts["large"] <= 6, counts


# --- B. PUT persistence --------------------------------------------------------------------------------------

@pytest.mark.parametrize("status", ["draft", "active"])
def test_replacement_persists_for_draft_and_active(
    client: TestClient, alice: str, exercises: dict, scoped_engine: Engine, status: str
) -> None:
    pid = create_programme(client, alice)
    if status == "active":
        assert call(client, alice, "POST", f"/programmes/{pid}/activate").status_code == 200
    response = put_schedule(client, alice, pid, [
        {"day_of_week": 1, "name": "Tue", "exercises": [
            planned(exercises["shared"], 5, 5, target_weight="62.5", rest_seconds=180),
            planned(exercises["alice"], 3, 10),
            planned(exercises["shared"], 2, 12, target_weight=60),  # duplicate exercise: allowed
        ]},
        {"day_of_week": 4, "name": "Fri", "exercises": []},  # empty day: allowed
    ])
    assert response.status_code == 200 and response.json()["status"] == status
    tuesday, friday = stored_schedule(scoped_engine, pid)
    tue_id, tue_rows, fri_id = tuesday[0], tuesday[3], friday[0]
    assert tuesday[1:3] == (1, "Tue") and friday[1:] == (4, "Fri", [])
    assert [(pos, ex, sets, reps, weight, rest) for _, pos, ex, sets, reps, weight, rest in tue_rows] == [
        (0, exercises["shared"], 5, 5, Decimal("62.50"), 180),
        (1, exercises["alice"], 3, 10, None, None),
        (2, exercises["shared"], 2, 12, Decimal("60.00"), None),
    ]
    out = response.json()["days"]
    assert [d["id"] for d in out] == [tue_id, fri_id]
    assert [e["id"] for e in out[0]["exercises"]] == [row[0] for row in tue_rows]
    assert [e["target_weight"] for e in out[0]["exercises"]] == ["62.50", None, "60.00"]


def test_kept_weekdays_keep_their_ids_omitted_are_deleted_new_are_created(
    client: TestClient, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    pid = create_programme(client, alice)
    put_schedule(client, alice, pid, [
        {"day_of_week": 0, "name": "Mon", "exercises": [planned(exercises["shared"]), planned(exercises["alice"])]},
        {"day_of_week": 2, "name": "Wed", "exercises": [planned(exercises["shared"])]},
    ])
    [(mon_id, *_mon), (wed_id, *_wed)] = stored_schedule(scoped_engine, pid)
    old_planned = {row[0] for _, _, _, rows in stored_schedule(scoped_engine, pid) for row in rows}

    assert put_schedule(client, alice, pid, [
        {"day_of_week": 0, "name": "Lower A", "exercises": [planned(exercises["alice"], 4, 6)]},
        {"day_of_week": 5, "name": "Sat", "exercises": []},
    ]).status_code == 200

    after = stored_schedule(scoped_engine, pid)
    assert [(day_id == mon_id, weekday, name) for day_id, weekday, name, _ in after] == [(True, 0, "Lower A"), (False, 5, "Sat")]
    assert wed_id not in {day_id for day_id, *_ in after}
    new_planned = {row[0] for *_, rows in after for row in rows}
    assert new_planned.isdisjoint(old_planned)  # the planned exercises were replaced
    with Session(scoped_engine) as fresh:
        assert fresh.get(ProgrammeDay, wed_id) is None


def test_an_empty_schedule_removes_every_day(client: TestClient, alice: str, exercises: dict, scoped_engine: Engine) -> None:
    pid = create_programme(client, alice)
    put_schedule(client, alice, pid, [{"day_of_week": d, "name": f"D{d}", "exercises": [planned(exercises["shared"])]} for d in (0, 3)])
    response = put_schedule(client, alice, pid, [])
    assert response.status_code == 200 and response.json()["days"] == []
    assert stored_schedule(scoped_engine, pid) == []
    with Session(scoped_engine) as fresh:
        assert fresh.scalar(select(func.count()).select_from(ProgrammeExercise)) == 0


def test_archived_programme_is_refused_and_unchanged(client: TestClient, alice: str, exercises: dict, scoped_engine: Engine) -> None:
    pid = create_programme(client, alice)
    put_schedule(client, alice, pid, [{"day_of_week": 0, "name": "Mon", "exercises": [planned(exercises["shared"])]}])
    call(client, alice, "POST", f"/programmes/{pid}/activate")
    assert call(client, alice, "POST", f"/programmes/{pid}/archive").status_code == 200
    before, stamp = stored_schedule(scoped_engine, pid), stored_updated_at(scoped_engine, pid)
    response = put_schedule(client, alice, pid, [])
    assert response.status_code == 409 and response.json() == {"detail": "Archived programmes cannot be edited"}
    assert stored_schedule(scoped_engine, pid) == before and stored_updated_at(scoped_engine, pid) == stamp


def test_schedule_changes_never_touch_exercise_rows(client: TestClient, alice: str, exercises: dict, scoped_engine: Engine) -> None:
    before = exercise_rows(scoped_engine)
    pid = create_programme(client, alice)
    put_schedule(client, alice, pid, [{"day_of_week": 0, "name": "Mon", "exercises": [planned(exercises["shared"]), planned(exercises["alice"])]}])
    put_schedule(client, alice, pid, [])
    assert exercise_rows(scoped_engine) == before


def test_updated_at_moves_on_replacement(client: TestClient, alice: str, exercises: dict, scoped_engine: Engine) -> None:
    pid = create_programme(client, alice)
    before = stored_updated_at(scoped_engine, pid)
    response = put_schedule(client, alice, pid, [{"day_of_week": 0, "name": "Mon", "exercises": []}])
    after = stored_updated_at(scoped_engine, pid)
    assert after > before and datetime.fromisoformat(response.json()["updated_at"]) == after


# --- C. workout history ------------------------------------------------------------------------------------------

def test_workout_history_keeps_kept_days_and_loses_only_removed_ones(
    client: TestClient, db: Session, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    owner = user_id(db, "alice@example.com")
    pid = create_programme(client, alice)
    put_schedule(client, alice, pid, [
        {"day_of_week": 0, "name": "Mon", "exercises": [planned(exercises["shared"])]},
        {"day_of_week": 2, "name": "Wed", "exercises": [planned(exercises["alice"])]},
    ])
    [(mon_id, *_), (wed_id, *_)] = stored_schedule(scoped_engine, pid)

    started = datetime.now(UTC) - timedelta(days=3)
    history = {}
    for label, day_id, exercise_key, snapshot in (("mon", mon_id, "shared", "Back squat"), ("wed", wed_id, "alice", "Alice row")):
        session = WorkoutSession(user_id=owner, programme_id=pid, programme_day_id=day_id, status="completed",
                                 started_at=started, completed_at=started + timedelta(hours=1))
        db.add(session)
        db.flush()
        performed = WorkoutSessionExercise(workout_session_id=session.id, exercise_id=exercises[exercise_key],
                                           name_snapshot=snapshot, position=0)
        db.add(performed)
        db.flush()
        logged = WorkoutSet(workout_session_exercise_id=performed.id, set_number=1, reps=5, weight=Decimal("80.00"))
        db.add(logged)
        db.flush()
        history[label] = (session.id, performed.id, logged.id)
    db.commit()

    response = put_schedule(client, alice, pid, [
        {"day_of_week": 0, "name": "Mon renamed", "exercises": [planned(exercises["shared2"])]},  # kept
        {"day_of_week": 4, "name": "Fri", "exercises": []},  # new; Wednesday is left out
    ])
    assert response.status_code == 200

    after = stored_schedule(scoped_engine, pid)
    assert [(day_id, weekday) for day_id, weekday, *_ in after][0] == (mon_id, 0)
    assert {weekday for _, weekday, *_ in after} == {0, 4}
    with Session(scoped_engine) as fresh:
        assert fresh.get(ProgrammeDay, wed_id) is None
        for label, expected_day in (("mon", mon_id), ("wed", None)):
            session_id, performed_id, set_id = history[label]
            session = fresh.get(WorkoutSession, session_id)
            assert session is not None and session.status == "completed" and session.programme_id == pid
            assert session.programme_day_id == expected_day  # kept: same link; removed: SET NULL
            performed = fresh.get(WorkoutSessionExercise, performed_id)
            assert performed.name_snapshot == ("Back squat" if label == "mon" else "Alice row")
            assert fresh.get(WorkoutSet, set_id).weight == Decimal("80.00")
        assert fresh.scalar(select(func.count()).select_from(WorkoutSession)) == 2


# --- D. exercise ownership and atomicity ------------------------------------------------------------------------

def test_shared_and_own_exercises_are_accepted(client: TestClient, alice: str, exercises: dict) -> None:
    pid = create_programme(client, alice)
    response = put_schedule(client, alice, pid, [{"day_of_week": 0, "name": "Mon", "exercises": [
        planned(exercises["shared"]), planned(exercises["alice"])]}])
    assert response.status_code == 200
    assert [e["exercise"]["is_shared"] for e in response.json()["days"][0]["exercises"]] == [True, False]


def test_foreign_and_missing_exercises_get_the_same_422_and_change_nothing(
    client: TestClient, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    pid = create_programme(client, alice)
    put_schedule(client, alice, pid, [{"day_of_week": 0, "name": "Mon", "exercises": [planned(exercises["shared"])]}])
    before, stamp = stored_schedule(scoped_engine, pid), stored_updated_at(scoped_engine, pid)
    with Session(scoped_engine) as fresh:
        missing = fresh.scalar(select(func.max(Exercise.id))) + 1000

    responses = [
        put_schedule(client, alice, pid, [{"day_of_week": 3, "name": "Thu", "exercises": [planned(exercises["shared"]), planned(ref)]}])
        for ref in (exercises["bob"], missing)
    ]
    assert [r.status_code for r in responses] == [422, 422]
    assert responses[0].json() == responses[1].json() == {"detail": [
        {"loc": ["body", "days", 0, "exercises", 1, "exercise_id"], "msg": "Unknown exercise", "type": "value_error"}]}
    assert "Bob curl" not in responses[0].text
    assert stored_schedule(scoped_engine, pid) == before and stored_updated_at(scoped_engine, pid) == stamp


def test_every_invalid_position_is_reported_and_nothing_is_created_or_deleted(
    client: TestClient, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    pid = create_programme(client, alice)
    put_schedule(client, alice, pid, [{"day_of_week": 0, "name": "Mon", "exercises": [planned(exercises["shared"])]}])
    with Session(scoped_engine) as fresh:
        counts = (fresh.scalar(select(func.count()).select_from(ProgrammeDay)),
                  fresh.scalar(select(func.count()).select_from(ProgrammeExercise)))
    response = put_schedule(client, alice, pid, [
        {"day_of_week": 1, "name": "Tue", "exercises": [planned(exercises["bob"]), planned(exercises["shared"]), planned(exercises["bob"])]},
        {"day_of_week": 6, "name": "Sun", "exercises": [planned(987654)]},
    ])
    assert response.status_code == 422
    assert [tuple(e["loc"]) for e in response.json()["detail"]] == [
        ("body", "days", 0, "exercises", 0, "exercise_id"),
        ("body", "days", 0, "exercises", 2, "exercise_id"),
        ("body", "days", 1, "exercises", 0, "exercise_id"),
    ]
    with Session(scoped_engine) as fresh:
        assert (fresh.scalar(select(func.count()).select_from(ProgrammeDay)),
                fresh.scalar(select(func.count()).select_from(ProgrammeExercise))) == counts


# --- G. bulk lookup --------------------------------------------------------------------------------------------

def test_exercise_check_is_one_bulk_lookup_and_none_for_an_empty_schedule(
    client: TestClient, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    pid = create_programme(client, alice)
    one = [{"day_of_week": 0, "name": "Mon", "exercises": [planned(exercises["shared"])]}]
    many = [{"day_of_week": d, "name": f"D{d}", "exercises": [planned(exercises["shared" if i % 2 else "alice"]) for i in range(30)]}
            for d in range(7)]
    measured = {}
    for label, days in (("empty", []), ("one", one), ("many", many), ("one again", one)):
        with recorded_statements(scoped_engine) as seen:
            assert put_schedule(client, alice, pid, days).status_code == 200
        measured[label] = (key_share_lookups(seen), selects(seen))
    assert measured["empty"][0] == 0  # no exercise lookup at all
    assert measured["one"][0] == measured["many"][0] == 1  # 1 reference or 210: one lookup
    assert measured["one again"][1] == measured["many"][1]  # SELECT count does not grow with references


# --- E. real locking and concurrency ----------------------------------------------------------------------------

def test_exercise_delete_waits_for_a_schedule_save_then_is_refused(
    client: TestClient, alice: str, exercises: dict, gated_app, scoped_engine: Engine
) -> None:
    """FOR KEY SHARE: the save is paused after its exercise check but BEFORE it writes anything
    (checked by recording the save connection's own SQL), so no planned-exercise INSERT has run:
    an inserted row's own foreign-key check would also lock the exercise, and pausing earlier
    isolates the endpoint's explicit lock. A rename still goes through, the delete must wait,
    and once the save commits the delete hits the programme RESTRICT foreign key: the
    Exercise API answers 409, the save succeeded."""
    pid = create_programme(client, alice)
    target = exercises["alice"]
    gate = Gate(at="flush")
    save_app = gated_app(gate)
    save_thread = delete_thread = None
    try:
        def save():
            with TestClient(save_app, raise_server_exceptions=False) as c:
                return put_schedule(c, alice, pid, [{"day_of_week": 0, "name": "Mon", "exercises": [planned(target)]}])

        save_thread, saved = in_thread(save)
        assert gate.reached.wait(TIMEOUT), "the schedule save never reached its flush"
        # What the save's own connection executed before the gate (a separate session could
        # not see its uncommitted rows). The recorder demonstrably sees the endpoint's SQL:
        # its locked programme load and its key-share exercise check are there...
        before = gate.before_gate
        assert before is not None
        assert any("FOR UPDATE" in s.upper() and "programmes" in s for s in before)
        assert sum("FOR KEY SHARE" in s.upper() for s in before) == 1
        # ...but no planned-exercise INSERT yet, so the delete below can only wait on the
        # endpoint's explicit lock, not on an inserted row's own foreign-key lock.
        assert not any(is_planned_exercise_insert(s) for s in before), "a planned exercise was inserted before the gate"

        # A rename is not blocked by FOR KEY SHARE.
        with TestClient(client.app, raise_server_exceptions=False) as c:
            rename_thread, renamed = in_thread(lambda: call(c, alice, "PATCH", f"/exercises/{target}", json={"name": "Alice row v2"}))
            rename_thread.join(TIMEOUT)
            assert not rename_thread.is_alive(), "a rename was blocked by the schedule's key-share lock"
            assert renamed["value"].status_code == 200

        def delete():
            with TestClient(client.app, raise_server_exceptions=False) as c:
                return call(c, alice, "DELETE", f"/exercises/{target}")

        delete_thread, deleted = in_thread(delete)
        assert wait_for_lock_wait(scoped_engine, "DELETE FROM %exercises%") == 1, "the delete did not wait"
        assert delete_thread.is_alive()
    finally:
        gate.release.set()
        for thread in (save_thread, delete_thread):
            if thread is not None:
                thread.join(TIMEOUT)
    assert "error" not in saved and saved["value"].status_code == 200
    # The same recorder did see the save's planned-exercise INSERT, after the gate.
    assert any(is_planned_exercise_insert(s) for s in gate.statements[len(gate.before_gate):])
    assert "error" not in deleted
    assert deleted["value"].status_code == 409
    assert deleted["value"].json() == {"detail": "This exercise is used in a programme"}
    with Session(scoped_engine) as fresh:
        assert fresh.get(Exercise, target).name == "Alice row v2"
    [monday] = stored_schedule(scoped_engine, pid)
    assert monday[1:3] == (0, "Mon")
    assert [(position, exercise_id) for _, position, exercise_id, *_ in monday[3]] == [(0, target)]


def test_two_schedule_saves_on_one_programme_run_one_after_the_other(
    client: TestClient, alice: str, exercises: dict, gated_app, scoped_engine: Engine
) -> None:
    pid = create_programme(client, alice)
    put_schedule(client, alice, pid, [{"day_of_week": 0, "name": "Mon", "exercises": [planned(exercises["shared"])]},
                                      {"day_of_week": 2, "name": "Wed", "exercises": []}])
    [(mon_id, *_), _] = stored_schedule(scoped_engine, pid)
    schedule_a = [{"day_of_week": 0, "name": "A Mon", "exercises": [planned(exercises["alice"])]},
                  {"day_of_week": 1, "name": "A Tue", "exercises": [planned(exercises["shared"])]}]
    schedule_b = [{"day_of_week": 0, "name": "B Mon", "exercises": [planned(exercises["shared2"]), planned(exercises["shared2"])]},
                  {"day_of_week": 3, "name": "B Thu", "exercises": []}]
    gate = Gate(at="commit")
    first_app = gated_app(gate)
    first = second = None
    try:
        def save_a():
            with TestClient(first_app, raise_server_exceptions=False) as c:
                return put_schedule(c, alice, pid, schedule_a)

        first, result_a = in_thread(save_a)
        assert gate.reached.wait(TIMEOUT), "save A never reached its commit"

        def save_b():
            with TestClient(client.app, raise_server_exceptions=False) as c:
                return put_schedule(c, alice, pid, schedule_b)

        second, result_b = in_thread(save_b)
        # B cannot even load the programme while A holds its row lock.
        assert wait_for_lock_wait(scoped_engine, "SELECT %programmes%FOR UPDATE%") == 1, "save B did not wait"
        assert second.is_alive()
    finally:
        gate.release.set()
        for thread in (first, second):
            if thread is not None:
                thread.join(TIMEOUT)
    assert "error" not in result_a and "error" not in result_b
    assert result_a["value"].status_code == result_b["value"].status_code == 200
    assert [d["name"] for d in result_a["value"].json()["days"]] == ["A Mon", "A Tue"]
    # The stored schedule is exactly B's: no mixture with A.
    final = stored_schedule(scoped_engine, pid)
    assert [(weekday, name, [(pos, ex) for _, pos, ex, *_ in rows]) for _, weekday, name, rows in final] == [
        (0, "B Mon", [(0, exercises["shared2"]), (1, exercises["shared2"])]),
        (3, "B Thu", []),
    ]
    assert final[0][0] == mon_id  # Monday kept its row through both saves
    assert result_b["value"].json()["days"][0]["id"] == mon_id


# --- F. rollback on a failure in the middle of the flush ------------------------------------------------------------

def test_a_failure_mid_flush_leaves_no_partial_schedule(
    client: TestClient, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    pid = create_programme(client, alice)
    put_schedule(client, alice, pid, [
        {"day_of_week": 0, "name": "Mon", "exercises": [planned(exercises["shared"]), planned(exercises["alice"], 4, 6, target_weight=50)]},
        {"day_of_week": 2, "name": "Wed", "exercises": [planned(exercises["shared"])]},
    ])
    before, stamp = stored_schedule(scoped_engine, pid), stored_updated_at(scoped_engine, pid)
    writes: list[str] = []

    def fail_on_third_write(_conn, _cursor, statement, *_rest) -> None:
        if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
            writes.append(statement.split()[0])
            if len(writes) == 3:
                raise RuntimeError("simulated failure in the middle of the flush")

    event.listen(scoped_engine, "before_cursor_execute", fail_on_third_write)
    try:
        response = put_schedule(client, alice, pid, [
            {"day_of_week": 0, "name": "Mon renamed", "exercises": [planned(exercises["shared2"])]},
            {"day_of_week": 5, "name": "Sat", "exercises": [planned(exercises["alice"])]},
        ])
    finally:
        event.remove(scoped_engine, "before_cursor_execute", fail_on_third_write)

    assert response.status_code == 500 and response.json() == {"detail": "Internal server error"}
    assert len(writes) == 3  # two writes really ran before the failure
    # A fresh session sees exactly the old schedule: nothing partial, no new updated_at.
    assert stored_schedule(scoped_engine, pid) == before
    assert stored_updated_at(scoped_engine, pid) == stamp
    with Session(scoped_engine) as fresh:
        assert fresh.scalar(select(func.count()).select_from(ProgrammeDay)) == 2
    # And the programme works normally afterwards.
    assert put_schedule(client, alice, pid, []).status_code == 200
