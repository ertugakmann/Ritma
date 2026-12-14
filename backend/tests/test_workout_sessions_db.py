"""Workout session lifecycle and read endpoints against real PostgreSQL: `pytest -m integration`.

Throwaway schema per test. Concurrency tests hold a real request's transaction open with the
gated session from test_programme_schedule_db and observe the other request waiting in
pg_stat_activity (bounded; gates are always released in `finally`).
"""
import threading
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.orm import Session

from app.models import Programme, WorkoutSession, WorkoutSessionExercise, WorkoutSet
from tests.auth_helpers import register, token_of
from tests.test_programme_schedule_db import (  # noqa: F401  (fixtures used by name)
    TIMEOUT,
    Gate,
    add_exercise,
    alice,
    bob,
    call,
    create_programme,
    exercises,
    gated_app,
    in_thread,
    planned,
    put_schedule,
    recorded_statements,
    selects,
    user_id,
    wait_for_lock_wait,
)

pytestmark = pytest.mark.integration

NOT_FOUND = {"detail": "Workout session not found"}
UNKNOWN_DAY = {"detail": [{"loc": ["body", "programme_day_id"], "msg": "Unknown programme day", "type": "value_error"}]}
ALREADY_ACTIVE = {"detail": "A workout session is already active."}


def start(client: TestClient, token: str, day_id: int | None = None):
    return call(client, token, "POST", "/workout-sessions", json={} if day_id is None else {"programme_day_id": day_id})


def end(client: TestClient, token: str, session_id: int):
    return call(client, token, "POST", f"/workout-sessions/{session_id}/end")


def abandon(client: TestClient, token: str, session_id: int):
    return call(client, token, "POST", f"/workout-sessions/{session_id}/abandon")


def active_programme(client: TestClient, token: str, exercises: dict, *, activate: bool = True) -> tuple[int, int]:
    """A programme whose Monday ("Push day") has two planned exercises; returns (programme, day)."""
    pid = create_programme(client, token, "PPL")
    response = put_schedule(client, token, pid, [
        {"day_of_week": 0, "name": "Push day", "exercises": [
            planned(exercises["shared"], 4, 6, target_weight="80"),
            planned(exercises["alice"], 3, 12),
        ]},
        {"day_of_week": 3, "name": "Pull day", "exercises": [planned(exercises["shared2"], 5, 5)]},
    ])
    assert response.status_code == 200, response.text
    if activate:
        assert call(client, token, "POST", f"/programmes/{pid}/activate").status_code == 200
    monday = next(d for d in response.json()["days"] if d["day_of_week"] == 0)
    return pid, monday["id"]


def stored(engine: Engine, session_id: int) -> dict:
    """The session as the database holds it, read with a fresh session."""
    with Session(engine) as fresh:
        row = fresh.get(WorkoutSession, session_id)
        if row is None:
            return {}
        entries = fresh.execute(
            select(WorkoutSessionExercise.id, WorkoutSessionExercise.position, WorkoutSessionExercise.exercise_id,
                   WorkoutSessionExercise.name_snapshot, WorkoutSessionExercise.completed,
                   WorkoutSessionExercise.target_sets, WorkoutSessionExercise.target_reps,
                   WorkoutSessionExercise.target_weight)
            .where(WorkoutSessionExercise.workout_session_id == session_id).order_by(WorkoutSessionExercise.position)
        ).all()
        return {"status": row.status, "title": row.title, "programme_id": row.programme_id,
                "programme_day_id": row.programme_day_id, "started_at": row.started_at,
                "completed_at": row.completed_at, "scheduled_date": row.scheduled_date,
                "entries": [tuple(e) for e in entries]}


def count(engine: Engine, model, *where) -> int:
    with Session(engine) as fresh:
        return fresh.scalar(select(func.count()).select_from(model).where(*where))


def db_clock(engine: Engine) -> datetime:
    with engine.connect() as conn:
        return conn.execute(text("SELECT clock_timestamp()")).scalar()


# --- 1-2. creation -----------------------------------------------------------------------------------------

def test_manual_session(client: TestClient, alice: str, scoped_engine: Engine) -> None:
    response = start(client, alice)
    assert response.status_code == 201
    body = response.json()
    assert (body["status"], body["title"], body["programme_id"], body["programme_day_id"], body["exercises"]) == (
        "in_progress", None, None, None, [])
    row = stored(scoped_engine, body["id"])
    assert (row["status"], row["title"], row["programme_id"], row["entries"]) == ("in_progress", None, None, [])
    assert row["scheduled_date"] == row["started_at"].astimezone(ZoneInfo("Europe/London")).date()
    assert body["local_date"] == row["scheduled_date"].isoformat()
    assert datetime.fromisoformat(body["started_at"]) == row["started_at"]
    assert 0 <= body["duration_seconds"] <= 5


