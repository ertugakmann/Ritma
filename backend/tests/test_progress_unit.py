"""Progress endpoints without a database.

The fake session returns canned rows, so this covers validation, authentication, 404s, response
shapes, date-range rules and how rows become records, and compiles the real SQL for PostgreSQL.
Ranking, tie-breaking and the SQL's agreement with app.analytics are checked against real
PostgreSQL in test_progress_db.py.
"""
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.api.deps import get_current_user
from app.api.routes import progress
from app.db.session import get_db
from app.main import create_app
from app.models import Exercise, User

ORIGIN = {"Origin": "https://ritma.app"}
USER = User(id=7, email="person@example.com", password_hash="x", timezone="Europe/London")
SQUAT = Exercise(id=3, user_id=None, name="Back squat")
NOT_FOUND = {"detail": "Exercise not found"}
TODAY = date(2026, 12, 10)
real_today = progress._today  # the fixture below replaces it for every test


class FakeDb:
    def __init__(self, *, exercise: Exercise | None = SQUAT, rows=()) -> None:
        self.exercise, self.rows, self.statements = exercise, list(rows), []

    def scalar(self, statement):
        self.statements.append(statement)
        return self.exercise

    def execute(self, statement):
        self.statements.append(statement)
        return SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: self.rows))


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(progress, "_today", lambda user: TODAY)


def get(db: FakeDb | None, path: str, *, signed_in: bool = True):
    app = create_app()
    if db is not None:
        app.dependency_overrides[get_db] = lambda: db
    if signed_in:
        app.dependency_overrides[get_current_user] = lambda: USER
    return TestClient(app, raise_server_exceptions=False).get(path, headers=ORIGIN)


def row(**overrides) -> dict:
    """A winning row of the personal-records query."""
    values = {"gkey": "e3", "exercise_id": 3, "name": "Back squat", "session_id": 1,
              "started_at": datetime(2026, 12, 1, 12, tzinfo=UTC), "local_date": date(2026, 12, 1), "entry_id": 1,
              "set_number": 1, "reps": 5, "weight": Decimal("100.00"), "weighted": True, "estimate": Decimal("116.67"),
              "rn_latest": 2, "rn_weight": 2, "rn_reps": 2, "rn_estimate": 2, "group_order": 1}
    return {**values, **overrides}


# --- authentication and validation ---------------------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/progress/personal-records", "/progress/exercises/3"])
def test_endpoints_require_a_session(path: str) -> None:
    db = FakeDb()
    response = get(db, path, signed_in=False)
    assert response.status_code == 401 and response.json() == {"detail": "Not authenticated"}
    assert db.statements == []


@pytest.mark.parametrize("path", [
    "/progress/personal-records?limit=0", "/progress/personal-records?limit=101", "/progress/personal-records?limit=x",
    "/progress/personal-records?exercise_id=0", "/progress/personal-records?exercise_id=-1",
    "/progress/personal-records?exercise_id=2147483648", "/progress/personal-records?exercise_id=abc",
    "/progress/exercises/0", "/progress/exercises/-1", "/progress/exercises/2147483648", "/progress/exercises/abc",
    "/progress/exercises/3?from=2026-12-11&to=2026-12-10",   # from after to
    "/progress/exercises/3?from=2025-12-09&to=2026-12-10",   # 367 days
    "/progress/exercises/3?from=2026-12-11",                 # from after the default `to` (today)
    "/progress/exercises/3?from=x", "/progress/exercises/3?to=2026-02-30", "/progress/exercises/3?from=2026-12-01T10:00:00+01:00",
])
def test_invalid_requests_are_422_before_any_row_is_read(path: str) -> None:
    db = FakeDb()
    response = get(db, path)
    assert response.status_code == 422, path
    assert not any("workout_sets" in str(s) for s in db.statements)


