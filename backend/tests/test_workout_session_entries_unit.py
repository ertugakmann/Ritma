"""Entry and set endpoints of an active workout session, without a database.

The fake session answers each query by what it selects and imitates the database on flush
(ids for new rows), so the endpoint code - including set reconciliation and position
renumbering - runs unchanged. Real locking and cascades are covered by the PostgreSQL tests.
"""
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError

from app.models import Exercise, WorkoutSession, WorkoutSessionExercise, WorkoutSet
from tests.test_workout_sessions_unit import ORIGIN, USER, client_for, sql

STARTED = datetime(2026, 12, 9, 18, 0, tzinfo=UTC)
SESSION_NOT_FOUND = {"detail": "Workout session not found"}
ENTRY_NOT_FOUND = {"detail": "Session exercise not found"}
ENDED = {"detail": "This workout session has ended."}
UNKNOWN_EXERCISE = {"detail": [{"loc": ["body", "exercise_id"], "msg": "Unknown exercise", "type": "value_error"}]}


def active_session(status: str = "in_progress") -> WorkoutSession:
    return WorkoutSession(id=3, user_id=USER.id, status=status, started_at=STARTED, scheduled_date=date(2026, 12, 9))


def logged(number: int, reps: int, weight: str | None, set_id: int) -> WorkoutSet:
    return WorkoutSet(id=set_id, set_number=number, reps=reps, weight=None if weight is None else Decimal(weight))


def entry(**overrides) -> WorkoutSessionExercise:
    values = {"id": 11, "workout_session_id": 3, "position": 1, "exercise_id": 7, "name_snapshot": "Bench press",
              "completed": True, "target_sets": 3, "target_reps": 8, "target_weight": Decimal("62.50"),
              "sets": [logged(1, 8, "60.00", 101), logged(2, 8, "60.00", 102), logged(3, 6, "62.50", 103)]}
    return WorkoutSessionExercise(**{**values, **overrides})


class EntriesDb:
    def __init__(self, *, session=None, exercise=None, entry=None, counts=(0, None), others=(), flush_error=None):
        self.session, self.exercise, self.entry = session, exercise, entry
        self.counts, self.others, self.flush_error = counts, list(others), flush_error
        self.statements: list = []
        self.calls: list[str] = []
        self.added: list = []
        self.deleted: list = []

    def scalar(self, statement):
        self.statements.append(statement)
        kind = statement.column_descriptions[0]["type"]
        if kind is WorkoutSession:
            return self.session
        if kind is Exercise:
            return self.exercise
        if statement.get_execution_options().get("populate_existing"):  # the re-read for the response
            return self.entry or (self.added[0] if self.added else None)
        return self.entry

    def execute(self, statement):
        self.statements.append(statement)
        return SimpleNamespace(one=lambda: self.counts)

    def scalars(self, statement):
        self.statements.append(statement)
        return SimpleNamespace(all=lambda: self.others)

    def add(self, obj) -> None:
        self.added.append(obj)

    def delete(self, obj) -> None:
        self.deleted.append(obj)

    def flush(self) -> None:
        self.calls.append("flush")
        if self.flush_error:
            raise self.flush_error
        for target in self.added + ([self.entry] if self.entry else []):
            target.id = target.id or 500
            for n, logged_set in enumerate(target.sets):
                logged_set.id = logged_set.id or 900 + n

    def commit(self) -> None:
        self.calls.append("commit")

    def rollback(self) -> None:
        self.calls.append("rollback")


def call(db, method: str, path: str, body=None, *, headers=ORIGIN, signed_in: bool = True):
    return client_for(db, signed_in=signed_in).request(method, path, headers=headers, **({"json": body} if body is not None else {}))


MUTATIONS = [
    ("POST", "/workout-sessions/3/exercises", {"exercise_id": 7}),
    ("PATCH", "/workout-sessions/3/exercises/11", {"completed": True}),
    ("PUT", "/workout-sessions/3/exercises/11/sets", {"sets": [{"reps": 5}]}),
    ("DELETE", "/workout-sessions/3/exercises/11", None),
]


def ready_db(**overrides) -> EntriesDb:
    values = {"session": active_session(), "exercise": Exercise(id=7, user_id=None, name="Bench press"),
              "entry": entry(), "counts": (2, 1), "others": []}
    return EntriesDb(**{**values, **overrides})


# --- shared behaviour -----------------------------------------------------------------------------------------

