"""Workout frequency and progress summary against real PostgreSQL: `pytest -m integration`."""
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.api.routes import analytics
from tests.test_programme_schedule_db import (  # noqa: F401  (fixtures used by name)
    alice, bob, call, exercises, recorded_statements, selects, user_id,
)
from tests.test_progress_db import log

pytestmark = pytest.mark.integration


def frequency(client: TestClient, token: str, query: str):
    return call(client, token, "GET", f"/analytics/workout-frequency{query}")


def table(response) -> list[tuple[str, int, int]]:
    assert response.status_code == 200, response.text
    return [(b["period_start"], b["sessions"], b["training_seconds"]) for b in response.json()["buckets"]]


def test_weekly_counts_fill_gaps_and_use_monday_weeks(client: TestClient, db: Session, alice: str, exercises: dict) -> None:
    owner = user_id(db, "alice@example.com")
    squat = exercises["shared"]
    log(db, owner, date(2026, 11, 29), [(squat, "Back squat", [(5, "100")])])  # Sunday: the week of 23 Nov
    log(db, owner, date(2026, 11, 30), [], minutes=30)                           # Monday: starts the week of 30 Nov
    log(db, owner, date(2026, 11, 30), [(squat, "Back squat", [(0, "100")])], hour=18, minutes=60)  # same day, failed set only
    log(db, owner, date(2026, 12, 13), [(squat, "Back squat", [(5, "100")])])    # Sunday of the week of 7 Dec
    log(db, owner, date(2026, 12, 14), [(squat, "Back squat", [(5, "100")])], minutes=10)  # next Monday
    assert table(frequency(client, alice, "?from=2026-11-23&to=2026-12-20")) == [
        ("2026-11-23", 1, 2700),
        ("2026-11-30", 2, 5400),   # two sessions on one day both count; no sets needed
        ("2026-12-07", 1, 2700),
        ("2026-12-14", 1, 600),
    ]
    body = frequency(client, alice, "?from=2026-11-25&to=2026-12-16").json()  # widened to whole weeks
    assert (body["granularity"], body["from"], body["to"]) == ("week", "2026-11-23", "2026-12-20")
    assert [b["sessions"] for b in body["buckets"]] == [1, 2, 1, 1]
    gap = table(frequency(client, alice, "?from=2026-11-23&to=2026-12-27"))
    assert gap[-2:] == [("2026-12-14", 1, 600), ("2026-12-21", 0, 0)]  # empty periods are zeros, not missing


def test_monthly_counts_across_month_and_year_boundaries(client: TestClient, db: Session, alice: str) -> None:
    owner = user_id(db, "alice@example.com")
    for day in (date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 31), date(2027, 1, 1), date(2027, 3, 1)):
        log(db, owner, day, [])
    assert table(frequency(client, alice, "?granularity=month&from=2026-11-15&to=2027-03-02")) == [
        ("2026-11-01", 1, 2700), ("2026-12-01", 2, 5400), ("2027-01-01", 1, 2700), ("2027-02-01", 0, 0), ("2027-03-01", 1, 2700)]


def test_incomplete_sessions_and_other_users_never_count(client: TestClient, db: Session, alice: str, bob: str) -> None:
    a, b = user_id(db, "alice@example.com"), user_id(db, "bob@example.com")
    log(db, a, date(2026, 12, 1), [])
    log(db, a, date(2026, 12, 2), [], status="abandoned")
    log(db, a, date(2026, 12, 3), [], status="in_progress")
    log(db, b, date(2026, 12, 1), [])
    log(db, b, date(2026, 12, 1), [], hour=15)
    assert table(frequency(client, alice, "?from=2026-11-30&to=2026-12-06")) == [("2026-11-30", 1, 2700)]
    assert table(frequency(client, bob, "?from=2026-11-30&to=2026-12-06")) == [("2026-11-30", 2, 5400)]


def test_the_stored_local_date_decides_the_bucket_not_utc(client: TestClient, db: Session, alice: str) -> None:
    owner = user_id(db, "alice@example.com")
    # Sunday 29 March 2026, 23:00 UTC is Monday 30 March in London (BST began at 01:00 UTC): a new week.
    log(db, owner, date(2026, 3, 29), [], hour=23, scheduled=date(2026, 3, 30))
    # Legacy rows without a stored date use the user's timezone: Wednesday 1 July 23:00 UTC is Thursday 2 July.
    log(db, owner, date(2026, 7, 1), [], hour=23, scheduled=None)
    # 23:00 UTC on 31 July is already 1 August in London (BST): a different month.
    log(db, owner, date(2026, 7, 31), [], hour=23, scheduled=None)
    assert [row for row in table(frequency(client, alice, "?from=2026-03-23&to=2026-04-05")) if row[1]] == [("2026-03-30", 1, 2700)]
    assert [row for row in table(frequency(client, alice, "?from=2026-06-29&to=2026-07-12")) if row[1]] == [("2026-06-29", 1, 2700)]
    assert [row for row in table(frequency(client, alice, "?granularity=month&from=2026-07-01&to=2026-08-31")) if row[1]] == [
        ("2026-07-01", 1, 2700), ("2026-08-01", 1, 2700)]


