"""Training volume against real PostgreSQL: `pytest -m integration`."""
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.api.routes import analytics, progress
from tests.test_programme_schedule_db import (  # noqa: F401  (fixtures used by name)
    add_exercise, alice, bob, call, exercises, recorded_statements, selects, user_id,
)
from tests.test_progress_db import log

pytestmark = pytest.mark.integration


def trend(client: TestClient, token: str, query: str = ""):
    return call(client, token, "GET", f"/analytics/training-volume{query}")


def by_exercise(client: TestClient, token: str, query: str = ""):
    return call(client, token, "GET", f"/analytics/training-volume/exercises{query}")


def buckets(response) -> list[tuple[str, str, int]]:
    assert response.status_code == 200, response.text
    return [(b["period_start"], b["volume_kg"], b["weighted_sets"]) for b in response.json()["buckets"]]


def test_weekly_volume_counts_only_successful_weighted_sets_of_completed_sessions(
    client: TestClient, db: Session, alice: str, bob: str, exercises: dict
) -> None:
    a, b = user_id(db, "alice@example.com"), user_id(db, "bob@example.com")
    squat, bench = exercises["shared"], exercises["shared2"]
    log(db, a, date(2026, 11, 29), [(squat, "Back squat", [(5, "10")])])                       # Sunday: the week of 23 Nov
    log(db, a, date(2026, 11, 30), [                                                            # Monday
        (squat, "Back squat", [(5, "100"), (3, "102.50"), (0, "200"), (None, "300"), (12, None), (12, "0")]),
        (bench, "Bench press", [(10, "60")])])                                                  # 500 + 307.50 + 600
    log(db, a, date(2026, 11, 30), [(squat, "Back squat", [(8, "50.25")])], hour=18)            # same day, second session: 402
    log(db, a, date(2026, 12, 1), [(squat, "Back squat", [(5, "500")])], status="abandoned")
    log(db, a, date(2026, 12, 2), [(squat, "Back squat", [(5, "500")])], status="in_progress")
    log(db, a, date(2026, 12, 14), [(squat, "Back squat", [(1, "0.01")])])
    log(db, b, date(2026, 12, 1), [(squat, "Back squat", [(5, "500")])])
    response = trend(client, alice, "?from=2026-11-23&to=2026-12-20")
    assert buckets(response) == [
        ("2026-11-23", "50.00", 1), ("2026-11-30", "1809.50", 4), ("2026-12-07", "0.00", 0), ("2026-12-14", "0.01", 1)]
    assert response.json()["total_volume_kg"] == "1859.51" and response.json()["granularity"] == "week"
    assert buckets(trend(client, bob, "?from=2026-11-30&to=2026-12-06")) == [("2026-11-30", "2500.00", 1)]


def test_monthly_volume_across_month_and_year_boundaries(client: TestClient, db: Session, alice: str, exercises: dict) -> None:
    owner, squat = user_id(db, "alice@example.com"), exercises["shared"]
    for day, reps, weight in ((date(2026, 11, 30), 5, "10"), (date(2026, 12, 1), 2, "20"), (date(2026, 12, 31), 3, "30"),
                              (date(2027, 1, 1), 4, "40"), (date(2027, 3, 1), 1, "5")):
        log(db, owner, day, [(squat, "Back squat", [(reps, weight)])])
    response = trend(client, alice, "?granularity=month&from=2026-11-15&to=2027-03-02")
    assert buckets(response) == [("2026-11-01", "50.00", 1), ("2026-12-01", "130.00", 2), ("2027-01-01", "160.00", 1),
                                 ("2027-02-01", "0.00", 0), ("2027-03-01", "5.00", 1)]
    assert response.json()["total_volume_kg"] == "345.00"


