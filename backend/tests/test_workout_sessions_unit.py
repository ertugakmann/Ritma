"""Workout session lifecycle and read endpoints without a database.

The fake session answers each query by what it selects, so the endpoint code runs
unchanged. Real locking, snapshots, ordering and timestamps are covered by the PostgreSQL
tests in test_workout_sessions_db.py.
"""
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql.elements import ClauseElement

from app.api.deps import get_current_user
from app.api.routes.workout_sessions import local_date
from app.db.session import get_db
from app.main import create_app
from app.models import (
    Exercise, Programme, ProgrammeDay, ProgrammeExercise, User,
    WorkoutSession, WorkoutSessionExercise, WorkoutSet,
)

ORIGIN = {"Origin": "https://ritma.app"}
USER = User(id=7, email="person@example.com", password_hash="x", timezone="Europe/London")
STARTED = datetime(2026, 12, 9, 23, 30, tzinfo=UTC)
ENDED = datetime(2026, 12, 10, 0, 45, tzinfo=UTC)
NOT_FOUND = {"detail": "Workout session not found"}


def sql(statement) -> tuple[str, dict]:
    compiled = statement.compile(dialect=postgresql.dialect())
    return str(compiled), compiled.params


def stored_session(**overrides) -> WorkoutSession:
    values = {"id": 3, "user_id": USER.id, "status": "in_progress", "title": "Push day", "started_at": STARTED,
              "completed_at": None, "scheduled_date": date(2026, 12, 9), "programme_id": 5, "programme_day_id": 8,
              "exercises": [WorkoutSessionExercise(
                  id=11, position=0, exercise_id=None, name_snapshot="Bench press", completed=False,
                  target_sets=3, target_reps=8, target_weight=Decimal("62.5"),
                  sets=[WorkoutSet(set_number=1, reps=8, weight=Decimal("80"))])]}
    return WorkoutSession(**{**values, **overrides})


class FakeDb:
    """Answers by query shape. `found` is the (session, duration) row for detail/current/end."""

    def __init__(self, *, active_id=None, day_programme_id=None, programme=None, day=None, planned=(),
                 found=None, history=(), flush_error=None):
        self.active_id, self.day_programme_id, self.programme, self.day = active_id, day_programme_id, programme, day
        self.planned, self.found, self.history, self.flush_error = list(planned), found, list(history), flush_error
        self.statements: list = []
        self.calls: list[str] = []
        self.added: list = []
        self.flushed_values: list[dict] = []

    def _kind(self, statement) -> str:
        first = statement.column_descriptions[0]
        if first["entity"] is WorkoutSession and first["name"] == "id" and len(statement.column_descriptions) == 1:
            return "active"
        if first["name"] == "programme_id" and first["entity"] is ProgrammeDay:
            return "day_programme"
        if first["type"] is Programme:
            return "programme"
        if first["type"] is ProgrammeDay:
            return "day"
        return "other"

    def scalar(self, statement):
        self.statements.append(statement)
        return {"active": self.active_id, "day_programme": self.day_programme_id,
                "programme": self.programme, "day": self.day}.get(self._kind(statement))

    def scalars(self, statement):
        self.statements.append(statement)
        return SimpleNamespace(all=lambda: self.planned)

    def execute(self, statement):
        self.statements.append(statement)
        names = [d["name"] for d in statement.column_descriptions]
        if "exercise_count" in names:  # history
            return SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: self.history))
        row = self.found
        if row is None and self.added:  # the session this request created
            row = (self.added[0], 0)
        return SimpleNamespace(first=lambda: row)

    def add(self, obj) -> None:
        self.added.append(obj)

    def flush(self) -> None:
        self.calls.append("flush")
        if self.flush_error:
            raise self.flush_error
        for target in self.added + ([self.found[0]] if self.found else []):
            self.flushed_values.append({"started_at": target.started_at, "completed_at": target.completed_at,
                                        "status": target.status})
            if target.id is None:
                target.id = 99
            if isinstance(target.completed_at, ClauseElement):
                target.completed_at = ENDED
            for position, entry in enumerate(target.exercises):
                entry.id = entry.id or 200 + position

    def refresh(self, obj, attribute_names=None) -> None:
        self.calls.append(f"refresh:{','.join(attribute_names or [])}")
        if isinstance(obj.started_at, ClauseElement):
            obj.started_at = STARTED

    def commit(self) -> None:
        self.calls.append("commit")

    def rollback(self) -> None:
        self.calls.append("rollback")