@pytest.mark.parametrize(("method", "path", "body"), MUTATIONS)
def test_every_mutation_requires_a_session_and_an_allowed_origin(method: str, path: str, body) -> None:
    assert call(None, method, path, body, signed_in=False).status_code == 401
    db = ready_db()
    assert call(db, method, path, body, headers={"Origin": "https://evil.example"}).status_code == 403
    assert db.statements == []


@pytest.mark.parametrize(("method", "path", "body"), MUTATIONS)
def test_every_mutation_locks_the_owned_session_first(method: str, path: str, body) -> None:
    db = ready_db()
    call(db, method, path, body)
    text, params = sql(db.statements[0])
    assert text.endswith("FOR UPDATE OF workout_sessions")  # the same lock End takes
    assert "workout_sessions.id = %(id_1)s" in text and params["id_1"] == 3
    assert "workout_sessions.user_id = %(user_id_1)s" in text and params["user_id_1"] == USER.id


@pytest.mark.parametrize(("method", "path", "body"), MUTATIONS)
def test_missing_and_foreign_sessions_are_the_same_404(method: str, path: str, body) -> None:
    db = ready_db(session=None)
    response = call(db, method, path, body)
    assert response.status_code == 404 and response.json() == SESSION_NOT_FOUND
    assert len(db.statements) == 1 and db.calls == []


@pytest.mark.parametrize("session_status", ["completed", "abandoned"])
@pytest.mark.parametrize(("method", "path", "body"), MUTATIONS)
def test_ended_sessions_cannot_be_changed_and_the_status_is_read_under_the_lock(
    method: str, path: str, body, session_status: str
) -> None:
    db = ready_db(session=active_session(session_status))
    before = (db.entry.completed, [(s.set_number, s.reps, s.weight) for s in db.entry.sets])
    response = call(db, method, path, body)
    assert response.status_code == 409 and response.json() == ENDED
    # The only statement is the locked load: the status was read from the locked row, and
    # nothing else was even queried.
    assert len(db.statements) == 1 and sql(db.statements[0])[0].endswith("FOR UPDATE OF workout_sessions")
    assert db.calls == [] and db.added == [] and db.deleted == []
    assert (db.entry.completed, [(s.set_number, s.reps, s.weight) for s in db.entry.sets]) == before


@pytest.mark.parametrize("path", ["/workout-sessions/0/exercises", "/workout-sessions/abc/exercises",
                                  "/workout-sessions/2147483648/exercises"])
def test_invalid_session_ids_are_422_before_any_database_access(path: str) -> None:
    db = ready_db()
    assert call(db, "POST", path, {"exercise_id": 7}).status_code == 422 and db.statements == []


@pytest.mark.parametrize("entry_id", ["0", "-1", "2147483648", "x"])
@pytest.mark.parametrize(("method", "suffix", "body"), [("PATCH", "", {"completed": True}), ("PUT", "/sets", {"sets": []}),
                                                         ("DELETE", "", None)])
def test_invalid_entry_ids_are_422_before_any_database_access(entry_id: str, method: str, suffix: str, body) -> None:
    db = ready_db()
    assert call(db, method, f"/workout-sessions/3/exercises/{entry_id}{suffix}", body).status_code == 422
    assert db.statements == []


@pytest.mark.parametrize(("method", "suffix", "body"), [("PATCH", "", {"completed": True}), ("PUT", "/sets", {"sets": []}),
                                                         ("DELETE", "", None)])
def test_an_entry_of_another_session_is_404(method: str, suffix: str, body) -> None:
    db = ready_db(entry=None)  # the entry lookup is scoped to the locked session
    response = call(db, method, f"/workout-sessions/3/exercises/11{suffix}", body)
    assert response.status_code == 404 and response.json() == ENTRY_NOT_FOUND
    text, params = sql(db.statements[1])
    assert "workout_session_exercises.workout_session_id = %(workout_session_id_1)s" in text
    assert params["workout_session_id_1"] == 3 and db.calls == []


@pytest.mark.parametrize(("method", "path", "body"), MUTATIONS)
def test_unexpected_integrity_errors_are_not_reported_as_conflicts(method: str, path: str, body) -> None:
    error = IntegrityError("...", {}, Exception("SECRET-DB-DETAIL"))
    response = call(ready_db(flush_error=error), method, path, body)
    assert response.status_code == 500 and response.json() == {"detail": "Internal server error"}
    assert "SECRET-DB-DETAIL" not in response.text


# --- add ----------------------------------------------------------------------------------------------------------