def test_programme_session_snapshots_the_day(
    client: TestClient, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    pid, day_id = active_programme(client, alice, exercises)
    response = start(client, alice, day_id)
    assert response.status_code == 201
    body = response.json()
    assert (body["title"], body["programme_id"], body["programme_day_id"]) == ("Push day", pid, day_id)
    assert [(e["position"], e["exercise_id"], e["name"], e["completed"], e["target_sets"], e["target_reps"],
             e["target_weight"], e["sets"]) for e in body["exercises"]] == [
        (0, exercises["shared"], "Back squat", False, 4, 6, "80.00", []),
        (1, exercises["alice"], "Alice row", False, 3, 12, None, []),
    ]
    row = stored(scoped_engine, body["id"])
    assert [(pos, ex, name, done, sets, reps, weight) for _, pos, ex, name, done, sets, reps, weight in row["entries"]] == [
        (0, exercises["shared"], "Back squat", False, 4, 6, Decimal("80.00")),
        (1, exercises["alice"], "Alice row", False, 3, 12, None),
    ]
    assert count(scoped_engine, WorkoutSet) == 0  # no sets are created at the start


@pytest.mark.parametrize("programme_status", ["draft", "archived"])
def test_only_an_active_programme_can_start_a_session(
    client: TestClient, alice: str, exercises: dict, scoped_engine: Engine, programme_status: str
) -> None:
    pid, day_id = active_programme(client, alice, exercises, activate=(programme_status == "archived"))
    if programme_status == "archived":
        assert call(client, alice, "POST", f"/programmes/{pid}/archive").status_code == 200
    response = start(client, alice, day_id)
    assert response.status_code == 409
    assert response.json() == {"detail": "Only an active programme can be used to start a session."}
    assert count(scoped_engine, WorkoutSession) == 0
    assert start(client, alice).status_code == 201  # the failed request left nothing behind


# --- 3. snapshots stay independent -----------------------------------------------------------------------------

def test_snapshots_survive_renames_schedule_changes_and_deletion(
    client: TestClient, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    pid, day_id = active_programme(client, alice, exercises)
    session_id = start(client, alice, day_id).json()["id"]
    before = stored(scoped_engine, session_id)["entries"]

    # Rename the user's exercise: the session keeps the name it had.
    assert call(client, alice, "PATCH", f"/exercises/{exercises['alice']}", json={"name": "Renamed row"}).status_code == 200
    # Replace the schedule (Monday kept, different exercises): the session keeps its snapshot.
    assert put_schedule(client, alice, pid, [{"day_of_week": 0, "name": "New push", "exercises": [
        planned(exercises["shared2"], 1, 1)]}]).status_code == 200
    assert stored(scoped_engine, session_id)["entries"] == before

    # Archive and delete the programme: the session stays, its links become NULL.
    assert call(client, alice, "POST", f"/programmes/{pid}/archive").status_code == 200
    assert call(client, alice, "DELETE", f"/programmes/{pid}").status_code == 204
    after = stored(scoped_engine, session_id)
    assert (after["programme_id"], after["programme_day_id"], after["title"]) == (None, None, "Push day")
    assert after["entries"] == before
    detail = call(client, alice, "GET", f"/workout-sessions/{session_id}").json()
    assert [e["name"] for e in detail["exercises"]] == ["Back squat", "Alice row"]


# --- 4. ownership -------------------------------------------------------------------------------------------------

def test_another_users_day_is_the_same_422_as_a_missing_one(
    client: TestClient, alice: str, bob: str, exercises: dict, scoped_engine: Engine
) -> None:
    _, day_id = active_programme(client, alice, exercises)
    foreign, missing = start(client, bob, day_id), start(client, bob, day_id + 100000)
    assert foreign.status_code == missing.status_code == 422
    assert foreign.json() == missing.json() == UNKNOWN_DAY
    assert count(scoped_engine, WorkoutSession) == 0


def test_another_users_session_is_the_same_404_as_a_missing_one(
    client: TestClient, alice: str, bob: str, scoped_engine: Engine
) -> None:
    session_id = start(client, alice).json()["id"]
    for method, suffix in (("GET", ""), ("POST", "/end")):
        foreign = call(client, bob, method, f"/workout-sessions/{session_id}{suffix}")
        missing = call(client, bob, method, f"/workout-sessions/{session_id + 100000}{suffix}")
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json() == NOT_FOUND
    assert stored(scoped_engine, session_id)["status"] == "in_progress"
    assert call(client, bob, "GET", "/workout-sessions/current").text == "null"
    assert call(client, bob, "GET", "/workout-sessions").json()["items"] == []


# --- 5. programme lock: schedule saves and session starts take turns -----------------------------------------------

def test_a_start_waits_for_a_schedule_save_and_sees_the_new_schedule(
    client: TestClient, alice: str, exercises: dict, gated_app, scoped_engine: Engine
) -> None:
    pid, day_id = active_programme(client, alice, exercises)
    gate = Gate(at="commit")
    save_app = gated_app(gate)
    save = begin = None
    try:
        def save_schedule():
            with TestClient(save_app, raise_server_exceptions=False) as c:
                return put_schedule(c, alice, pid, [{"day_of_week": 0, "name": "Push v2", "exercises": [
                    planned(exercises["shared2"], 2, 9)]}])

        save, saved = in_thread(save_schedule)
        assert gate.reached.wait(TIMEOUT), "the schedule save never reached its commit"

        def begin_session():
            with TestClient(client.app, raise_server_exceptions=False) as c:
                return start(c, alice, day_id)

        begin, started = in_thread(begin_session)
        assert wait_for_lock_wait(scoped_engine, "SELECT %programmes%FOR SHARE OF%") == 1, "the start did not wait"
        released_at = db_clock(scoped_engine)
    finally:
        gate.release.set()
        for thread in (save, begin):
            if thread is not None:
                thread.join(TIMEOUT)
    assert "error" not in saved and saved["value"].status_code == 200
    assert "error" not in started and started["value"].status_code == 201
    body = started["value"].json()
    # A consistent snapshot of the schedule as committed by the save, not a mixture.
    assert body["title"] == "Push v2"
    assert [(e["exercise_id"], e["target_sets"], e["target_reps"]) for e in body["exercises"]] == [(exercises["shared2"], 2, 9)]
    # started_at (and so the local date) was taken after the lock wait, not before it.
    started_at = datetime.fromisoformat(body["started_at"])
    assert started_at >= released_at
    assert body["local_date"] == started_at.astimezone(ZoneInfo("Europe/London")).date().isoformat()


def test_a_schedule_save_waits_for_a_start_which_keeps_the_old_schedule(
    client: TestClient, alice: str, exercises: dict, gated_app, scoped_engine: Engine
) -> None:
    pid, day_id = active_programme(client, alice, exercises)
    gate = Gate(at="commit")
    start_app = gated_app(gate)
    begin = save = None
    try:
        def begin_session():
            with TestClient(start_app, raise_server_exceptions=False) as c:
                return start(c, alice, day_id)

        begin, started = in_thread(begin_session)
        assert gate.reached.wait(TIMEOUT), "the start never reached its commit"

        def save_schedule():
            with TestClient(client.app, raise_server_exceptions=False) as c:
                return put_schedule(c, alice, pid, [{"day_of_week": 0, "name": "Push v2", "exercises": []}])

        save, saved = in_thread(save_schedule)
        assert wait_for_lock_wait(scoped_engine, "SELECT %programmes%FOR UPDATE%") == 1, "the schedule save did not wait"
    finally:
        gate.release.set()
        for thread in (begin, save):
            if thread is not None:
                thread.join(TIMEOUT)
    assert started["value"].status_code == 201 and saved["value"].status_code == 200
    body = started["value"].json()
    assert body["title"] == "Push day" and len(body["exercises"]) == 2  # the schedule before the save
    detail = call(client, alice, "GET", f"/programmes/{pid}").json()
    assert [d["name"] for d in detail["days"]] == ["Push v2"]  # the save then applied


# --- 6. one active session ---------------------------------------------------------------------------------------

def test_simultaneous_starts_give_one_201_and_one_409(app, alice: str, scoped_engine: Engine) -> None:
    barrier = threading.Barrier(2)

    def attempt():
        with TestClient(app, raise_server_exceptions=False) as c:
            barrier.wait(timeout=5)
            return start(c, alice)

    threads = [in_thread(attempt) for _ in range(2)]
    for thread, _ in threads:
        thread.join(TIMEOUT)
    results = [result for _, result in threads]
    assert all("error" not in r for r in results)
    assert sorted(r["value"].status_code for r in results) == [201, 409]
    assert [r["value"].json() for r in results if r["value"].status_code == 409] == [ALREADY_ACTIVE]
    assert count(scoped_engine, WorkoutSession, WorkoutSession.status == "in_progress") == 1


def test_a_start_racing_an_uncommitted_start_is_decided_by_the_unique_index(
    client: TestClient, alice: str, gated_app, scoped_engine: Engine
) -> None:
    """The first start is held after its INSERT, so the second passes the pre-check (it cannot
    see uncommitted rows), reaches its own INSERT and waits on the unique index. Once the first
    commits, the second fails on the index: the 409 here comes from the index mapping."""
    gate = Gate(at="commit")
    first_app = gated_app(gate)
    first = second = None
    try:
        def first_start():
            with TestClient(first_app, raise_server_exceptions=False) as c:
                return start(c, alice)

        first, result_a = in_thread(first_start)
        assert gate.reached.wait(TIMEOUT), "the first start never reached its commit"

        def second_start():
            with TestClient(client.app, raise_server_exceptions=False) as c:
                return start(c, alice)

        second, result_b = in_thread(second_start)
        assert wait_for_lock_wait(scoped_engine, "INSERT INTO %workout_sessions%") == 1, "the second start did not reach the index"
    finally:
        gate.release.set()
        for thread in (first, second):
            if thread is not None:
                thread.join(TIMEOUT)
    assert result_a["value"].status_code == 201
    assert result_b["value"].status_code == 409 and result_b["value"].json() == ALREADY_ACTIVE
    assert count(scoped_engine, WorkoutSession) == 1
    # The rolled-back request left the connection usable.
    assert call(client, alice, "GET", "/workout-sessions/current").json()["id"] == result_a["value"].json()["id"]


def test_an_active_session_blocks_a_new_start_until_it_ends(client: TestClient, alice: str, scoped_engine: Engine) -> None:
    first = start(client, alice).json()["id"]
    response = start(client, alice)
    assert response.status_code == 409 and response.json() == ALREADY_ACTIVE
    assert end(client, alice, first).status_code == 200
    assert start(client, alice).status_code == 201
    assert count(scoped_engine, WorkoutSession) == 2


# --- 7. ending ---------------------------------------------------------------------------------------------------

def test_end_completes_once_and_leaves_entries_and_sets_alone(
    client: TestClient, db: Session, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    _, day_id = active_programme(client, alice, exercises)
    session_id = start(client, alice, day_id).json()["id"]
    first_entry = stored(scoped_engine, session_id)["entries"][0][0]
    db.add(WorkoutSet(workout_session_exercise_id=first_entry, set_number=1, reps=6, weight=Decimal("80.00")))
    db.commit()

    ended = end(client, alice, session_id)
    assert ended.status_code == 200
    body = ended.json()
    row = stored(scoped_engine, session_id)
    assert row["status"] == "completed" and row["completed_at"] >= row["started_at"]
    assert datetime.fromisoformat(body["completed_at"]) == row["completed_at"]
    assert body["duration_seconds"] == int((row["completed_at"] - row["started_at"]).total_seconds())
    assert [entry[4] for entry in row["entries"]] == [False, False]  # nothing auto-completed
    assert body["exercises"][0]["sets"] == [{"set_number": 1, "reps": 6, "weight": "80.00"}]
    assert count(scoped_engine, WorkoutSet) == 1

    again = end(client, alice, session_id)  # idempotent: the same session, the same end time
    assert again.status_code == 200 and again.json() == body
    assert stored(scoped_engine, session_id)["completed_at"] == row["completed_at"]


def test_an_abandoned_session_cannot_be_ended(client: TestClient, alice: str, scoped_engine: Engine) -> None:
    session_id = start(client, alice).json()["id"]
    with scoped_engine.begin() as conn:
        conn.execute(update(WorkoutSession).where(WorkoutSession.id == session_id).values(status="abandoned"))
    response = end(client, alice, session_id)
    assert response.status_code == 409 and response.json() == {"detail": "An abandoned session cannot be ended."}
    assert stored(scoped_engine, session_id)["status"] == "abandoned"


def test_ending_is_per_user(client: TestClient, alice: str, bob: str, scoped_engine: Engine) -> None:
    mine, theirs = start(client, alice).json()["id"], start(client, bob).json()["id"]
    assert end(client, alice, mine).status_code == 200
    assert stored(scoped_engine, theirs)["status"] == "in_progress"
    assert call(client, bob, "GET", "/workout-sessions/current").json()["id"] == theirs


def test_two_ends_take_turns_and_the_second_keeps_the_first_end_time(
    client: TestClient, alice: str, gated_app, scoped_engine: Engine
) -> None:
    session_id = start(client, alice).json()["id"]
    gate = Gate(at="commit")
    first_app = gated_app(gate)
    first = second = None
    try:
        def first_end():
            with TestClient(first_app, raise_server_exceptions=False) as c:
                return end(c, alice, session_id)

        first, result_a = in_thread(first_end)
        assert gate.reached.wait(TIMEOUT)

        def second_end():
            with TestClient(client.app, raise_server_exceptions=False) as c:
                return end(c, alice, session_id)

        second, result_b = in_thread(second_end)
        assert wait_for_lock_wait(scoped_engine, "SELECT %workout_sessions%FOR UPDATE OF%") == 1, "the second end did not wait"
    finally:
        gate.release.set()
        for thread in (first, second):
            if thread is not None:
                thread.join(TIMEOUT)
    a, b = result_a["value"], result_b["value"]
    assert a.status_code == b.status_code == 200
    assert a.json()["completed_at"] == b.json()["completed_at"] == stored(scoped_engine, session_id)["completed_at"].isoformat().replace("+00:00", "Z")


# --- 8. history ----------------------------------------------------------------------------------------------------

def add_history(db: Session, owner: int, started: datetime, *, status: str = "completed", minutes: int | None = 45,
                entries: tuple[tuple[bool, int], ...] = (), session_id: int | None = None) -> int:
    session = WorkoutSession(id=session_id, user_id=owner, status=status, started_at=started,
                             completed_at=None if minutes is None else started + timedelta(minutes=minutes),
                             scheduled_date=started.date())
    db.add(session)
    db.flush()
    for position, (done, sets) in enumerate(entries):
        entry = WorkoutSessionExercise(workout_session_id=session.id, name_snapshot=f"E{position}", position=position,
                                       completed=done)
        db.add(entry)
        db.flush()
        db.add_all([WorkoutSet(workout_session_exercise_id=entry.id, set_number=n + 1, reps=5) for n in range(sets)])
    db.commit()
    return session.id


def test_history_pages_newest_first_without_gaps_or_duplicates(
    client: TestClient, db: Session, alice: str, bob: str, scoped_engine: Engine
) -> None:
    owner = user_id(db, "alice@example.com")
    base = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
    tie = base + timedelta(days=3)
    ids = [add_history(db, owner, base + timedelta(days=d)) for d in (0, 1, 2)]
    # Three sessions with the same start, inserted out of id order (storage order differs from id
    # order). The pages must return them as 5003, 5002, 5001. Note: the history index already
    # yields id DESC within a tie, so the SQL tie-breaker itself is guarded by the unit test.
    ids += [add_history(db, owner, tie, session_id=sid) for sid in (5003, 5001, 5002)]
    ids.append(add_history(db, owner, base + timedelta(days=4), status="abandoned", minutes=None))
    add_history(db, user_id(db, "bob@example.com"), base + timedelta(days=5))  # someone else's
    active = start(client, alice).json()["id"]

    with Session(scoped_engine) as fresh:
        expected = fresh.scalars(
            select(WorkoutSession.id).where(WorkoutSession.user_id == owner)
            .order_by(WorkoutSession.started_at.desc(), WorkoutSession.id.desc())
        ).all()
    assert expected[0] == active and len(expected) == 8

    seen, query = [], "limit=2"
    for _ in range(10):  # bounded
        page = call(client, alice, "GET", f"/workout-sessions?{query}").json()
        seen += [item["id"] for item in page["items"]]
        if page["next_before_id"] is None:
            assert page["next_before_started_at"] is None
            break
        assert page["next_before_id"] == page["items"][-1]["id"]  # the cursor is the last returned item
        query = (f"limit=2&before_started_at={page['next_before_started_at'].replace('+', '%2B')}"
                 f"&before_id={page['next_before_id']}")
    assert seen == list(expected)  # every session once, in order, ties broken by id
    statuses = {item["id"]: item["status"] for item in call(client, alice, "GET", "/workout-sessions?limit=100").json()["items"]}
    assert {"completed", "abandoned", "in_progress"} == set(statuses.values())


def test_history_counts_and_durations(client: TestClient, db: Session, alice: str, scoped_engine: Engine) -> None:
    owner = user_id(db, "alice@example.com")
    started = datetime(2026, 11, 2, 18, 0, tzinfo=UTC)
    finished = add_history(db, owner, started, minutes=75, entries=((True, 2), (False, 0), (True, 3)))
    abandoned = add_history(db, owner, started - timedelta(days=1), status="abandoned", minutes=None, entries=((False, 1),))
    active = start(client, alice).json()["id"]
    items = {item["id"]: item for item in call(client, alice, "GET", "/workout-sessions").json()["items"]}

    assert {k: items[finished][k] for k in ("exercise_count", "completed_exercise_count", "set_count", "duration_seconds")} == {
        "exercise_count": 3, "completed_exercise_count": 2, "set_count": 5, "duration_seconds": 75 * 60}
    assert (items[abandoned]["set_count"], items[abandoned]["duration_seconds"]) == (1, 0)
    assert (items[active]["exercise_count"], items[active]["set_count"]) == (0, 0)
    # The active session's running duration comes from PostgreSQL's clock.
    started_at = stored(scoped_engine, active)["started_at"]
    assert 0 <= items[active]["duration_seconds"] <= (db_clock(scoped_engine) - started_at).total_seconds() + 1


# --- 9. timezones ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("timezone", ["UTC", "Europe/London", "Pacific/Auckland", "America/Los_Angeles"])
def test_local_date_is_the_users_calendar_date_at_the_start(client: TestClient, scoped_engine: Engine, timezone: str) -> None:
    token = token_of(register(client, f"tz-{timezone.replace('/', '-').lower()}@example.com", timezone=timezone))
    body = start(client, token).json()
    row = stored(scoped_engine, body["id"])
    assert row["scheduled_date"] == row["started_at"].astimezone(ZoneInfo(timezone)).date()
    assert body["local_date"] == row["scheduled_date"].isoformat()


# --- 10. query counts ----------------------------------------------------------------------------------------------------

def test_detail_current_and_history_query_counts_do_not_grow(
    client: TestClient, db: Session, alice: str, scoped_engine: Engine
) -> None:
    owner = user_id(db, "alice@example.com")
    small = add_history(db, owner, datetime(2026, 10, 1, tzinfo=UTC), entries=((True, 1),))
    large = add_history(db, owner, datetime(2026, 10, 2, tzinfo=UTC), entries=tuple((n % 2 == 0, 5) for n in range(30)))
    counts = {}
    for label, session_id in (("small", small), ("large", large)):
        with recorded_statements(scoped_engine) as seen:
            assert call(client, alice, "GET", f"/workout-sessions/{session_id}").status_code == 200
        counts[label] = selects(seen)
    assert counts["small"] == counts["large"] <= 5, counts  # 1 entry/1 set vs 30 entries/150 sets

    with recorded_statements(scoped_engine) as seen:
        history_one = call(client, alice, "GET", "/workout-sessions?limit=1")
    one = selects(seen)
    for day in range(3, 28):
        add_history(db, owner, datetime(2026, 10, day, tzinfo=UTC), entries=((True, 3), (False, 2)))
    with recorded_statements(scoped_engine) as seen:
        history_many = call(client, alice, "GET", "/workout-sessions?limit=100")
    assert history_one.status_code == history_many.status_code == 200
    assert len(history_many.json()["items"]) == 27
    assert selects(seen) == one <= 3, (one, selects(seen))  # one history query, however many sessions

    active = start(client, alice).json()["id"]
    with scoped_engine.begin() as conn:  # give the active session a large body too
        for position in range(20):
            entry_id = conn.execute(
                WorkoutSessionExercise.__table__.insert().values(
                    workout_session_id=active, name_snapshot=f"X{position}", position=position, completed=False)
                .returning(WorkoutSessionExercise.__table__.c.id)).scalar_one()
            conn.execute(WorkoutSet.__table__.insert(), [{"workout_session_exercise_id": entry_id, "set_number": n, "reps": 5} for n in (1, 2, 3)])
    with recorded_statements(scoped_engine) as seen:
        current = call(client, alice, "GET", "/workout-sessions/current")
    assert current.status_code == 200 and len(current.json()["exercises"]) == 20
    assert selects(seen) == counts["small"], (selects(seen), counts)


def test_a_start_waiting_for_a_save_that_removes_the_day_gets_422_not_500(
    client: TestClient, alice: str, exercises: dict, gated_app, scoped_engine: Engine
) -> None:
    """The save deletes Monday while the start waits for the programme lock. After the lock the
    start re-reads the day with a fresh statement and finds it gone; a single locked join would
    have returned the deleted day from its old snapshot and failed on the foreign key."""
    pid, day_id = active_programme(client, alice, exercises)
    gate = Gate(at="commit")
    save_app = gated_app(gate)
    save = begin = None
    try:
        def remove_monday():
            with TestClient(save_app, raise_server_exceptions=False) as c:
                return put_schedule(c, alice, pid, [{"day_of_week": 3, "name": "Pull day", "exercises": []}])

        save, saved = in_thread(remove_monday)
        assert gate.reached.wait(TIMEOUT)

        def begin_session():
            with TestClient(client.app, raise_server_exceptions=False) as c:
                return start(c, alice, day_id)

        begin, started = in_thread(begin_session)
        assert wait_for_lock_wait(scoped_engine, "SELECT %programmes%FOR SHARE OF%") == 1, "the start did not wait"
    finally:
        gate.release.set()
        for thread in (save, begin):
            if thread is not None:
                thread.join(TIMEOUT)
    assert saved["value"].status_code == 200
    assert started["value"].status_code == 422 and started["value"].json() == UNKNOWN_DAY
    assert count(scoped_engine, WorkoutSession) == 0


# --- 9. abandoning (Phase 6.3) ---------------------------------------------------------------------------------------

def test_abandon_marks_the_session_and_keeps_its_entries_and_sets(
    client: TestClient, db: Session, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    _, day_id = active_programme(client, alice, exercises)
    session_id = start(client, alice, day_id).json()["id"]
    first_entry = stored(scoped_engine, session_id)["entries"][0][0]
    db.add(WorkoutSet(workout_session_exercise_id=first_entry, set_number=1, reps=6, weight=Decimal("80.00")))
    db.commit()
    before = stored(scoped_engine, session_id)["entries"]

    response = abandon(client, alice, session_id)
    assert response.status_code == 200
    body = response.json()
    row = stored(scoped_engine, session_id)
    assert body["status"] == row["status"] == "abandoned"
    assert row["completed_at"] is not None and row["completed_at"] >= row["started_at"]  # the end time
    assert datetime.fromisoformat(body["completed_at"]) == row["completed_at"]
    assert body["duration_seconds"] == int((row["completed_at"] - row["started_at"]).total_seconds())
    assert row["entries"] == before  # entries untouched (nothing auto-completed or removed)
    assert body["exercises"][0]["sets"] == [{"set_number": 1, "reps": 6, "weight": "80.00"}]
    assert count(scoped_engine, WorkoutSet) == 1
    # It is no longer current, so a new session can start.
    assert call(client, alice, "GET", "/workout-sessions/current").json() is None
    assert start(client, alice).status_code == 201


def test_repeating_an_abandon_is_a_no_op_that_keeps_the_first_end_time(
    client: TestClient, alice: str, scoped_engine: Engine
) -> None:
    session_id = start(client, alice).json()["id"]
    first = abandon(client, alice, session_id)
    again = abandon(client, alice, session_id)
    assert first.status_code == again.status_code == 200 and again.json() == first.json()
    assert stored(scoped_engine, session_id)["completed_at"].isoformat().replace("+00:00", "Z") == first.json()["completed_at"]


def test_abandoning_a_session_without_a_recorded_end_returns_it_unchanged(
    client: TestClient, alice: str, scoped_engine: Engine
) -> None:
    session_id = start(client, alice).json()["id"]
    with scoped_engine.begin() as conn:  # an older abandoned row, as the schema allows
        conn.execute(update(WorkoutSession).where(WorkoutSession.id == session_id).values(status="abandoned"))
    response = abandon(client, alice, session_id)
    assert response.status_code == 200 and response.json()["completed_at"] is None
    assert stored(scoped_engine, session_id)["completed_at"] is None


def test_a_completed_session_cannot_be_abandoned(client: TestClient, alice: str, scoped_engine: Engine) -> None:
    session_id = start(client, alice).json()["id"]
    ended = end(client, alice, session_id).json()
    response = abandon(client, alice, session_id)
    assert response.status_code == 409 and response.json() == {"detail": "A completed session cannot be abandoned."}
    row = stored(scoped_engine, session_id)
    assert row["status"] == "completed" and row["completed_at"].isoformat().replace("+00:00", "Z") == ended["completed_at"]


def test_abandon_is_per_user_and_missing_is_the_same_404(client: TestClient, alice: str, bob: str, scoped_engine: Engine) -> None:
    mine, theirs = start(client, alice).json()["id"], start(client, bob).json()["id"]
    foreign = abandon(client, alice, theirs)
    missing = abandon(client, alice, 999_999)
    assert foreign.status_code == missing.status_code == 404 and foreign.json() == missing.json() == NOT_FOUND
    assert stored(scoped_engine, theirs)["status"] == "in_progress"
    assert abandon(client, alice, mine).status_code == 200
    assert stored(scoped_engine, theirs)["status"] == "in_progress"  # still bob's, untouched


def test_an_abandoned_session_rejects_further_changes(client: TestClient, alice: str, exercises: dict, scoped_engine: Engine) -> None:
    session_id = start(client, alice).json()["id"]
    assert abandon(client, alice, session_id).status_code == 200
    response = call(client, alice, "POST", f"/workout-sessions/{session_id}/exercises", json={"exercise_id": exercises["shared"]})
    assert response.status_code == 409
    assert end(client, alice, session_id).status_code == 409  # existing behaviour: an abandoned session cannot be ended


def test_two_abandons_take_turns_and_the_second_keeps_the_first_end_time(
    client: TestClient, alice: str, gated_app, scoped_engine: Engine
) -> None:
    session_id = start(client, alice).json()["id"]
    gate = Gate(at="commit")
    first_app = gated_app(gate)
    first = second = None
    try:
        def first_call():
            with TestClient(first_app, raise_server_exceptions=False) as c:
                return abandon(c, alice, session_id)

        first, result_a = in_thread(first_call)
        assert gate.reached.wait(TIMEOUT)

        def second_call():
            with TestClient(client.app, raise_server_exceptions=False) as c:
                return abandon(c, alice, session_id)

        second, result_b = in_thread(second_call)
        assert wait_for_lock_wait(scoped_engine, "SELECT %workout_sessions%FOR UPDATE OF%") == 1, "the second abandon did not wait"
    finally:
        gate.release.set()
        for thread in (first, second):
            if thread is not None:
                thread.join(TIMEOUT)
    a, b = result_a["value"], result_b["value"]
    assert a.status_code == b.status_code == 200
    assert a.json()["completed_at"] == b.json()["completed_at"] == stored(scoped_engine, session_id)["completed_at"].isoformat().replace("+00:00", "Z")


def test_an_end_and_an_abandon_racing_have_exactly_one_winner(
    client: TestClient, alice: str, gated_app, scoped_engine: Engine
) -> None:
    session_id = start(client, alice).json()["id"]
    gate = Gate(at="commit")
    first_app = gated_app(gate)
    first = second = None
    try:
        def ending():
            with TestClient(first_app, raise_server_exceptions=False) as c:
                return end(c, alice, session_id)

        first, ended = in_thread(ending)
        assert gate.reached.wait(TIMEOUT)

        def abandoning():
            with TestClient(client.app, raise_server_exceptions=False) as c:
                return abandon(c, alice, session_id)

        second, abandoned = in_thread(abandoning)
        assert wait_for_lock_wait(scoped_engine, "SELECT %workout_sessions%FOR UPDATE OF%") == 1, "the abandon did not wait"
    finally:
        gate.release.set()
        for thread in (first, second):
            if thread is not None:
                thread.join(TIMEOUT)
    assert ended["value"].status_code == 200
    assert abandoned["value"].status_code == 409 and abandoned["value"].json() == {"detail": "A completed session cannot be abandoned."}
    assert stored(scoped_engine, session_id)["status"] == "completed"


# --- 10. history filter by status (Phase 6.3) ------------------------------------------------------------------------

def history(client: TestClient, token: str, query: str = ""):
    return call(client, token, "GET", f"/workout-sessions?{query}")


def mixed_history(db: Session, owner: int) -> dict[str, list[int]]:
    base = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
    ids: dict[str, list[int]] = {"completed": [], "abandoned": [], "in_progress": []}
    for day in range(7):  # completed, completed, abandoned in rotation: 5 completed, 2 abandoned
        status = "abandoned" if day % 3 == 2 else "completed"
        ids[status].append(add_history(db, owner, base + timedelta(days=day), status=status,
                                       minutes=None if status == "abandoned" else 40))
    ids["in_progress"].append(add_history(db, owner, base + timedelta(days=8), status="in_progress", minutes=None))
    return ids


@pytest.mark.parametrize("status", ["completed", "abandoned", "in_progress"])
def test_history_can_be_filtered_to_one_status(client: TestClient, db: Session, alice: str, bob: str, status: str) -> None:
    ids = mixed_history(db, user_id(db, "alice@example.com"))
    add_history(db, user_id(db, "bob@example.com"), datetime(2026, 11, 3, tzinfo=UTC), status=status,
                minutes=40 if status == "completed" else None)  # someone else's
    items = history(client, alice, f"status={status}&limit=100").json()["items"]
    assert [item["id"] for item in items] == sorted(ids[status], reverse=True)  # newest first, only this status
    assert {item["status"] for item in items} == {status}


def test_without_a_filter_every_status_is_listed_as_before(client: TestClient, db: Session, alice: str) -> None:
    ids = mixed_history(db, user_id(db, "alice@example.com"))
    items = history(client, alice, "limit=100").json()["items"]
    assert sorted(item["id"] for item in items) == sorted(sum(ids.values(), []))
    assert {item["status"] for item in items} == {"completed", "abandoned", "in_progress"}


def test_an_unknown_status_is_422(client: TestClient, alice: str) -> None:
    for value in ("done", "COMPLETED", "", "completed,abandoned"):
        assert history(client, alice, f"status={value}").status_code == 422


def test_a_status_with_no_sessions_gives_an_empty_page(client: TestClient, alice: str) -> None:
    assert history(client, alice, "status=completed").json() == {"items": [], "next_before_started_at": None, "next_before_id": None}


def test_keyset_pagination_works_with_a_status_filter(client: TestClient, db: Session, alice: str) -> None:
    ids = mixed_history(db, user_id(db, "alice@example.com"))
    seen, query = [], "status=completed&limit=2"
    for _ in range(10):  # bounded
        page = history(client, alice, query).json()
        assert all(item["status"] == "completed" for item in page["items"])
        seen += [item["id"] for item in page["items"]]
        if page["next_before_id"] is None:
            break
        query = (f"status=completed&limit=2&before_started_at={page['next_before_started_at'].replace('+', '%2B')}"
                 f"&before_id={page['next_before_id']}")
    assert seen == sorted(ids["completed"], reverse=True)  # all five once, in order, no abandoned ones


# --- 11. abandoned sessions never count as completed work ----------------------------------------------------------------

def test_an_abandoned_session_is_not_counted_by_progress_frequency_or_streak(
    client: TestClient, db: Session, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    _, day_id = active_programme(client, alice, exercises)
    session_id = start(client, alice, day_id).json()["id"]  # a planned session, so the streak would look at it
    entry = stored(scoped_engine, session_id)["entries"][0][0]
    db.add(WorkoutSet(workout_session_exercise_id=entry, set_number=1, reps=6, weight=Decimal("80.00")))
    db.commit()

    def totals():
        summary = call(client, alice, "GET", "/progress/summary").json()
        weeks = call(client, alice, "GET", "/analytics/workout-frequency").json()["buckets"]
        volume = call(client, alice, "GET", "/analytics/training-volume").json()
        streak = call(client, alice, "GET", "/analytics/streak").json()
        return (summary["total_completed_sessions"], sum(b["sessions"] for b in weeks), volume["total_volume_kg"],
                streak["current_streak"])

    assert totals() == (0, 0, "0.00", 0)  # in progress: not completed yet
    assert abandon(client, alice, session_id).status_code == 200
    assert totals() == (0, 0, "0.00", 0)  # abandoned: still nothing completed, volume not counted
    assert call(client, alice, "GET", "/progress/summary").json()["total_training_seconds"] == 0
