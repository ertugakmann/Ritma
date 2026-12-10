"""Training volume endpoints without a database (validation, shaping, SQL scope).
Aggregation, boundaries and exactness are checked against real PostgreSQL in test_training_volume_db.py."""
import re
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.api.deps import get_current_user
from app.api.routes import analytics, progress
from app.db.session import get_db
from app.main import create_app
from app.models import User

ORIGIN = {"Origin": "https://ritma.app"}
USER = User(id=7, email="person@example.com", password_hash="x", timezone="Europe/London")
TODAY = date(2026, 12, 10)


class FakeDb:
    def __init__(self, rows=()) -> None:
        self.rows, self.statements = list(rows), []

    def execute(self, statement):
        self.statements.append(statement)
        return SimpleNamespace(all=lambda: self.rows)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(analytics, "_today", lambda user: TODAY)
    monkeypatch.setattr(progress, "_today", lambda user: TODAY)


def get(db: FakeDb | None, path: str, *, signed_in: bool = True):
    app = create_app()
    if db is not None:
        app.dependency_overrides[get_db] = lambda: db
    if signed_in:
        app.dependency_overrides[get_current_user] = lambda: USER
    return TestClient(app, raise_server_exceptions=False).get(path, headers=ORIGIN)


PATHS = ["/analytics/training-volume", "/analytics/training-volume/exercises"]


@pytest.mark.parametrize("path", PATHS)
def test_requires_a_session(path: str) -> None:
    db = FakeDb()
    assert get(db, path, signed_in=False).status_code == 401 and db.statements == []


@pytest.mark.parametrize("query", [
    "?granularity=day", "?from=x", "?to=2026-02-30", "?from=2026-12-02&to=2026-12-01", "?from=2026-12-11",
    "?from=2020-01-01&to=2026-12-31", "?granularity=month&from=2016-12-01&to=2026-12-31",
])
def test_invalid_trend_queries_are_422_before_any_database_access(query: str) -> None:
    db = FakeDb()
    assert get(db, f"/analytics/training-volume{query}").status_code == 422 and db.statements == []


@pytest.mark.parametrize("query", [
    "?from=x", "?to=2026-02-30", "?from=2026-12-02&to=2026-12-01", "?from=2026-12-11", "?from=2025-12-09&to=2026-12-10",
    "?limit=0", "?limit=101", "?limit=x",
])
def test_invalid_breakdown_queries_are_422_before_any_database_access(query: str) -> None:
    db = FakeDb()
    assert get(db, f"/analytics/training-volume/exercises{query}").status_code == 422 and db.statements == []


def test_trend_is_zero_filled_and_shaped_with_two_decimal_strings() -> None:
    rows = [SimpleNamespace(period_start=date(2026, 11, 30), volume=Decimal("1809.5"), weighted_sets=4),
            SimpleNamespace(period_start=date(2026, 12, 14), volume=Decimal("0.01"), weighted_sets=1)]
    body = get(FakeDb(rows), "/analytics/training-volume?from=2026-11-23&to=2026-12-20").json()
    assert body == {"granularity": "week", "from": "2026-11-23", "to": "2026-12-20", "total_volume_kg": "1809.51", "buckets": [
        {"period_start": "2026-11-23", "volume_kg": "0.00", "weighted_sets": 0},
        {"period_start": "2026-11-30", "volume_kg": "1809.50", "weighted_sets": 4},
        {"period_start": "2026-12-07", "volume_kg": "0.00", "weighted_sets": 0},
        {"period_start": "2026-12-14", "volume_kg": "0.01", "weighted_sets": 1}]}


def test_default_trend_is_twelve_periods_and_empty_totals_are_zero() -> None:
    body = get(FakeDb(), "/analytics/training-volume").json()
    assert len(body["buckets"]) == 12 and body["total_volume_kg"] == "0.00"
    assert get(FakeDb(), "/analytics/training-volume?granularity=month").json()["buckets"][0]["period_start"] == "2026-01-01"


def test_breakdown_is_shaped_and_the_total_comes_from_the_unlimited_sum() -> None:
    rows = [SimpleNamespace(exercise_id=3, name="Back squat", volume=Decimal("1330"), weighted_sets=3, total=Decimal("2355")),
            SimpleNamespace(exercise_id=None, name="old LIFT", volume=Decimal("505.5"), weighted_sets=2, total=Decimal("2355"))]
    body = get(FakeDb(rows), "/analytics/training-volume/exercises?limit=2").json()
    assert body == {"from": "2026-06-14", "to": "2026-12-10", "total_volume_kg": "2355.00", "items": [
        {"exercise_id": 3, "exercise_name": "Back squat", "volume_kg": "1330.00", "weighted_sets": 3},
        {"exercise_id": None, "exercise_name": "old LIFT", "volume_kg": "505.50", "weighted_sets": 2}]}
    assert get(FakeDb(), "/analytics/training-volume/exercises").json()["items"] == []


@pytest.mark.parametrize("path", PATHS)
def test_queries_are_user_scoped_completed_only_and_count_weighted_successful_sets_only(path: str) -> None:
    db = FakeDb()
    assert get(db, path).status_code == 200
    compiled = db.statements[0].compile(dialect=postgresql.dialect())
    text = str(compiled)
    owner = re.search(r"workout_sessions\.user_id = %\((\w+)\)s", text)
    statuses = [compiled.params[n] for n in re.findall(r"workout_sessions\.status = %\((\w+)\)s", text)]
    reps = re.search(r"workout_sets\.reps >= %\((\w+)\)s", text)
    assert owner and compiled.params[owner[1]] == USER.id and "completed" in statuses
    assert reps and compiled.params[reps[1]] == 1
    assert re.search(r"WHERE sets\.weighted", text)  # only weight > 0 sets reach the sum
    assert "workout_sets.completed_at" not in text
