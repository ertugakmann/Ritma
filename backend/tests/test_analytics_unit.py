"""Workout frequency and progress summary without a database (validation, shaping, range rules, SQL scope).
Counting, bucketing and dates are checked against real PostgreSQL in test_analytics_db.py."""
import re
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.api.deps import get_current_user
from app.api.routes import analytics
from app.db.session import get_db
from app.main import create_app
from app.models import User

ORIGIN = {"Origin": "https://ritma.app"}
USER = User(id=7, email="person@example.com", password_hash="x", timezone="Europe/London")
TODAY = date(2026, 12, 10)  # a Thursday


class FakeDb:
    def __init__(self, *, rows=(), summary=(0, 0, None), tracked=0) -> None:
        self.rows, self.summary, self.tracked, self.statements = list(rows), summary, tracked, []

    def execute(self, statement):
        self.statements.append(statement)
        return SimpleNamespace(all=lambda: self.rows, one=lambda: self.summary)

    def scalar(self, statement):
        self.statements.append(statement)
        return self.tracked


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(analytics, "_today", lambda user: TODAY)


def get(db: FakeDb | None, path: str, *, signed_in: bool = True):
    app = create_app()
    if db is not None:
        app.dependency_overrides[get_db] = lambda: db
    if signed_in:
        app.dependency_overrides[get_current_user] = lambda: USER
    return TestClient(app, raise_server_exceptions=False).get(path, headers=ORIGIN)


def bucket(start: date, sessions: int, seconds: int):
    return SimpleNamespace(period_start=start, sessions=sessions, training_seconds=seconds)


@pytest.mark.parametrize("path", ["/analytics/workout-frequency", "/progress/summary"])
def test_requires_a_session(path: str) -> None:
    db = FakeDb()
    response = get(db, path, signed_in=False)
    assert response.status_code == 401 and db.statements == []


@pytest.mark.parametrize("query", [
    "?granularity=day", "?granularity=", "?from=x", "?to=2026-02-30", "?from=2026-12-02&to=2026-12-01",
    "?from=2026-12-11",                                       # after the default `to` (today)
    "?from=2020-01-01&to=2026-12-31",                         # over 120 weeks
    "?granularity=month&from=2016-12-01&to=2026-12-31",       # 121 months
])
def test_invalid_queries_are_422_before_any_database_access(query: str) -> None:
    db = FakeDb()
    assert get(db, f"/analytics/workout-frequency{query}").status_code == 422
    assert db.statements == []


@pytest.mark.parametrize(("query", "first", "last", "count"), [
    ("", date(2026, 9, 21), date(2026, 12, 13), 12),                                  # 12 weeks ending this one
    ("?granularity=month", date(2026, 1, 1), date(2026, 12, 31), 12),
    ("?from=2026-11-25&to=2026-12-16", date(2026, 11, 23), date(2026, 12, 20), 4),     # widened to whole weeks
    ("?granularity=month&from=2026-02-14&to=2026-03-02", date(2026, 2, 1), date(2026, 3, 31), 2),
    ("?from=2026-12-10&to=2026-12-10", date(2026, 12, 7), date(2026, 12, 13), 1),     # a single day is its week
    ("?granularity=month&from=2016-12-31&to=2026-12-01", date(2016, 12, 1), date(2026, 12, 31), 121),
])
def test_ranges_become_whole_periods_with_empty_ones_zero_filled(query: str, first: date, last: date, count: int) -> None:
    if count > analytics.MAX_PERIODS:
        assert get(FakeDb(), f"/analytics/workout-frequency{query}").status_code == 422
        return
    body = get(FakeDb(), f"/analytics/workout-frequency{query}").json()
    assert (body["from"], body["to"], len(body["buckets"])) == (first.isoformat(), last.isoformat(), count)
    assert all(b["sessions"] == 0 and b["training_seconds"] == 0 for b in body["buckets"])


def test_buckets_use_monday_and_first_of_month_and_merge_database_rows() -> None:
    rows = [bucket(date(2026, 11, 30), 2, 5400), bucket(date(2026, 12, 14), 1, 600)]
    body = get(FakeDb(rows=rows), "/analytics/workout-frequency?from=2026-11-23&to=2026-12-20").json()
    assert body["buckets"] == [
        {"period_start": "2026-11-23", "sessions": 0, "training_seconds": 0},
        {"period_start": "2026-11-30", "sessions": 2, "training_seconds": 5400},
        {"period_start": "2026-12-07", "sessions": 0, "training_seconds": 0},
        {"period_start": "2026-12-14", "sessions": 1, "training_seconds": 600},
    ]
    assert body["granularity"] == "week"
    months = get(FakeDb(), "/analytics/workout-frequency?granularity=month&from=2026-11-01&to=2027-02-01").json()["buckets"]
    assert [b["period_start"] for b in months] == ["2026-11-01", "2026-12-01", "2027-01-01", "2027-02-01"]  # year rollover


def test_summary_is_shaped_and_the_average_rounds_half_up() -> None:
    body = get(FakeDb(summary=(2, 4501, date(2026, 12, 8)), tracked=3), "/progress/summary").json()
    assert body == {"total_completed_sessions": 2, "total_training_seconds": 4501, "average_duration_seconds": 2251,
                    "last_session_date": "2026-12-08", "exercises_with_records": 3}


def test_empty_summary_has_null_average_and_date() -> None:
    assert get(FakeDb(), "/progress/summary").json() == {
        "total_completed_sessions": 0, "total_training_seconds": 0, "average_duration_seconds": None,
        "last_session_date": None, "exercises_with_records": 0}


@pytest.mark.parametrize("path", ["/analytics/workout-frequency", "/progress/summary"])
def test_queries_are_user_scoped_and_completed_only(path: str) -> None:
    db = FakeDb()
    assert get(db, path).status_code == 200
    compiled = db.statements[0].compile(dialect=postgresql.dialect())
    text = str(compiled)
    owner = re.search(r"workout_sessions\.user_id = %\((\w+)\)s", text)
    statuses = [compiled.params[name] for name in re.findall(r"workout_sessions\.status = %\((\w+)\)s", text)]
    assert owner and compiled.params[owner[1]] == USER.id
    assert "completed" in statuses  # (the duration expression also compares with 'in_progress')