@pytest.mark.parametrize("path", ["/progress/personal-records?exercise_id=3", "/progress/exercises/3"])
def test_a_missing_or_foreign_exercise_is_the_same_404(path: str) -> None:
    db = FakeDb(exercise=None)
    response = get(db, path)
    assert (response.status_code, response.json()) == (404, NOT_FOUND)
    assert len(db.statements) == 1  # only the visibility lookup; no history query ran


# --- date range ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("query", "start", "end"), [
    ("", date(2026, 6, 14), TODAY),                                   # 180 days, both ends included
    ("?to=2026-03-01", date(2025, 9, 3), date(2026, 3, 1)),
    ("?from=2026-01-01", date(2026, 1, 1), TODAY),
    ("?from=2026-12-10&to=2026-12-10", TODAY, TODAY),                 # a single day
    ("?from=2025-12-10&to=2026-12-10", date(2025, 12, 10), TODAY),   # 366 days inclusive
])
def test_range_defaults_and_limits(query: str, start: date, end: date) -> None:
    body = get(FakeDb(), f"/progress/exercises/3{query}").json()
    assert (body["from"], body["to"]) == (start.isoformat(), end.isoformat())
    assert (end - start).days + 1 <= 366


def test_today_is_taken_in_the_users_timezone() -> None:
    kiritimati = real_today(User(id=1, email="a", password_hash="x", timezone="Pacific/Kiritimati"))  # UTC+14
    midway = real_today(User(id=1, email="a", password_hash="x", timezone="Pacific/Midway"))  # UTC-11
    assert (kiritimati - midway).days in (0, 1, 2)  # same instant, up to two calendar dates apart
    assert real_today(User(id=1, email="a", password_hash="x", timezone="UTC")) in (
        datetime.now(UTC).date(), (datetime.now(UTC) - timedelta(seconds=5)).date())


# --- personal records: rows -> response -----------------------------------------------------------------------------

def test_records_are_assembled_from_the_winning_rows() -> None:
    rows = [
        row(rn_latest=1, rn_weight=1, rn_reps=2, rn_estimate=2, weight=Decimal("102.5"), reps=1, estimate=Decimal("102.50"),
            local_date=date(2026, 12, 8)),                                        # heaviest and latest
        row(rn_weight=2, rn_reps=1, rn_estimate=1, reps=13, weight=Decimal("50"), estimate=None),  # best reps at weight
        row(rn_weight=2, rn_reps=2, rn_estimate=1, reps=5, weight=Decimal("100")),                 # best estimate
        row(rn_weight=2, rn_reps=1, weighted=False, weight=None, reps=25, estimate=None),          # unweighted best reps
    ]
    # The estimate row above (rn_estimate=1) is the third; the second has no estimate (13 reps).
    rows[1]["rn_estimate"] = 2
    body = get(FakeDb(rows=rows), "/progress/personal-records").json()
    assert body == {"items": [{
        "exercise_id": 3, "exercise_name": "Back squat",
        "heaviest_weight": {"weight": "102.50", "reps": 1, "date": "2026-12-08"},
        "best_reps_at_weight": {"weight": "50.00", "reps": 13, "date": "2026-12-01"},
        "bodyweight_best_reps": {"reps": 25, "date": "2026-12-01"},
        "estimated_1rm": {"value": "116.67", "source_weight": "100.00", "source_reps": 5, "date": "2026-12-01", "estimated": True},
    }]}


@pytest.mark.parametrize(("reps", "weight", "value", "estimated"), [
    (1, "140", "140.00", False),     # a single is the lift itself
    (2, "100", "106.67", True),      # Epley
    (12, "60", "84.00", True),
])
def test_a_single_rep_is_labelled_actual_and_two_to_twelve_estimated(reps: int, weight: str, value: str, estimated: bool) -> None:
    rows = [row(rn_latest=1, rn_weight=1, rn_reps=1, rn_estimate=1, reps=reps, weight=Decimal(weight))]
    estimate = get(FakeDb(rows=rows), "/progress/personal-records").json()["items"][0]["estimated_1rm"]
    assert estimate["value"] == value and estimate["estimated"] is estimated and estimate["source_reps"] == reps