def test_the_stored_local_date_decides_the_period(client: TestClient, db: Session, alice: str, exercises: dict) -> None:
    owner, squat = user_id(db, "alice@example.com"), exercises["shared"]
    # 23:00 UTC on Sunday 29 March is Monday 30 March in London (BST began at 01:00 UTC).
    log(db, owner, date(2026, 3, 29), [(squat, "Back squat", [(5, "10")])], hour=23, scheduled=date(2026, 3, 30))
    # Legacy rows without a stored date use the user's timezone: 1 July 23:00 UTC is 2 July, 31 July 23:00 UTC is 1 August.
    log(db, owner, date(2026, 7, 1), [(squat, "Back squat", [(1, "10")])], hour=23, scheduled=None)
    log(db, owner, date(2026, 7, 31), [(squat, "Back squat", [(2, "20")])], hour=23, scheduled=None)
    assert [r for r in buckets(trend(client, alice, "?from=2026-03-23&to=2026-04-05")) if r[2]] == [("2026-03-30", "50.00", 1)]
    assert [r for r in buckets(trend(client, alice, "?granularity=month&from=2026-07-01&to=2026-08-31")) if r[2]] == [
        ("2026-07-01", "10.00", 1), ("2026-08-01", "40.00", 1)]


def test_volume_is_exact_decimal_arithmetic(client: TestClient, db: Session, alice: str, exercises: dict) -> None:
    owner, squat = user_id(db, "alice@example.com"), exercises["shared"]
    log(db, owner, date(2026, 12, 1), [(squat, "Back squat", [(3, "33.33")] * 20), (squat, "Back squat", [(100, "9999.99")])])
    response = trend(client, alice, "?from=2026-11-30&to=2026-12-06")
    assert buckets(response) == [("2026-11-30", "1001998.80", 21)]  # 20 x 99.99 + 999999.00, no float drift
    assert response.json()["total_volume_kg"] == "1001998.80"


def test_empty_history_gives_zero_periods_and_an_empty_breakdown(client: TestClient, alice: str) -> None:
    response = trend(client, alice, "?from=2026-12-01&to=2026-12-14")
    assert buckets(response) == [("2026-11-30", "0.00", 0), ("2026-12-07", "0.00", 0), ("2026-12-14", "0.00", 0)]  # 14 Dec is a Monday
    assert response.json()["total_volume_kg"] == "0.00"
    assert by_exercise(client, alice, "?from=2026-12-01&to=2026-12-14").json() == {
        "from": "2026-12-01", "to": "2026-12-14", "total_volume_kg": "0.00", "items": []}