def client_for(db: FakeDb | None = None, *, signed_in: bool = True) -> TestClient:
    app = create_app()
    if db is not None:
        app.dependency_overrides[get_db] = lambda: db
    if signed_in:
        app.dependency_overrides[get_current_user] = lambda: USER
    return TestClient(app, raise_server_exceptions=False)


def request(db, method: str, path: str, **kwargs):
    return client_for(db).request(method, path, headers=ORIGIN, **kwargs)


def integrity(sqlstate: str, constraint: str | None) -> IntegrityError:
    orig = Exception("SECRET-DB-DETAIL")
    orig.sqlstate = sqlstate
    orig.diag = SimpleNamespace(constraint_name=constraint)
    return IntegrityError("INSERT ...", {}, orig)


def active_programme_setup(status: str = "active") -> dict:
    programme = Programme(id=5, user_id=USER.id, name="PPL", status=status)
    day = ProgrammeDay(id=8, programme_id=5, day_of_week=0, name="Push day")
    planned = [
        ProgrammeExercise(id=60, exercise_id=1, exercise=Exercise(id=1, user_id=None, name="Bench press"),
                          target_sets=4, target_reps=6, target_weight=Decimal("80.00"), rest_seconds=120, position=0),
        ProgrammeExercise(id=61, exercise_id=2, exercise=Exercise(id=2, user_id=USER.id, name="Cable fly"),
                          target_sets=3, target_reps=12, target_weight=None, rest_seconds=None, position=1),
    ]
    return {"day_programme_id": 5, "programme": programme, "day": day, "planned": planned}


ENDPOINTS = [("POST", "/workout-sessions", {}), ("GET", "/workout-sessions/current", None),
             ("GET", "/workout-sessions", None), ("GET", "/workout-sessions/3", None),
             ("POST", "/workout-sessions/3/end", None), ("POST", "/workout-sessions/3/abandon", None)]


# --- auth, Origin, validation -------------------------------------------------------------------------------

@pytest.mark.parametrize(("method", "path", "body"), ENDPOINTS)
def test_every_endpoint_requires_a_session(method: str, path: str, body) -> None:
    response = client_for(signed_in=False).request(method, path, headers=ORIGIN, **({"json": body} if body is not None else {}))
    assert response.status_code == 401 and response.json() == {"detail": "Not authenticated"}


@pytest.mark.parametrize(("path", "body"), [("/workout-sessions", {}), ("/workout-sessions/3/end", None),
                                        ("/workout-sessions/3/abandon", None)])
def test_unsafe_endpoints_need_an_allowed_origin(path: str, body) -> None:
    db = FakeDb(found=(stored_session(), 60))
    response = client_for(db).post(path, headers={"Origin": "https://evil.example"}, **({"json": body} if body is not None else {}))
    assert response.status_code == 403 and db.statements == []


@pytest.mark.parametrize("session_id", ["0", "-1", "2147483648", "abc", "1.5"])
@pytest.mark.parametrize(("method", "suffix"), [("GET", ""), ("POST", "/end"), ("POST", "/abandon")])
def test_invalid_session_ids_are_422_before_any_database_access(session_id: str, method: str, suffix: str) -> None:
    db = FakeDb()
    assert request(db, method, f"/workout-sessions/{session_id}{suffix}").status_code == 422
    assert db.statements == []


@pytest.mark.parametrize("body", [{"programme_day_id": 0}, {"programme_day_id": True}, {"programme_day_id": "8"},
                                  {"programme_day_id": 2147483648}, {"title": "Mine"}, {"user_id": 1}, {"status": "completed"}])
def test_invalid_start_bodies_are_422_before_any_database_access(body: dict) -> None:
    db = FakeDb()
    assert request(db, "POST", "/workout-sessions", json=body).status_code == 422
    assert db.statements == [] and db.added == []


@pytest.mark.parametrize("query", [
    "limit=0", "limit=101", "limit=abc", "before_id=0&before_started_at=2026-12-09T10:00:00Z",
    "before_id=2147483648&before_started_at=2026-12-09T10:00:00Z",
    "before_id=5", "before_started_at=2026-12-09T10:00:00Z",  # one-sided cursors
    "before_id=5&before_started_at=2026-12-09T10:00:00",  # naive timestamp
])
def test_invalid_history_queries_are_422_before_any_database_access(query: str) -> None:
    db = FakeDb()
    assert request(db, "GET", f"/workout-sessions?{query}").status_code == 422
    assert db.statements == []