def test_add_appends_a_snapshot_of_the_exercise() -> None:
    db = ready_db(entry=None, exercise=Exercise(id=7, user_id=None, name="Back squat"), counts=(2, 1))
    response = call(db, "POST", "/workout-sessions/3/exercises", {"exercise_id": 7})
    assert response.status_code == 201
    assert response.json() == {"id": 500, "position": 2, "exercise_id": 7, "name": "Back squat", "completed": False,
                               "target_sets": None, "target_reps": None, "target_weight": None, "sets": []}
    assert db.calls == ["flush", "commit"]


def test_add_to_an_empty_session_starts_at_position_zero() -> None:
    db = ready_db(entry=None, counts=(0, None))
    assert call(db, "POST", "/workout-sessions/3/exercises", {"exercise_id": 7}).json()["position"] == 0


def test_add_accepts_the_users_own_exercise_and_duplicates() -> None:
    db = ready_db(entry=None, exercise=Exercise(id=8, user_id=USER.id, name="My row"), counts=(3, 2))
    response = call(db, "POST", "/workout-sessions/3/exercises", {"exercise_id": 8})
    assert response.status_code == 201 and response.json()["name"] == "My row" and response.json()["position"] == 3


def test_add_looks_up_the_exercise_scoped_and_key_share_locked() -> None:
    db = ready_db(entry=None)
    call(db, "POST", "/workout-sessions/3/exercises", {"exercise_id": 7})
    text, params = sql(db.statements[1])
    assert "exercises.user_id IS NULL OR exercises.user_id = %(user_id_1)s" in text and params["user_id_1"] == USER.id
    assert text.endswith("FOR KEY SHARE OF exercises")


def test_add_rejects_a_missing_or_foreign_exercise_identically() -> None:
    db = ready_db(entry=None, exercise=None)  # the scoped lookup found nothing
    response = call(db, "POST", "/workout-sessions/3/exercises", {"exercise_id": 7})
    assert response.status_code == 422 and response.json() == UNKNOWN_EXERCISE
    assert db.added == [] and db.calls == []


def test_add_refuses_the_fifty_first_entry() -> None:
    db = ready_db(entry=None, counts=(50, 49))
    response = call(db, "POST", "/workout-sessions/3/exercises", {"exercise_id": 7})
    assert response.status_code == 409
    assert response.json() == {"detail": "A workout session can hold at most 50 exercises."}
    assert db.added == [] and db.calls == []


def test_the_forty_ninth_entry_can_still_be_followed_by_one_more() -> None:
    db = ready_db(entry=None, counts=(49, 48))
    assert call(db, "POST", "/workout-sessions/3/exercises", {"exercise_id": 7}).json()["position"] == 49


@pytest.mark.parametrize("body", [{}, {"exercise_id": 0}, {"exercise_id": True}, {"exercise_id": "7"},
                                  {"exercise_id": 7, "name": "Mine"}, {"exercise_id": 7, "position": 0}])
def test_add_rejects_invalid_bodies_before_any_database_access(body: dict) -> None:
    db = ready_db()
    assert call(db, "POST", "/workout-sessions/3/exercises", body).status_code == 422 and db.statements == []


# --- completion ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value", [True, False, True])
def test_completion_changes_only_the_flag(value: bool) -> None:
    target = entry(completed=not value)
    db = ready_db(entry=target)
    response = call(db, "PATCH", "/workout-sessions/3/exercises/11", {"completed": value})
    assert response.status_code == 200
    body = response.json()
    assert body["completed"] is value
    assert (body["name"], body["position"], body["target_sets"], body["target_reps"], body["target_weight"]) == (
        "Bench press", 1, 3, 8, "62.50")
    assert [(s["set_number"], s["reps"], s["weight"]) for s in body["sets"]] == [(1, 8, "60.00"), (2, 8, "60.00"), (3, 6, "62.50")]


def test_repeating_the_same_completion_is_harmless() -> None:
    db = ready_db(entry=entry(completed=True))
    assert call(db, "PATCH", "/workout-sessions/3/exercises/11", {"completed": True}).json()["completed"] is True


@pytest.mark.parametrize("body", [{}, {"completed": "true"}, {"completed": 1}, {"completed": True, "name": "x"}])
def test_completion_rejects_invalid_bodies_before_any_database_access(body: dict) -> None:
    db = ready_db()
    assert call(db, "PATCH", "/workout-sessions/3/exercises/11", body).status_code == 422 and db.statements == []


# --- set replacement ---------------------------------------------------------------------------------------------

def replace(target: WorkoutSessionExercise, sets: list[dict]):
    db = ready_db(entry=target)
    return db, call(db, "PUT", "/workout-sessions/3/exercises/11/sets", {"sets": sets})