def test_group_order_and_orphan_groups_are_kept_and_have_a_null_exercise_id() -> None:
    rows = [
        row(rn_latest=1, rn_weight=1, rn_reps=1, rn_estimate=1, group_order=1),
        row(gkey="nhack squat", exercise_id=None, name="Hack Squat", rn_latest=1, rn_weight=1, rn_reps=1, rn_estimate=1, group_order=2),
    ]
    items = get(FakeDb(rows=rows), "/progress/personal-records").json()["items"]
    assert [(i["exercise_id"], i["exercise_name"]) for i in items] == [(3, "Back squat"), (None, "Hack Squat")]
    assert all("user_id" not in i for i in items)


def test_no_rows_is_an_empty_list() -> None:
    assert get(FakeDb(), "/progress/personal-records").json() == {"items": []}


# --- exercise progress: rows -> response ----------------------------------------------------------------------------

def test_points_are_shaped_with_two_decimal_strings_and_aliased_dates() -> None:
    rows = [
        {"session_id": 11, "started_at": datetime(2026, 12, 1, 9, tzinfo=UTC), "local_date": date(2026, 12, 1),
         "top_weight": Decimal("90.5"), "best_reps": 12, "total_sets": 3, "volume": Decimal("911.5"),
         "estimate_weight": Decimal("80"), "estimate_reps": 8},
        {"session_id": 12, "started_at": datetime(2026, 12, 2, 9, tzinfo=UTC), "local_date": date(2026, 12, 2),
         "top_weight": None, "best_reps": 10, "total_sets": 1, "volume": None, "estimate_weight": None, "estimate_reps": None},
    ]
    body = get(FakeDb(rows=rows), "/progress/exercises/3?from=2026-12-01&to=2026-12-31").json()
    assert body == {"exercise_id": 3, "exercise_name": "Back squat", "from": "2026-12-01", "to": "2026-12-31", "points": [
        {"date": "2026-12-01", "session_id": 11, "top_weight": "90.50", "best_reps": 12, "total_sets": 3, "volume_kg": "911.50",
         "estimated_1rm": {"value": "101.33", "source_weight": "80.00", "source_reps": 8, "date": "2026-12-01", "estimated": True}},
        {"date": "2026-12-02", "session_id": 12, "top_weight": None, "best_reps": 10, "total_sets": 1, "volume_kg": None,
         "estimated_1rm": None},
    ]}


def test_no_history_is_an_empty_points_list() -> None:
    response = get(FakeDb(), "/progress/exercises/3")
    assert response.status_code == 200 and response.json()["points"] == []


# --- the SQL that would run ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/progress/personal-records", "/progress/personal-records?exercise_id=3", "/progress/exercises/3"])
def test_the_history_query_is_user_scoped_completed_only_and_successful_sets_only(path: str) -> None:
    db = FakeDb()
    assert get(db, path).status_code == 200
    statement = db.statements[-1]
    compiled = statement.compile(dialect=postgresql.dialect())
    text = str(compiled)
    for column, value in (("workout_sessions.user_id", USER.id), ("workout_sessions.status", "completed"),
                          ("workout_sets.reps >", None)):
        assert column in text, column
    owner = re.search(r"workout_sessions\.user_id = %\((\w+)\)s", text)
    status = re.search(r"workout_sessions\.status = %\((\w+)\)s", text)
    minimum = re.search(r"workout_sets\.reps >= %\((\w+)\)s", text)
    assert owner and compiled.params[owner[1]] == USER.id
    assert status and compiled.params[status[1]] == "completed"
    assert minimum and compiled.params[minimum[1]] == 1  # reps 0 and NULL never qualify
    assert "workout_sets.completed_at" not in text  # a set's completed_at is never read
    assert "exercises.user_id IS NULL" in text  # live exercises must be visible to the user