# --- detail, current, ownership ------------------------------------------------------------------------------

def test_detail_maps_the_model_and_never_leaks_the_owner() -> None:
    db = FakeDb(found=(stored_session(), 4500))
    response = request(db, "GET", "/workout-sessions/3")
    assert response.status_code == 200
    assert response.json() == {
        "id": 3, "status": "in_progress", "title": "Push day", "started_at": "2026-12-09T23:30:00Z",
        "completed_at": None, "local_date": "2026-12-09", "duration_seconds": 4500, "programme_id": 5,
        "programme_day_id": 8, "exercises": [{
            "id": 11, "position": 0, "exercise_id": None, "name": "Bench press", "completed": False,
            "target_sets": 3, "target_reps": 8, "target_weight": "62.50",
            "sets": [{"set_number": 1, "reps": 8, "weight": "80.00"}]}],
    }
    assert "user_id" not in response.text and "name_snapshot" not in response.text
    text, params = sql(db.statements[0])
    assert "workout_sessions.user_id = %(user_id_1)s" in text and params["user_id_1"] == USER.id
    assert "FOR UPDATE" not in text  # reads take no lock


@pytest.mark.parametrize(("method", "suffix"), [("GET", ""), ("POST", "/end"), ("POST", "/abandon")])
def test_missing_and_foreign_sessions_are_the_same_404(method: str, suffix: str) -> None:
    db = FakeDb(found=None)
    response = request(db, method, f"/workout-sessions/3{suffix}")
    assert response.status_code == 404 and response.json() == NOT_FOUND
    assert "commit" not in db.calls


def test_current_is_null_without_an_active_session() -> None:
    db = FakeDb(found=None)
    response = request(db, "GET", "/workout-sessions/current")
    assert response.status_code == 200 and response.text == "null"
    text, params = sql(db.statements[0])
    assert "workout_sessions.user_id = %(user_id_1)s" in text and params["user_id_1"] == USER.id
    assert "workout_sessions.status = %(status_1)s" in text and params["status_1"] == "in_progress"


def test_current_returns_the_active_session() -> None:
    response = request(FakeDb(found=(stored_session(), 125)), "GET", "/workout-sessions/current")
    assert response.json()["id"] == 3 and response.json()["duration_seconds"] == 125


# --- start --------------------------------------------------------------------------------------------------------

def test_manual_start_snapshots_nothing_and_dates_the_session_locally() -> None:
    db = FakeDb()
    response = request(db, "POST", "/workout-sessions", json={})
    assert response.status_code == 201
    [created] = db.added
    assert (created.user_id, created.status, created.programme_id, created.programme_day_id, created.title) == (
        USER.id, "in_progress", None, None, None)
    assert created.exercises == []
    # started_at was the database's clock_timestamp() at the INSERT, not a Python or now() value
    assert str(db.flushed_values[0]["started_at"].compile(dialect=postgresql.dialect())) == "clock_timestamp()"
    # 23:30 UTC on 9 Dec is 9 Dec in London (GMT in December)
    assert created.scheduled_date == date(2026, 12, 9) and response.json()["local_date"] == "2026-12-09"
    assert db.calls == ["flush", "refresh:started_at", "flush", "commit"]


def test_programme_start_copies_the_day_in_order() -> None:
    db = FakeDb(**active_programme_setup())
    response = request(db, "POST", "/workout-sessions", json={"programme_day_id": 8})
    assert response.status_code == 201
    [created] = db.added
    assert (created.programme_id, created.programme_day_id, created.title) == (5, 8, "Push day")
    assert [(e.position, e.exercise_id, e.name_snapshot, e.completed, e.target_sets, e.target_reps, e.target_weight)
            for e in created.exercises] == [
        (0, 1, "Bench press", False, 4, 6, Decimal("80.00")),
        (1, 2, "Cable fly", False, 3, 12, None),
    ]
    assert all(e.sets == [] for e in created.exercises)  # no sets are created at the start