def test_three_sets_become_two_by_update_and_delete() -> None:
    target = entry()
    db, response = replace(target, [{"reps": 10, "weight": "50"}, {"reps": 9, "weight": None}])
    assert response.status_code == 200
    assert [(s.id, s.set_number, s.reps, s.weight) for s in target.sets] == [(101, 1, 10, Decimal("50")), (102, 2, 9, None)]
    assert [(s["set_number"], s["reps"], s["weight"]) for s in response.json()["sets"]] == [(1, 10, "50.00"), (2, 9, None)]


def test_two_sets_become_four_by_update_and_insert() -> None:
    target = entry(sets=[logged(1, 5, "100.00", 101), logged(2, 5, "100.00", 102)])
    _, response = replace(target, [{"reps": 5, "weight": "100"}, {"reps": 5, "weight": "100"},
                                   {"reps": 4, "weight": "102.5"}, {"reps": 3, "weight": "102.5"}])
    assert [s.id for s in target.sets][:2] == [101, 102]  # existing rows kept, two inserted
    assert [(s["set_number"], s["reps"], s["weight"]) for s in response.json()["sets"]] == [
        (1, 5, "100.00"), (2, 5, "100.00"), (3, 4, "102.50"), (4, 3, "102.50")]


def test_same_count_replacement_updates_in_place() -> None:
    target = entry()
    replace(target, [{"reps": 1, "weight": "1"}, {"reps": 2, "weight": "2"}, {"reps": 3, "weight": "3"}])
    assert [(s.id, s.set_number, s.reps) for s in target.sets] == [(101, 1, 1), (102, 2, 2), (103, 3, 3)]


def test_an_empty_list_removes_every_set() -> None:
    target = entry()
    _, response = replace(target, [])
    assert target.sets == [] and response.json()["sets"] == []


def test_set_numbers_are_always_one_to_n_even_after_gaps() -> None:
    target = entry(sets=[logged(2, 5, None, 102), logged(5, 5, None, 105)])  # e.g. written outside the API
    replace(target, [{"reps": 1}, {"reps": 2}, {"reps": 3}])
    assert sorted(s.set_number for s in target.sets) == [1, 2, 3]
    assert len({s.set_number for s in target.sets}) == len(target.sets)  # no duplicate numbers
    assert {s.id for s in target.sets if s.id is not None} >= {102}  # number 2 was updated in place


def test_replacement_keeps_completion_name_targets_and_position() -> None:
    target = entry(completed=True)
    _, response = replace(target, [{"reps": 0}])
    body = response.json()
    assert (body["completed"], body["name"], body["position"], body["target_sets"], body["target_weight"]) == (
        True, "Bench press", 1, 3, "62.50")


@pytest.mark.parametrize("reps", [0, 100])
def test_reps_boundaries(reps: int) -> None:
    assert replace(entry(), [{"reps": reps}])[1].json()["sets"][0]["reps"] == reps


@pytest.mark.parametrize("sets", [[{"reps": 101}], [{"reps": -1}], [{"reps": 5, "weight": "1.005"}],
                                  [{"reps": 5, "set_number": 1}], [{"reps": 5}] * 21, None])
def test_invalid_set_lists_are_rejected_before_any_change(sets) -> None:
    target = entry()
    db = ready_db(entry=target)
    body = {"sets": sets} if sets is not None else {"sets": [], "completed": True}
    assert call(db, "PUT", "/workout-sessions/3/exercises/11/sets", body).status_code == 422
    assert db.statements == [] and [s.id for s in target.sets] == [101, 102, 103]


# --- delete ------------------------------------------------------------------------------------------------------

def test_delete_removes_the_entry_and_renumbers_the_rest() -> None:
    target = entry(position=1)
    others = [entry(id=10, position=0, sets=[]), entry(id=12, position=2, sets=[logged(1, 5, "20.00", 301)]),
              entry(id=13, position=3, sets=[])]
    db = ready_db(entry=target, others=others)
    response = call(db, "DELETE", "/workout-sessions/3/exercises/11")
    assert response.status_code == 204 and response.content == b""
    assert db.deleted == [target]
    assert [(e.id, e.position) for e in others] == [(10, 0), (12, 1), (13, 2)]
    assert [(s.set_number, s.weight) for s in others[1].sets] == [(1, Decimal("20.00"))]  # untouched
    assert db.calls == ["flush", "commit"]
    order = sql(db.statements[-1])[0]
    assert "workout_session_exercises.id != " in order
    assert "ORDER BY workout_session_exercises.position, workout_session_exercises.id" in order