def test_defaults_are_the_last_twelve_periods_ending_today(
    client: TestClient, db: Session, alice: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(analytics, "_today", lambda user: date(2026, 12, 10))  # a Thursday
    owner = user_id(db, "alice@example.com")
    log(db, owner, date(2026, 9, 20), [])  # Sunday before the first default week: out
    log(db, owner, date(2026, 9, 21), [])  # Monday: the first default week
    weekly = table(frequency(client, alice, ""))
    assert (weekly[0][0], weekly[-1][0], len(weekly)) == ("2026-09-21", "2026-12-07", 12) and weekly[0][1] == 1
    assert sum(row[1] for row in weekly) == 1
    monthly = table(frequency(client, alice, "?granularity=month"))
    assert (monthly[0][0], monthly[-1][0], len(monthly)) == ("2026-01-01", "2026-12-01", 12)


@pytest.mark.parametrize("query", [
    "?granularity=day", "?from=2026-12-02&to=2026-12-01", "?from=x", "?to=2026-02-30",
    "?from=2020-01-01&to=2026-12-31",                       # more than 120 weeks
    "?granularity=month&from=2016-01-01&to=2026-12-31",     # more than 120 months
])
def test_invalid_requests_are_422(client: TestClient, alice: str, query: str) -> None:
    assert frequency(client, alice, query).status_code == 422


def test_the_maximum_range_is_accepted(client: TestClient, alice: str) -> None:
    assert len(table(frequency(client, alice, "?granularity=month&from=2017-01-15&to=2026-12-31"))) == 120


def test_requires_authentication(client: TestClient) -> None:
    assert client.get("/analytics/workout-frequency").status_code == 401
    assert client.get("/progress/summary").status_code == 401


# --- summary -----------------------------------------------------------------------------------------------------------

def summary(client: TestClient, token: str) -> dict:
    response = call(client, token, "GET", "/progress/summary")
    assert response.status_code == 200, response.text
    return response.json()


def test_empty_summary(client: TestClient, alice: str) -> None:
    assert summary(client, alice) == {"total_completed_sessions": 0, "total_training_seconds": 0,
                                      "average_duration_seconds": None, "last_session_date": None, "exercises_with_records": 0}


def test_summary_totals(client: TestClient, db: Session, alice: str, bob: str, exercises: dict) -> None:
    a, b = user_id(db, "alice@example.com"), user_id(db, "bob@example.com")
    squat, bench = exercises["shared"], exercises["shared2"]
    log(db, a, date(2026, 12, 1), [(squat, "Back squat", [(5, "100"), (0, "120")]), (None, "Old lift", [(8, None)])], minutes=30)
    log(db, a, date(2026, 12, 8), [(squat, "Back squat", [(5, "110")]), (bench, "Bench press", [(None, "60")])], minutes=61)  # 3660 s
    log(db, a, date(2026, 12, 9), [(bench, "Bench press", [(5, "60")])], status="abandoned")
    log(db, a, date(2026, 12, 10), [(bench, "Bench press", [(5, "60")])], status="in_progress")
    log(db, b, date(2026, 12, 20), [(squat, "Back squat", [(5, "900")])])
    # 1800 + 3660 = 5460 seconds over 2 sessions; the groups with a successful set are Back squat and Old lift (Bench only has NULL reps)
    assert summary(client, alice) == {"total_completed_sessions": 2, "total_training_seconds": 5460,
                                      "average_duration_seconds": 2730, "last_session_date": "2026-12-08",
                                      "exercises_with_records": 2}
    assert summary(client, bob)["total_completed_sessions"] == 1


def test_summary_average_rounds_half_up_and_uses_the_stored_local_date(client: TestClient, db: Session, alice: str) -> None:
    owner = user_id(db, "alice@example.com")
    log(db, owner, date(2026, 3, 29), [], hour=23, scheduled=date(2026, 3, 30), minutes=0)   # 0 s
    log(db, owner, date(2026, 12, 1), [], minutes=1)                                           # 60 s
    log(db, owner, date(2026, 12, 2), [], minutes=1)                                           # 60 s -> 120 s over 3 = 40
    assert summary(client, alice)["average_duration_seconds"] == 40
    log(db, owner, date(2026, 12, 3), [], minutes=1)
    log(db, owner, date(2026, 12, 4), [], minutes=1)   # 240 s over 5 = 48
    assert summary(client, alice)["average_duration_seconds"] == 48
    assert summary(client, alice)["last_session_date"] == "2026-12-04"


def test_query_counts_do_not_grow_with_history(client: TestClient, db: Session, alice: str, exercises: dict, scoped_engine: Engine) -> None:
    owner = user_id(db, "alice@example.com")
    counts: dict[str, list[int]] = {"frequency": [], "summary": []}

    def measure() -> None:
        for label, path in (("frequency", "/analytics/workout-frequency?from=2026-01-01&to=2026-12-31"), ("summary", "/progress/summary")):
            with recorded_statements(scoped_engine) as seen:
                assert call(client, alice, "GET", path).status_code == 200
            counts[label].append(selects(seen))

    log(db, owner, date(2026, 12, 1), [(exercises["shared"], "Back squat", [(5, "100")])])
    measure()
    for day in range(2, 29):
        log(db, owner, date(2026, 12, day), [(exercises["shared"], "Back squat", [(5, "100")] * 4)])
    measure()
    assert all(small == large for small, large in counts.values()), counts
    assert counts["frequency"][0] <= 3 and counts["summary"][0] <= 4, counts