def test_defaults_and_validation(client: TestClient, db: Session, alice: str, exercises: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(analytics, "_today", lambda user: date(2026, 12, 10))
    monkeypatch.setattr(progress, "_today", lambda user: date(2026, 12, 10))
    owner, squat = user_id(db, "alice@example.com"), exercises["shared"]
    for day in (date(2026, 6, 13), date(2026, 6, 14)):
        log(db, owner, day, [(squat, "Back squat", [(1, "10")])])
    weekly = buckets(trend(client, alice))
    assert (weekly[0][0], weekly[-1][0], len(weekly)) == ("2026-09-21", "2026-12-07", 12)
    assert len(buckets(trend(client, alice, "?granularity=month"))) == 12
    body = by_exercise(client, alice).json()
    assert (body["from"], body["to"]) == ("2026-06-14", "2026-12-10")  # the 13th is just outside
    assert [i["volume_kg"] for i in body["items"]] == ["10.00"]
    for query in ("?granularity=day", "?from=2026-12-02&to=2026-12-01", "?from=2020-01-01&to=2026-12-31", "?to=2026-02-30"):
        assert trend(client, alice, query).status_code == 422, query
    for query in ("?from=2026-12-02&to=2026-12-01", "?from=2025-01-01&to=2026-12-31", "?from=x", "?limit=0", "?limit=101"):
        assert by_exercise(client, alice, query).status_code == 422, query
    assert by_exercise(client, alice, "?from=2025-12-10&to=2026-12-10").status_code == 200  # 366 days inclusive


def test_breakdown_by_exercise(client: TestClient, db: Session, alice: str, bob: str, exercises: dict) -> None:
    a, b = user_id(db, "alice@example.com"), user_id(db, "bob@example.com")
    squat, bench, row = exercises["shared"], exercises["shared2"], exercises["alice"]
    live_old = add_exercise(db, "Old lift", a)  # same name as the orphan group below, but a different identity
    log(db, a, date(2026, 11, 30), [(squat, "Back squat", [(5, "900")])])                       # outside the range
    log(db, a, date(2026, 12, 1), [(squat, "Back squat", [(5, "100"), (5, "100")]), (row, "Alice row", [(10, "20")]),
                                   (bench, "Bench press", [(8, None), (0, "80"), (None, "80")])])  # bench: no weighted set
    log(db, a, date(2026, 12, 8), [(squat, "Back squat", [(3, "110")]), (bench, "Bench press", [(5, "60")])])
    log(db, a, date(2026, 12, 9), [(None, "Old lift", [(10, "50")])])
    log(db, a, date(2026, 12, 10), [(None, "old LIFT", [(1, "5")]), (live_old, "Old lift", [(2, "10")])], hour=18)
    log(db, a, date(2026, 12, 11), [(squat, "Back squat", [(5, "999")])], status="abandoned")
    log(db, b, date(2026, 12, 1), [(squat, "Back squat", [(5, "9999")])])
    body = by_exercise(client, alice, "?from=2026-12-01&to=2026-12-31").json()
    assert [(i["exercise_id"], i["exercise_name"], i["volume_kg"], i["weighted_sets"]) for i in body["items"]] == [
        (squat, "Back squat", "1330.00", 3),
        (None, "old LIFT", "505.00", 2),     # the deleted exercise's group, under its latest stored name
        (bench, "Bench press", "300.00", 1),  # the unweighted, failed and NULL-reps sets add nothing
        (row, "Alice row", "200.00", 1),
        (live_old, "Old lift", "20.00", 1),   # never merged with the orphan group of the same name
    ]
    assert body["total_volume_kg"] == "2355.00"
    limited = by_exercise(client, alice, "?from=2026-12-01&to=2026-12-31&limit=2").json()
    assert [i["exercise_name"] for i in limited["items"]] == ["Back squat", "old LIFT"]
    assert limited["total_volume_kg"] == "2355.00"  # the total covers every exercise, not just those listed
    assert by_exercise(client, bob, "?from=2026-12-01&to=2026-12-31").json()["total_volume_kg"] == "49995.00"

    assert call(client, alice, "PATCH", f"/exercises/{row}", json={"name": "Seal row"}).status_code == 200
    renamed = by_exercise(client, alice, "?from=2026-12-01&to=2026-12-31").json()["items"]
    assert [i["exercise_name"] for i in renamed if i["exercise_id"] == row] == ["Seal row"]


def test_requires_authentication(client: TestClient) -> None:
    assert client.get("/analytics/training-volume").status_code == 401
    assert client.get("/analytics/training-volume/exercises").status_code == 401


def test_query_counts_do_not_grow_with_history(client: TestClient, db: Session, alice: str, exercises: dict, scoped_engine: Engine) -> None:
    owner, squat, bench = user_id(db, "alice@example.com"), exercises["shared"], exercises["shared2"]
    counts: dict[str, list[int]] = {"trend": [], "breakdown": []}

    def measure() -> None:
        for label, path in (("trend", "/analytics/training-volume?from=2026-01-01&to=2026-12-31"),
                            ("breakdown", "/analytics/training-volume/exercises?from=2026-01-01&to=2026-12-31")):
            with recorded_statements(scoped_engine) as seen:
                assert call(client, alice, "GET", path).status_code == 200
            counts[label].append(selects(seen))

    log(db, owner, date(2026, 12, 1), [(squat, "Back squat", [(5, "100")])])
    measure()
    for day in range(2, 29):
        log(db, owner, date(2026, 12, day), [(squat, "Back squat", [(5, "100")] * 4), (bench, "Bench press", [(8, "60")]),
                                             (None, f"Old {day % 5}", [(5, "20")])])
    measure()
    assert all(small == large for small, large in counts.values()), counts
    assert counts["trend"][0] <= 3 and counts["breakdown"][0] <= 3, counts
