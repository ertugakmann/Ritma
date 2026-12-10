"""Entry and set endpoints of an active workout session against real PostgreSQL.

Concurrency tests hold one request's real transaction open with the gated session and observe
the other waiting on the session row lock in pg_stat_activity (bounded; gates are released in
`finally`). Each of the four mutations is raced against End in both orders.
"""
import threading
from decimal import Decimal

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session

from app.api.routes import workout_sessions as routes
from app.db.session import get_db
from app.models import Exercise, WorkoutSession, WorkoutSessionExercise, WorkoutSet
from tests.test_programme_schedule_db import (  # noqa: F401  (fixtures used by name)
    TIMEOUT,
    Gate,
    alice,
    bob,
    call,
    exercises,
    gated_app,
    in_thread,
    wait_for_lock_wait,
)
from tests.test_workout_sessions_db import end, start, stored

pytestmark = pytest.mark.integration

ENDED = {"detail": "This workout session has ended."}
ENTRY_NOT_FOUND = {"detail": "Session exercise not found"}
SESSION_NOT_FOUND = {"detail": "Workout session not found"}
UNKNOWN_EXERCISE = {"detail": [{"loc": ["body", "exercise_id"], "msg": "Unknown exercise", "type": "value_error"}]}
SESSION_LOCK = "SELECT %workout_sessions%FOR UPDATE OF%"


def add(client: TestClient, token: str, session_id: int, exercise_id: int):
    return call(client, token, "POST", f"/workout-sessions/{session_id}/exercises", json={"exercise_id": exercise_id})


def complete(client: TestClient, token: str, session_id: int, entry_id: int, value: bool = True):
    return call(client, token, "PATCH", f"/workout-sessions/{session_id}/exercises/{entry_id}", json={"completed": value})


def put_sets(client: TestClient, token: str, session_id: int, entry_id: int, sets: list[dict]):
    return call(client, token, "PUT", f"/workout-sessions/{session_id}/exercises/{entry_id}/sets", json={"sets": sets})


def remove(client: TestClient, token: str, session_id: int, entry_id: int):
    return call(client, token, "DELETE", f"/workout-sessions/{session_id}/exercises/{entry_id}")


def snapshot(engine: Engine, session_id: int) -> list[tuple]:
    """Every entry with its sets, as stored, read with a fresh session."""
    with Session(engine) as fresh:
        entries = fresh.execute(
            select(WorkoutSessionExercise.id, WorkoutSessionExercise.position, WorkoutSessionExercise.exercise_id,
                   WorkoutSessionExercise.name_snapshot, WorkoutSessionExercise.completed,
                   WorkoutSessionExercise.target_sets, WorkoutSessionExercise.target_reps,
                   WorkoutSessionExercise.target_weight)
            .where(WorkoutSessionExercise.workout_session_id == session_id).order_by(WorkoutSessionExercise.position)
        ).all()
        result = []
        for row in entries:
            sets = fresh.execute(
                select(WorkoutSet.id, WorkoutSet.set_number, WorkoutSet.reps, WorkoutSet.weight)
                .where(WorkoutSet.workout_session_exercise_id == row[0]).order_by(WorkoutSet.set_number)
            ).all()
            result.append((*row, [tuple(s) for s in sets]))
        return result


def session_with_entry(client: TestClient, token: str, exercise_id: int) -> tuple[int, int]:
    session_id = start(client, token).json()["id"]
    entry_id = add(client, token, session_id, exercise_id).json()["id"]
    assert put_sets(client, token, session_id, entry_id, [{"reps": 8, "weight": "60.00"}, {"reps": 6, "weight": "62.50"}]).status_code == 200
    return session_id, entry_id


# --- adding ----------------------------------------------------------------------------------------------------