def test_programme_start_locks_only_the_programme_for_share_after_an_owner_scoped_lookup() -> None:
    db = FakeDb(**active_programme_setup())
    request(db, "POST", "/workout-sessions", json={"programme_day_id": 8})
    texts = [sql(s) for s in db.statements]
    lookup = next(t for t in texts if "programme_days.programme_id" in t[0].split("FROM")[0])
    assert "programmes.user_id = %(user_id_1)s" in lookup[0] and lookup[1]["user_id_1"] == USER.id
    assert "FOR " not in lookup[0]  # the lookup itself takes no lock
    locks = [t for t, _ in texts if "FOR " in t]
    assert locks == [next(t for t, _ in texts if t.endswith("FOR SHARE OF programmes"))]


@pytest.mark.parametrize("programme_status", ["draft", "archived"])
def test_only_an_active_programme_can_start_a_session(programme_status: str) -> None:
    db = FakeDb(**active_programme_setup(programme_status))
    response = request(db, "POST", "/workout-sessions", json={"programme_day_id": 8})
    assert response.status_code == 409
    assert response.json() == {"detail": "Only an active programme can be used to start a session."}
    assert db.added == [] and "commit" not in db.calls


@pytest.mark.parametrize("missing", ["day_programme_id", "programme", "day"])
def test_unknown_foreign_or_vanished_day_is_one_422(missing: str) -> None:
    setup = active_programme_setup()
    setup[missing] = None
    response = request(FakeDb(**setup), "POST", "/workout-sessions", json={"programme_day_id": 8})
    assert response.status_code == 422
    assert response.json() == {"detail": [{"loc": ["body", "programme_day_id"], "msg": "Unknown programme day",
                                           "type": "value_error"}]}


def test_an_already_active_session_is_409_before_anything_else() -> None:
    db = FakeDb(active_id=12, **active_programme_setup())
    response = request(db, "POST", "/workout-sessions", json={"programme_day_id": 8})
    assert response.status_code == 409 and response.json() == {"detail": "A workout session is already active."}
    assert len(db.statements) == 1 and db.added == []


def test_a_simultaneous_start_caught_by_the_unique_index_is_the_same_409() -> None:
    db = FakeDb(flush_error=integrity("23505", "uq_workout_sessions_one_active_per_user"))
    response = request(db, "POST", "/workout-sessions", json={})
    assert response.status_code == 409 and response.json() == {"detail": "A workout session is already active."}
    assert db.calls == ["flush", "rollback"]


@pytest.mark.parametrize(("sqlstate", "constraint"), [
    ("23505", "uq_programmes_one_active_per_user"), ("23503", "uq_workout_sessions_one_active_per_user"),
    ("23514", "ck_workout_sessions_status"), ("23505", None),
])
def test_other_integrity_errors_are_a_generic_500(sqlstate: str, constraint) -> None:
    db = FakeDb(flush_error=integrity(sqlstate, constraint))
    response = request(db, "POST", "/workout-sessions", json={})
    assert response.status_code == 500 and response.json() == {"detail": "Internal server error"}
    assert db.calls == ["flush", "rollback"] and "SECRET-DB-DETAIL" not in response.text


# --- end ----------------------------------------------------------------------------------------------------------

def test_end_completes_with_the_database_clock_under_a_row_lock() -> None:
    session = stored_session()
    db = FakeDb(found=(session, 4500))
    response = request(db, "POST", "/workout-sessions/3/end")
    assert response.status_code == 200 and response.json()["status"] == "completed"
    text = sql(db.statements[0])[0]
    assert text.endswith("FOR UPDATE OF workout_sessions")
    assert "workout_sessions.user_id = %(user_id_1)s" in text
    flushed = db.flushed_values[0]["completed_at"]
    assert str(flushed.compile(dialect=postgresql.dialect())) == "greatest(clock_timestamp(), workout_sessions.started_at)"
    assert [e.completed for e in session.exercises] == [False]  # entries are not completed for the user
    assert [len(e.sets) for e in session.exercises] == [1]  # and sets are untouched
    assert db.calls == ["flush", "commit"]


def test_ending_a_completed_session_returns_it_unchanged() -> None:
    session = stored_session(status="completed", completed_at=ENDED)
    db = FakeDb(found=(session, 4500))
    response = request(db, "POST", "/workout-sessions/3/end")
    assert response.status_code == 200
    assert (response.json()["completed_at"], response.json()["duration_seconds"]) == ("2026-12-10T00:45:00Z", 4500)
    assert session.completed_at == ENDED and db.calls == []  # no write at all