def test_add_shared_and_own_exercises_and_duplicates(client: TestClient, alice: str, exercises: dict, scoped_engine: Engine) -> None:
    session_id = start(client, alice).json()["id"]
    responses = [add(client, alice, session_id, ex) for ex in (exercises["shared"], exercises["alice"], exercises["shared"])]
    assert [r.status_code for r in responses] == [201, 201, 201]
    assert [(r.json()["position"], r.json()["name"]) for r in responses] == [(0, "Back squat"), (1, "Alice row"), (2, "Back squat")]
    assert all(r.json()["sets"] == [] and r.json()["completed"] is False and r.json()["target_sets"] is None for r in responses)
    stored_entries = snapshot(scoped_engine, session_id)
    assert [(pos, ex, name, done, ts, tr, tw, sets) for _, pos, ex, name, done, ts, tr, tw, sets in stored_entries] == [
        (0, exercises["shared"], "Back squat", False, None, None, None, []),
        (1, exercises["alice"], "Alice row", False, None, None, None, []),
        (2, exercises["shared"], "Back squat", False, None, None, None, []),
    ]


def test_another_users_exercise_is_the_same_422_as_a_missing_one(
    client: TestClient, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    session_id = start(client, alice).json()["id"]
    with Session(scoped_engine) as fresh:
        missing = (fresh.scalar(select(Exercise.id).order_by(Exercise.id.desc()).limit(1)) or 0) + 1000
    foreign, absent = add(client, alice, session_id, exercises["bob"]), add(client, alice, session_id, missing)
    assert foreign.status_code == absent.status_code == 422
    assert foreign.json() == absent.json() == UNKNOWN_EXERCISE
    assert "Bob curl" not in foreign.text and snapshot(scoped_engine, session_id) == []


def test_a_session_holds_at_most_fifty_entries(client: TestClient, alice: str, exercises: dict, scoped_engine: Engine) -> None:
    session_id = start(client, alice).json()["id"]
    for _ in range(50):
        assert add(client, alice, session_id, exercises["shared"]).status_code == 201
    response = add(client, alice, session_id, exercises["shared"])
    assert response.status_code == 409 and response.json() == {"detail": "A workout session can hold at most 50 exercises."}
    assert [row[1] for row in snapshot(scoped_engine, session_id)] == list(range(50))


def test_snapshot_name_survives_rename_and_exercise_deletion(
    client: TestClient, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    session_id = start(client, alice).json()["id"]
    entry_id = add(client, alice, session_id, exercises["alice"]).json()["id"]
    assert put_sets(client, alice, session_id, entry_id, [{"reps": 10, "weight": "40.00"}]).status_code == 200

    assert call(client, alice, "PATCH", f"/exercises/{exercises['alice']}", json={"name": "Renamed row"}).status_code == 200
    assert snapshot(scoped_engine, session_id)[0][3] == "Alice row"

    assert call(client, alice, "DELETE", f"/exercises/{exercises['alice']}").status_code == 204  # SET NULL on the entry
    [row] = snapshot(scoped_engine, session_id)
    assert (row[2], row[3], [(n, r, w) for _, n, r, w in row[8]]) == (None, "Alice row", [(1, 10, Decimal("40.00"))])
    # The entry stays usable.
    response = put_sets(client, alice, session_id, entry_id, [{"reps": 12, "weight": "35"}])
    assert response.status_code == 200 and response.json()["exercise_id"] is None and response.json()["name"] == "Alice row"


def test_concurrent_adds_get_distinct_positions(app, alice: str, exercises: dict, scoped_engine: Engine) -> None:
    with TestClient(app, raise_server_exceptions=False) as setup:
        session_id = start(setup, alice).json()["id"]
    barrier = threading.Barrier(4)

    def attempt():
        with TestClient(app, raise_server_exceptions=False) as c:
            barrier.wait(timeout=5)
            return add(c, alice, session_id, exercises["shared"])

    threads = [in_thread(attempt) for _ in range(4)]
    for thread, _ in threads:
        thread.join(TIMEOUT)
    assert all("error" not in result and result["value"].status_code == 201 for _, result in threads)
    assert sorted(row[1] for row in snapshot(scoped_engine, session_id)) == [0, 1, 2, 3]


def is_entry_insert(statement: str) -> bool:
    words = statement.split()
    return len(words) >= 3 and words[0].upper() == "INSERT" and words[2].split(".")[-1].strip('"') == "workout_session_exercises"


def test_exercise_delete_waits_for_an_add_then_nulls_the_reference(
    client: TestClient, alice: str, exercises: dict, gated_app, scoped_engine: Engine
) -> None:
    """FOR KEY SHARE: the add is paused after its exercise check but BEFORE its INSERT (an
    inserted row's own foreign-key check would lock the exercise too, so pausing earlier isolates
    the endpoint's explicit lock). A rename still goes through; the delete must wait. Once the
    add commits, the delete succeeds and SET NULL clears the new entry's reference while its
    name snapshot (taken before the rename) stays."""
    session_id = start(client, alice).json()["id"]
    target = exercises["alice"]
    gate = Gate(at="flush")
    add_app = gated_app(gate)
    add_thread = delete_thread = None
    try:
        def add_entry():
            with TestClient(add_app, raise_server_exceptions=False) as c:
                return add(c, alice, session_id, target)

        add_thread, added = in_thread(add_entry)
        assert gate.reached.wait(TIMEOUT), "the add never reached its flush"
        before = gate.before_gate
        assert before is not None
        assert sum("FOR KEY SHARE OF exercises" in s for s in before) == 1
        assert not any(is_entry_insert(s) for s in before), "the entry was inserted before the gate"

        with TestClient(client.app, raise_server_exceptions=False) as c:
            rename_thread, renamed = in_thread(lambda: call(c, alice, "PATCH", f"/exercises/{target}", json={"name": "Alice row v2"}))
            rename_thread.join(TIMEOUT)
            assert not rename_thread.is_alive(), "a rename was blocked by the add's key-share lock"
            assert renamed["value"].status_code == 200

        def delete():
            with TestClient(client.app, raise_server_exceptions=False) as c:
                return call(c, alice, "DELETE", f"/exercises/{target}")

        delete_thread, deleted = in_thread(delete)
        assert wait_for_lock_wait(scoped_engine, "DELETE FROM %exercises%") == 1, "the delete did not wait"
        assert delete_thread.is_alive()
    finally:
        gate.release.set()
        for thread in (add_thread, delete_thread):
            if thread is not None:
                thread.join(TIMEOUT)
    assert "error" not in added and added["value"].status_code == 201
    assert added["value"].json()["name"] == "Alice row"  # read under the lock, before the rename committed
    assert any(is_entry_insert(s) for s in gate.statements[len(gate.before_gate):])
    assert "error" not in deleted and deleted["value"].status_code == 204
    [row] = snapshot(scoped_engine, session_id)
    assert (row[2], row[3]) == (None, "Alice row")


# --- completion ----------------------------------------------------------------------------------------------------

def test_completion_changes_only_the_flag(client: TestClient, alice: str, exercises: dict, scoped_engine: Engine) -> None:
    session_id, entry_id = session_with_entry(client, alice, exercises["shared"])
    before = snapshot(scoped_engine, session_id)
    for value in (True, True, False, True):
        response = complete(client, alice, session_id, entry_id, value)
        assert response.status_code == 200 and response.json()["completed"] is value
    after = snapshot(scoped_engine, session_id)
    assert after[0][4] is True
    assert after[0][:4] + after[0][5:] == before[0][:4] + before[0][5:]  # everything else unchanged


# --- sets ----------------------------------------------------------------------------------------------------------

def sets_of(engine: Engine, session_id: int) -> list[tuple]:
    return snapshot(engine, session_id)[0][8]


def test_set_replacement_grows_shrinks_and_keeps_rows_in_place(
    client: TestClient, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    session_id = start(client, alice).json()["id"]
    entry_id = add(client, alice, session_id, exercises["shared"]).json()["id"]

    assert put_sets(client, alice, session_id, entry_id, [{"reps": 5, "weight": "100"}]).status_code == 200
    [(first_id, number, reps, weight)] = sets_of(scoped_engine, session_id)
    assert (number, reps, weight) == (1, 5, Decimal("100.00"))

    grown = put_sets(client, alice, session_id, entry_id, [{"reps": 5, "weight": "100"}, {"reps": 4, "weight": "102.25"},
                                                           {"reps": 3, "weight": "0.05"}])  # 1 -> 3
    assert grown.status_code == 200
    three = sets_of(scoped_engine, session_id)
    assert [(n, r, w) for _, n, r, w in three] == [(1, 5, Decimal("100.00")), (2, 4, Decimal("102.25")), (3, 3, Decimal("0.05"))]
    assert three[0][0] == first_id  # set 1 kept its row
    assert [s["weight"] for s in grown.json()["sets"]] == ["100.00", "102.25", "0.05"]

    same = put_sets(client, alice, session_id, entry_id, [{"reps": 1, "weight": "9999.99"}, {"reps": 2, "weight": None},
                                                          {"reps": 0, "weight": "0"}])  # 3 -> 3: no unique violation
    assert same.status_code == 200
    replaced = sets_of(scoped_engine, session_id)
    assert [i for i, *_ in replaced] == [i for i, *_ in three]  # updated in place
    assert [(n, r, w) for _, n, r, w in replaced] == [(1, 1, Decimal("9999.99")), (2, 2, None), (3, 0, Decimal("0.00"))]

    assert put_sets(client, alice, session_id, entry_id, [{"reps": 7, "weight": "62.5"}]).status_code == 200  # 3 -> 1
    assert [(i, n, r, w) for i, n, r, w in sets_of(scoped_engine, session_id)] == [(first_id, 1, 7, Decimal("62.50"))]

    assert put_sets(client, alice, session_id, entry_id, []).status_code == 200  # 1 -> 0
    assert sets_of(scoped_engine, session_id) == []


def test_logging_sets_does_not_complete_the_entry(client: TestClient, alice: str, exercises: dict, scoped_engine: Engine) -> None:
    session_id, entry_id = session_with_entry(client, alice, exercises["shared"])
    assert snapshot(scoped_engine, session_id)[0][4] is False
    assert complete(client, alice, session_id, entry_id, True).status_code == 200
    assert put_sets(client, alice, session_id, entry_id, [{"reps": 3}]).json()["completed"] is True


# --- delete ----------------------------------------------------------------------------------------------------------

def test_delete_cascades_sets_keeps_the_exercise_and_renumbers(
    client: TestClient, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    session_id = start(client, alice).json()["id"]
    ids = [add(client, alice, session_id, ex).json()["id"] for ex in (exercises["shared"], exercises["alice"], exercises["shared2"])]
    for entry_id in ids:
        put_sets(client, alice, session_id, entry_id, [{"reps": 5, "weight": "20"}, {"reps": 5, "weight": "25"}])
    before = {row[0]: row for row in snapshot(scoped_engine, session_id)}

    response = remove(client, alice, session_id, ids[1])
    assert response.status_code == 204 and response.content == b""
    after = snapshot(scoped_engine, session_id)
    assert [(row[0], row[1]) for row in after] == [(ids[0], 0), (ids[2], 1)]  # renumbered
    for row in after:  # the others' details and sets are untouched (only positions changed)
        assert row[2:] == before[row[0]][2:]
    with Session(scoped_engine) as fresh:
        assert fresh.scalar(select(WorkoutSet.id).where(WorkoutSet.workout_session_exercise_id == ids[1])) is None
        assert fresh.get(Exercise, exercises["alice"]) is not None


def test_foreign_entries_are_404(client: TestClient, alice: str, bob: str, exercises: dict, scoped_engine: Engine) -> None:
    old_session, old_entry = session_with_entry(client, alice, exercises["shared"])
    assert end(client, alice, old_session).status_code == 200
    session_id, _ = session_with_entry(client, alice, exercises["shared"])
    bob_session, bob_entry = session_with_entry(client, bob, exercises["shared"])
    before = snapshot(scoped_engine, old_session), snapshot(scoped_engine, bob_session)
    for entry_id in (old_entry, bob_entry, 999999):  # another session's, another user's, missing
        for response in (complete(client, alice, session_id, entry_id), put_sets(client, alice, session_id, entry_id, []),
                         remove(client, alice, session_id, entry_id)):
            assert response.status_code == 404 and response.json() == ENTRY_NOT_FOUND
    assert (snapshot(scoped_engine, old_session), snapshot(scoped_engine, bob_session)) == before
    assert add(client, bob, session_id, exercises["shared"]).json() == SESSION_NOT_FOUND


def test_ended_sessions_refuse_every_mutation(client: TestClient, alice: str, exercises: dict, scoped_engine: Engine) -> None:
    session_id, entry_id = session_with_entry(client, alice, exercises["shared"])
    assert end(client, alice, session_id).status_code == 200
    before = snapshot(scoped_engine, session_id)
    for response in (add(client, alice, session_id, exercises["shared"]), complete(client, alice, session_id, entry_id),
                     put_sets(client, alice, session_id, entry_id, []), remove(client, alice, session_id, entry_id)):
        assert response.status_code == 409 and response.json() == ENDED
    assert snapshot(scoped_engine, session_id) == before


# --- every mutation against End, both orders ----------------------------------------------------------------------------

MUTATIONS = {
    "add": lambda c, token, sid, eid, ex: add(c, token, sid, ex["shared2"]),
    "complete": lambda c, token, sid, eid, ex: complete(c, token, sid, eid, True),
    "sets": lambda c, token, sid, eid, ex: put_sets(c, token, sid, eid, [{"reps": 1, "weight": "1.00"}]),
    "delete": lambda c, token, sid, eid, ex: remove(c, token, sid, eid),
}
APPLIED = {  # what the stored session looks like once the mutation committed
    "add": lambda rows: len(rows) == 2 and rows[1][3] == "Bench press",
    "complete": lambda rows: rows[0][4] is True,
    "sets": lambda rows: [(n, r, w) for _, n, r, w in rows[0][8]] == [(1, 1, Decimal("1.00"))],
    "delete": lambda rows: rows == [],
}


def race(gated_app, engine: Engine, first_app_request, second_request) -> tuple[dict, dict]:
    """Run `first` on a gated app (held at commit, holding the session lock), wait until
    `second` is seen blocked on the session row, then release."""
    gate = Gate(at="commit")
    first_app = gated_app(gate)
    first = second = None
    try:
        def run_first():
            with TestClient(first_app, raise_server_exceptions=False) as c:
                return first_app_request(c)

        first, result_a = in_thread(run_first)
        assert gate.reached.wait(TIMEOUT), "the first request never reached its commit"
        second, result_b = in_thread(second_request)
        assert wait_for_lock_wait(engine, SESSION_LOCK) == 1, "the second request did not wait"
    finally:
        gate.release.set()
        for thread in (first, second):
            if thread is not None:
                thread.join(TIMEOUT)
    assert "error" not in result_a and "error" not in result_b
    return result_a, result_b


@pytest.mark.parametrize("mutation", list(MUTATIONS))
def test_a_mutation_holding_the_lock_makes_end_wait_and_is_kept(
    client: TestClient, alice: str, exercises: dict, gated_app, scoped_engine: Engine, mutation: str
) -> None:
    session_id, entry_id = session_with_entry(client, alice, exercises["shared"])

    def second():
        with TestClient(client.app, raise_server_exceptions=False) as c:
            return end(c, alice, session_id)

    changed, ended = race(gated_app, scoped_engine, lambda c: MUTATIONS[mutation](c, alice, session_id, entry_id, exercises), second)
    assert changed["value"].status_code in (200, 201, 204), changed["value"].text
    assert ended["value"].status_code == 200 and ended["value"].json()["status"] == "completed"
    assert stored(scoped_engine, session_id)["status"] == "completed"
    assert APPLIED[mutation](snapshot(scoped_engine, session_id))  # committed before End


@pytest.mark.parametrize("mutation", list(MUTATIONS))
def test_end_holding_the_lock_makes_the_mutation_wait_then_refuse(
    client: TestClient, alice: str, exercises: dict, gated_app, scoped_engine: Engine, mutation: str
) -> None:
    session_id, entry_id = session_with_entry(client, alice, exercises["shared"])
    before = snapshot(scoped_engine, session_id)

    def second():
        with TestClient(client.app, raise_server_exceptions=False) as c:
            return MUTATIONS[mutation](c, alice, session_id, entry_id, exercises)

    ended, changed = race(gated_app, scoped_engine, lambda c: end(c, alice, session_id), second)
    assert ended["value"].status_code == 200
    assert changed["value"].status_code == 409 and changed["value"].json() == ENDED
    assert stored(scoped_engine, session_id)["status"] == "completed"
    assert snapshot(scoped_engine, session_id) == before  # nothing committed after End


# --- the session lock, as seen on the endpoint's own connection ------------------------------------------------
#
# The races above observe waits; this records what each mutation's real connection executes,
# in order, so the explicit lock is checked directly (for Add, End would also wait on the
# entry INSERT's foreign-key lock, so the race alone does not prove the explicit lock).

SESSION_ROW_LOCK = "FOR UPDATE OF workout_sessions"
ENTRY_TABLES = ("workout_session_exercises", "workout_sets")


def recording_app(build_app, engine: Engine):
    """An app whose request sessions log every statement, COMMIT and ROLLBACK, in order, on the
    connection the request's transaction really uses (not engine-wide)."""
    log: list[str] = []
    app = build_app()

    def recorded_db():
        session = Session(engine, autoflush=False, expire_on_commit=False)
        watched: list = []

        def on_sql(_conn, _cursor, statement, *_rest) -> None:
            log.append(statement)

        def on_commit(_conn) -> None:
            log.append("<COMMIT>")

        def on_rollback(_conn) -> None:
            log.append("<ROLLBACK>")

        def watch(_session, _transaction, connection) -> None:
            if not any(connection is seen for seen in watched):
                event.listen(connection, "before_cursor_execute", on_sql)
                event.listen(connection, "commit", on_commit)
                event.listen(connection, "rollback", on_rollback)
                watched.append(connection)

        event.listen(session, "after_begin", watch)
        try:
            yield session
        finally:
            session.close()
            event.remove(session, "after_begin", watch)
            for connection in watched:
                event.remove(connection, "before_cursor_execute", on_sql)
                event.remove(connection, "commit", on_commit)
                event.remove(connection, "rollback", on_rollback)

    app.dependency_overrides[get_db] = recorded_db
    return app, log


def is_entry_write(statement: str) -> bool:
    """INSERT INTO / DELETE FROM / UPDATE on an entry or set table (schema-qualified or not)."""
    words = statement.split()
    if not words or words[0].upper() not in ("INSERT", "UPDATE", "DELETE"):
        return False
    target = words[1] if words[0].upper() == "UPDATE" else words[2] if len(words) > 2 else ""
    return target.split(".")[-1].strip('"') in ENTRY_TABLES


def lock_order_problems(log: list[str]) -> list[str]:
    """[] when the first statement touching workout_sessions is the owner-scoped FOR UPDATE
    (so the status the endpoint checks came from the locked row), every entry/set write comes
    after it, and the transaction ends in exactly one COMMIT after the last write."""
    touches = [i for i, s in enumerate(log) if "workout_sessions" in s]
    writes = [i for i, s in enumerate(log) if is_entry_write(s)]
    commits = [i for i, s in enumerate(log) if s == "<COMMIT>"]
    if not touches:
        return ["the session was never read"]
    first = log[touches[0]]
    problems = []
    if SESSION_ROW_LOCK not in first:
        problems.append("the first read of workout_sessions is not FOR UPDATE OF workout_sessions")
    if "workout_sessions.user_id" not in first or "workout_sessions.id" not in first:
        problems.append("the locked read is not scoped to the owner and the id")
    if not writes:
        problems.append("no entry/set write was recorded")
    elif writes[0] < touches[0]:
        problems.append("an entry/set write ran before the session lock")
    if "<ROLLBACK>" in log:
        problems.append("the transaction was rolled back")
    if len(commits) != 1 or (writes and commits[0] < writes[-1]):
        problems.append(f"expected exactly one COMMIT after the last write, got {commits}")
    return problems


@pytest.mark.parametrize("mutation", list(MUTATIONS))
def test_each_mutation_locks_the_owned_session_before_status_and_writes(
    client: TestClient, alice: str, exercises: dict, build_app, scoped_engine: Engine, mutation: str
) -> None:
    session_id, entry_id = session_with_entry(client, alice, exercises["shared"])
    app, log = recording_app(build_app, scoped_engine)
    with TestClient(app, raise_server_exceptions=False) as c:
        response = MUTATIONS[mutation](c, alice, session_id, entry_id, exercises)
    assert response.status_code in (200, 201, 204), response.text
    assert lock_order_problems(log) == [], log
    assert sum(SESSION_ROW_LOCK in s for s in log) == 1
    if mutation == "add":  # the exercise's key-share lock is taken after the session lock
        lock = next(i for i, s in enumerate(log) if SESSION_ROW_LOCK in s)
        assert next(i for i, s in enumerate(log) if "FOR KEY SHARE OF exercises" in s) > lock


def _owned(user, session_id: int):
    return select(WorkoutSession).where(WorkoutSession.id == session_id, WorkoutSession.user_id == user.id)


def _check(session):
    if session is None:
        raise HTTPException(404, routes.NOT_FOUND)
    if session.status != "in_progress":
        raise HTTPException(409, routes.SESSION_ENDED)
    return session


def _without_lock(db, user, session_id):
    """Control: _lock_active_session with the FOR UPDATE removed."""
    return _check(db.scalar(_owned(user, session_id)))


def _lock_after_status(db, user, session_id):
    """Control: the status checked on an unlocked read, the lock taken only afterwards."""
    _check(db.scalar(_owned(user, session_id)))
    return db.scalar(
        _owned(user, session_id).with_for_update(of=WorkoutSession).execution_options(populate_existing=True)
    )


@pytest.mark.parametrize("control", [_without_lock, _lock_after_status], ids=["lock-removed", "lock-after-status"])
@pytest.mark.parametrize("mutation", list(MUTATIONS))
def test_the_lock_order_check_fails_without_the_lock_or_with_it_late(
    client: TestClient, alice: str, exercises: dict, build_app, scoped_engine: Engine,
    monkeypatch: pytest.MonkeyPatch, mutation: str, control
) -> None:
    """The check above is not vacuous: with the explicit lock removed, or taken after the status
    was read, it reports the problem for every mutation - Add included."""
    session_id, entry_id = session_with_entry(client, alice, exercises["shared"])
    monkeypatch.setattr(routes, "_lock_active_session", control)
    app, log = recording_app(build_app, scoped_engine)
    with TestClient(app, raise_server_exceptions=False) as c:
        assert MUTATIONS[mutation](c, alice, session_id, entry_id, exercises).status_code in (200, 201, 204)
    assert "the first read of workout_sessions is not FOR UPDATE OF workout_sessions" in lock_order_problems(log)
    assert sum(SESSION_ROW_LOCK in s for s in log) == (0 if control is _without_lock else 1)


# --- rollback: a failure after a real write leaves nothing behind -----------------------------------------------

ROLLBACK_CASES = {
    # Two logged sets become three: the UPDATE of sets 1-2 runs, then the INSERT of set 3 fails.
    "sets": (lambda c, token, sid, ids: put_sets(c, token, sid, ids[0], [{"reps": 1}, {"reps": 2}, {"reps": 3}]),
             ["UPDATE", "INSERT"]),
    # Three entries, the first removed: the renumbering UPDATE runs, then the DELETE fails.
    "delete": (lambda c, token, sid, ids: remove(c, token, sid, ids[0]), ["UPDATE", "DELETE"]),
}


@pytest.mark.parametrize("case", list(ROLLBACK_CASES))
def test_a_failure_after_a_real_write_rolls_the_whole_mutation_back(
    client: TestClient, alice: str, exercises: dict, scoped_engine: Engine, case: str
) -> None:
    session_id, first = session_with_entry(client, alice, exercises["shared"])
    ids = [first] + [add(client, alice, session_id, exercises[key]).json()["id"] for key in ("alice", "shared2")]
    before = snapshot(scoped_engine, session_id)
    request, expected_writes = ROLLBACK_CASES[case]
    writes: list[str] = []

    def fail_on_second_write(_conn, _cursor, statement, *_rest) -> None:
        if is_entry_write(statement):
            writes.append(statement.split()[0].upper())
            if len(writes) == 2:
                raise RuntimeError("simulated failure after a real write")

    event.listen(scoped_engine, "before_cursor_execute", fail_on_second_write)
    try:
        response = request(client, alice, session_id, ids)
    finally:
        event.remove(scoped_engine, "before_cursor_execute", fail_on_second_write)

    assert response.status_code == 500 and response.json() == {"detail": "Internal server error"}
    assert writes == expected_writes  # the first write really ran before the failure
    assert snapshot(scoped_engine, session_id) == before  # a fresh session sees the original state
    assert remove(client, alice, session_id, ids[2]).status_code == 204  # and the session still works