def test_an_abandoned_session_cannot_be_ended() -> None:
    db = FakeDb(found=(stored_session(status="abandoned"), 0))
    response = request(db, "POST", "/workout-sessions/3/end")
    assert response.status_code == 409 and response.json() == {"detail": "An abandoned session cannot be ended."}
    assert db.calls == []


# --- history --------------------------------------------------------------------------------------------------------

def history_row(session_id: int, started: datetime) -> dict:
    return {"id": session_id, "status": "completed", "title": None, "local_date": date(2026, 12, 9),
            "started_at": started, "completed_at": started, "duration_seconds": 0,
            "exercise_count": 2, "completed_exercise_count": 1, "set_count": 5}


def test_history_query_is_owner_scoped_ordered_and_fetches_one_extra_row() -> None:
    db = FakeDb()
    response = request(db, "GET", "/workout-sessions")
    assert response.status_code == 200 and response.json() == {"items": [], "next_before_started_at": None, "next_before_id": None}
    text, params = sql(db.statements[0])
    assert "workout_sessions.user_id = %(user_id_1)s" in text and params["user_id_1"] == USER.id
    assert "ORDER BY workout_sessions.started_at DESC, workout_sessions.id DESC" in text
    assert 21 in params.values()  # default limit 20, plus one to see whether a next page exists
    assert "(workout_sessions.started_at, workout_sessions.id) <" not in text


def test_history_cursor_is_a_row_comparison() -> None:
    db = FakeDb()
    request(db, "GET", "/workout-sessions?limit=5&before_started_at=2026-12-09T10:00:00Z&before_id=40")
    text, params = sql(db.statements[0])
    assert "(workout_sessions.started_at, workout_sessions.id) < (" in text
    assert 40 in params.values() and 6 in params.values()


def test_next_cursor_comes_from_the_last_returned_item_not_the_extra_row() -> None:
    same = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
    rows = [history_row(9, same), history_row(8, same), history_row(7, same)]  # equal times, ids descending
    response = request(FakeDb(history=rows), "GET", "/workout-sessions?limit=2")
    body = response.json()
    assert [item["id"] for item in body["items"]] == [9, 8]
    assert (body["next_before_started_at"], body["next_before_id"]) == ("2026-12-09T10:00:00Z", 8)


def test_last_page_has_no_cursor() -> None:
    rows = [history_row(9, STARTED), history_row(8, STARTED)]
    body = request(FakeDb(history=rows), "GET", "/workout-sessions?limit=2").json()
    assert len(body["items"]) == 2 and (body["next_before_started_at"], body["next_before_id"]) == (None, None)


def test_history_counts_are_returned_as_computed() -> None:
    item = request(FakeDb(history=[history_row(9, STARTED)]), "GET", "/workout-sessions").json()["items"][0]
    assert (item["exercise_count"], item["completed_exercise_count"], item["set_count"]) == (2, 1, 5)
    assert "exercises" not in item


# --- local date -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("instant", "timezone", "expected"), [
    ("2026-12-31T23:30:00+00:00", "UTC", "2026-12-31"),
    ("2026-12-31T23:30:00+00:00", "Europe/London", "2026-12-31"),  # GMT
    ("2026-12-31T23:30:00+00:00", "Pacific/Auckland", "2027-01-01"),  # NZDT, +13
    ("2026-12-31T23:30:00+00:00", "America/Los_Angeles", "2026-12-31"),  # PST, -8
    ("2026-03-28T23:30:00+00:00", "Europe/London", "2026-03-28"),  # still GMT
    ("2026-03-29T23:30:00+00:00", "Europe/London", "2026-03-30"),  # BST since 29 March, +1
    ("2026-10-24T23:30:00+00:00", "Europe/London", "2026-10-25"),  # BST until 25 October
    ("2026-10-25T23:30:00+00:00", "Europe/London", "2026-10-25"),  # GMT again
    ("2026-03-08T07:30:00+00:00", "America/Los_Angeles", "2026-03-07"),  # PST, before the switch
    ("2026-03-09T06:30:00+00:00", "America/Los_Angeles", "2026-03-08"),  # PDT, -7
])
def test_local_date_follows_the_users_timezone_and_dst(instant: str, timezone: str, expected: str) -> None:
    assert local_date(datetime.fromisoformat(instant), timezone) == date.fromisoformat(expected)
