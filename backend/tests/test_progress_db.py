"""Personal records and exercise progress against real PostgreSQL: `pytest -m integration`.

Throwaway schema per test. Sessions are inserted directly (with explicit dates, times and ids) so
the ranking, tie-breaking and date rules can be pinned exactly.
"""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, update
from sqlalchemy.orm import Session

from app.analytics import estimated_one_rep_max, is_unweighted_set, is_weighted_set
from app.api.routes import progress
from app.models import WorkoutSession, WorkoutSessionExercise, WorkoutSet
from tests.test_programme_schedule_db import (  # noqa: F401  (fixtures used by name)
    add_exercise, alice, bob, call, create_programme, exercises, recorded_statements, selects, user_id,
)

pytestmark = pytest.mark.integration

NOT_FOUND = {"detail": "Exercise not found"}
Sets = list[tuple[int | None, str | None]]  # (reps, weight)


def log(db: Session, owner: int, day: date, entries: list[tuple[int | None, str, Sets]], *, status: str = "completed",
        hour: int = 12, session_id: int | None = None, scheduled: date | None | str = "day",
        minutes: int = 45, planned: bool = False) -> int:
    """A session started at `hour` UTC on `day` with (exercise_id, name_snapshot, sets) entries."""
    started = datetime(day.year, day.month, day.day, hour, tzinfo=UTC)
    session = WorkoutSession(
        id=session_id, user_id=owner, status=status, started_at=started,
        completed_at=started + timedelta(minutes=minutes) if status == "completed" else None,
        scheduled_date=day if scheduled == "day" else scheduled, is_planned=planned,
    )
    db.add(session)
    db.flush()
    for position, (exercise_id, name, sets) in enumerate(entries):
        entry = WorkoutSessionExercise(workout_session_id=session.id, exercise_id=exercise_id, name_snapshot=name,
                                       position=position)
        db.add(entry)
        db.flush()
        db.add_all([WorkoutSet(workout_session_exercise_id=entry.id, set_number=n, reps=reps,
                               weight=None if weight is None else Decimal(weight))
                    for n, (reps, weight) in enumerate(sets, start=1)])
    db.commit()
    return session.id


def records(client: TestClient, token: str, query: str = "") -> list[dict]:
    response = call(client, token, "GET", f"/progress/personal-records{query}")
    assert response.status_code == 200, response.text
    return response.json()["items"]


def progress_of(client: TestClient, token: str, exercise_id: int, query: str = ""):
    return call(client, token, "GET", f"/progress/exercises/{exercise_id}{query}")


D1, D2, D3 = date(2026, 12, 1), date(2026, 12, 8), date(2026, 12, 9)


# --- records ------------------------------------------------------------------------------------------------------

def test_every_record_category(client: TestClient, db: Session, alice: str, exercises: dict) -> None:
    owner, squat = user_id(db, "alice@example.com"), exercises["shared"]
    log(db, owner, D1, [(squat, "Back squat", [
        (5, "100"), (10, "60"), (0, "150"), (None, "200"), (20, None), (13, "50"), (25, "0")])])
    log(db, owner, D2, [(squat, "Back squat", [(1, "102.50"), (12, "60")])])
    [item] = records(client, alice)
    assert item == {
        "exercise_id": squat, "exercise_name": "Back squat",
        "heaviest_weight": {"weight": "102.50", "reps": 1, "date": "2026-12-08"},  # 150 (0 reps) and 200 (NULL) ignored
        "best_reps_at_weight": {"weight": "50.00", "reps": 13, "date": "2026-12-01"},  # weighted sets only
        "bodyweight_best_reps": {"reps": 25, "date": "2026-12-01"},  # NULL and 0 weight, never mixed with weighted
        "estimated_1rm": {"value": "116.67", "source_weight": "100.00", "source_reps": 5, "date": "2026-12-01",
                          "estimated": True},  # 13 reps cannot be estimated
    }


def test_a_single_rep_is_an_actual_lift_not_an_estimate(client: TestClient, db: Session, alice: str, exercises: dict) -> None:
    log(db, user_id(db, "alice@example.com"), D1, [(exercises["shared"], "Back squat", [(1, "140")])])
    [item] = records(client, alice)
    assert item["estimated_1rm"] == {"value": "140.00", "source_weight": "140.00", "source_reps": 1,
                                     "date": "2026-12-01", "estimated": False}


def test_only_unweighted_or_unestimable_sets_leave_records_null(client: TestClient, db: Session, alice: str, exercises: dict) -> None:
    owner = user_id(db, "alice@example.com")
    log(db, owner, D1, [(exercises["shared"], "Back squat", [(15, "50")]), (exercises["shared2"], "Bench press", [(12, None)])])
    items = {i["exercise_name"]: i for i in records(client, alice)}
    assert items["Back squat"]["estimated_1rm"] is None and items["Back squat"]["heaviest_weight"]["reps"] == 15
    assert items["Bench press"]["heaviest_weight"] is None and items["Bench press"]["best_reps_at_weight"] is None
    assert items["Bench press"]["estimated_1rm"] is None
    assert items["Bench press"]["bodyweight_best_reps"] == {"reps": 12, "date": "2026-12-01"}


def test_failed_and_unknown_sets_never_create_records(client: TestClient, db: Session, alice: str, exercises: dict) -> None:
    owner = user_id(db, "alice@example.com")
    log(db, owner, D1, [(exercises["shared"], "Back squat", [(0, "100"), (None, "100"), (0, None), (None, None), (0, "0")])])
    assert records(client, alice) == []  # no group at all: nothing was successfully performed


def test_only_completed_sessions_count(client: TestClient, db: Session, alice: str, exercises: dict) -> None:
    owner = user_id(db, "alice@example.com")
    squat = exercises["shared"]
    log(db, owner, D1, [(squat, "Back squat", [(5, "100")])])
    log(db, owner, D2, [(squat, "Back squat", [(5, "200")])], status="abandoned")
    log(db, owner, D3, [(squat, "Back squat", [(5, "300")])], status="in_progress")
    [item] = records(client, alice)
    assert item["heaviest_weight"]["weight"] == "100.00"
    assert progress_of(client, alice, squat, "?from=2026-11-01&to=2026-12-31").json()["points"][0]["top_weight"] == "100.00"
    assert len(progress_of(client, alice, squat, "?from=2026-11-01&to=2026-12-31").json()["points"]) == 1


def test_weights_are_compared_exactly_and_serialised_with_two_decimals(client: TestClient, db: Session, alice: str, exercises: dict) -> None:
    owner = user_id(db, "alice@example.com")
    log(db, owner, D1, [(exercises["shared"], "Back squat", [(5, "99.99"), (3, "100.01"), (4, "100.00"), (6, "62.50")])])
    [item] = records(client, alice)
    assert item["heaviest_weight"] == {"weight": "100.01", "reps": 3, "date": "2026-12-01"}  # not rounded to 100
    assert item["best_reps_at_weight"] == {"weight": "62.50", "reps": 6, "date": "2026-12-01"}
    # 99.99 x 5 = 116.655 exactly, which rounds half-up to 116.66 (100.01 x 3 is only 110.01)
    assert item["estimated_1rm"] == {"value": "116.66", "source_weight": "99.99", "source_reps": 5,
                                     "date": "2026-12-01", "estimated": True}


@pytest.mark.parametrize("sessions", [
    # level 2: equal weights, the earlier local date wins even though it was inserted later
    [dict(day=D2, hour=9, sid=7001, reps=8), dict(day=D1, hour=9, sid=7002, reps=5)],
    # level 3: same date, the earlier started_at wins although its id is higher
    [dict(day=D1, hour=15, sid=7003, reps=8), dict(day=D1, hour=9, sid=7004, reps=5)],
    # level 4: same date and instant, the lower session id wins
    [dict(day=D1, hour=9, sid=7006, reps=8), dict(day=D1, hour=9, sid=7005, reps=5)],
], ids=["earlier-date", "earlier-started_at", "lower-session-id"])
def test_tie_breaking_between_sessions(client: TestClient, db: Session, alice: str, exercises: dict, sessions: list[dict]) -> None:
    owner = user_id(db, "alice@example.com")
    for s in sessions:
        log(db, owner, s["day"], [(exercises["shared"], "Back squat", [(s["reps"], "100")])], hour=s["hour"], session_id=s["sid"])
    [item] = records(client, alice)
    assert item["heaviest_weight"]["reps"] == 5  # the winner is always the reps=5 session
    assert item["estimated_1rm"]["source_reps"] == 8  # a higher estimate beats the ties above


def test_tie_breaking_within_a_session_uses_the_lower_set_number_then_entry(client: TestClient, db: Session, alice: str, exercises: dict) -> None:
    owner, squat = user_id(db, "alice@example.com"), exercises["shared"]
    log(db, owner, D1, [(squat, "Back squat", [(5, "100"), (5, "100")])])
    [item] = records(client, alice)
    assert item["heaviest_weight"]["reps"] == 5
    # Duplicate entries of the same exercise: set 1 of the first entry beats set 1 of the second.
    log(db, owner, D2, [(squat, "Back squat", [(7, "120")]), (squat, "Back squat", [(9, "120")])])
    [item] = records(client, alice)
    assert item["heaviest_weight"] == {"weight": "120.00", "reps": 7, "date": "2026-12-08"}


# --- identity ------------------------------------------------------------------------------------------------------

def test_a_rename_keeps_history_and_shows_the_current_name(client: TestClient, db: Session, alice: str, exercises: dict) -> None:
    owner, mine = user_id(db, "alice@example.com"), exercises["alice"]
    log(db, owner, D1, [(mine, "Alice row", [(5, "50")])])
    assert call(client, alice, "PATCH", f"/exercises/{mine}", json={"name": "Seal row"}).status_code == 200
    log(db, owner, D2, [(mine, "Seal row", [(5, "60")])])
    [item] = records(client, alice)
    assert (item["exercise_id"], item["exercise_name"], item["heaviest_weight"]["weight"]) == (mine, "Seal row", "60.00")


def test_deleted_exercises_become_orphan_groups_that_never_merge_with_a_recreated_one(
    client: TestClient, db: Session, alice: str
) -> None:
    owner = user_id(db, "alice@example.com")
    old = add_exercise(db, "Hack squat", owner)
    log(db, owner, D1, [(old, "Hack squat", [(5, "100")])])
    log(db, owner, D2, [(old, "Hack Squat", [(5, "110")])])
    assert call(client, alice, "DELETE", f"/exercises/{old}").status_code == 204
    new = add_exercise(db, "Hack squat", owner)  # same name, new identity
    log(db, owner, D3, [(new, "Hack squat", [(5, "50")])])
    log(db, owner, D3, [(None, "HACK SQUAT", [(5, "70")])], hour=13)  # orphan name matches case-insensitively
    items = records(client, alice)
    live = [i for i in items if i["exercise_id"] is not None]
    orphans = [i for i in items if i["exercise_id"] is None]
    assert [(i["exercise_id"], i["heaviest_weight"]["weight"]) for i in live] == [(new, "50.00")]
    assert len(orphans) == 1 and orphans[0]["heaviest_weight"]["weight"] == "110.00"  # D1, D2 and the NULL entry share one group
    assert orphans[0]["exercise_name"] == "HACK SQUAT"  # the stored snapshot of its latest session
    assert progress_of(client, alice, new, "?from=2026-11-01&to=2026-12-31").json()["points"][0]["top_weight"] == "50.00"


def test_programme_deletion_keeps_performance_history(client: TestClient, db: Session, alice: str, exercises: dict, scoped_engine: Engine) -> None:
    owner = user_id(db, "alice@example.com")
    programme = create_programme(client, alice, "Temp")
    session_id = log(db, owner, D1, [(exercises["shared"], "Back squat", [(5, "100")])])
    db.execute(update(WorkoutSession).where(WorkoutSession.id == session_id).values(programme_id=programme))
    db.commit()
    before = records(client, alice)
    assert call(client, alice, "DELETE", f"/programmes/{programme}").status_code == 204
    assert records(client, alice) == before


# --- selection, ordering, ownership ----------------------------------------------------------------------------------

def test_groups_are_ordered_by_latest_performance_and_limit_counts_groups(
    client: TestClient, db: Session, alice: str, exercises: dict
) -> None:
    owner = user_id(db, "alice@example.com")
    squat, bench, row = exercises["shared"], exercises["shared2"], exercises["alice"]
    log(db, owner, D1, [(squat, "Back squat", [(5, "100"), (5, "101"), (5, "102")]), (row, "Alice row", [(5, "50")])])
    log(db, owner, D2, [(bench, "Bench press", [(5, "80")])])
    log(db, owner, D3, [(squat, "Back squat", [(5, "90")])], hour=8)
    names = [i["exercise_name"] for i in records(client, alice)]
    assert names == ["Back squat", "Bench press", "Alice row"]  # latest set first, however many sets a group has
    assert [i["exercise_name"] for i in records(client, alice, "?limit=2")] == ["Back squat", "Bench press"]
    assert [i["exercise_name"] for i in records(client, alice, f"?exercise_id={bench}")] == ["Bench press"]
    assert records(client, alice, "?limit=1")[0]["heaviest_weight"]["weight"] == "102.00"  # records use the full history


def test_groups_with_the_same_latest_set_fall_back_to_name_then_id(client: TestClient, db: Session, alice: str, exercises: dict) -> None:
    owner = user_id(db, "alice@example.com")
    log(db, owner, D1, [(exercises["shared2"], "Bench press", [(5, "80")]), (exercises["shared"], "Back squat", [(5, "100")]),
                        (exercises["alice"], "alice row", [(5, "50")])])
    assert [i["exercise_name"] for i in records(client, alice)] == ["Alice row", "Back squat", "Bench press"]


def test_users_never_see_each_others_history_and_missing_equals_foreign(
    client: TestClient, db: Session, alice: str, bob: str, exercises: dict
) -> None:
    a, b = user_id(db, "alice@example.com"), user_id(db, "bob@example.com")
    log(db, a, D1, [(exercises["shared"], "Back squat", [(5, "100")])])
    log(db, b, D1, [(exercises["shared"], "Back squat", [(5, "500")]), (exercises["bob"], "Bob curl", [(5, "30")])])
    assert [(i["exercise_name"], i["heaviest_weight"]["weight"]) for i in records(client, alice)] == [("Back squat", "100.00")]
    assert [(i["exercise_name"], i["heaviest_weight"]["weight"]) for i in records(client, bob)] == [("Back squat", "500.00"), ("Bob curl", "30.00")]
    assert progress_of(client, alice, exercises["shared"], "?from=2026-12-01&to=2026-12-01").json()["points"][0]["top_weight"] == "100.00"

    for path in ("/progress/personal-records?exercise_id=", "/progress/exercises/"):
        foreign = call(client, alice, "GET", f"{path}{exercises['bob']}")
        absent = call(client, alice, "GET", f"{path}999999")
        assert (foreign.status_code, foreign.json()) == (absent.status_code, absent.json()) == (404, NOT_FOUND)


def test_shared_exercise_with_no_history_is_an_empty_result_not_an_error(client: TestClient, alice: str, exercises: dict) -> None:
    assert records(client, alice) == []
    assert records(client, alice, f"?exercise_id={exercises['shared']}") == []
    body = progress_of(client, alice, exercises["shared"]).json()
    assert body["points"] == [] and body["exercise_name"] == "Back squat"


# --- exercise progress ---------------------------------------------------------------------------------------------------

def test_points_merge_entries_and_keep_sessions_on_one_date_separate(
    client: TestClient, db: Session, alice: str, exercises: dict
) -> None:
    owner, squat = user_id(db, "alice@example.com"), exercises["shared"]
    late = log(db, owner, D2, [(squat, "Back squat", [(5, "100")])], hour=18, session_id=8002)
    early = log(db, owner, D2, [(squat, "Back squat", [(8, "80"), (0, "200"), (None, "300"), (12, None)]),
                                (squat, "Back squat", [(3, "90.50")])], hour=7, session_id=8003)
    first = log(db, owner, D1, [(squat, "Back squat", [(10, None)])], session_id=8004)
    log(db, owner, D1, [(exercises["shared2"], "Bench press", [(5, "60")])], hour=1)  # another exercise: not a point
    log(db, owner, D3, [(squat, "Back squat", [(0, "100")])])  # only a failed attempt: no point
    body = progress_of(client, alice, squat, "?from=2026-12-01&to=2026-12-31").json()
    assert body["from"] == "2026-12-01" and body["to"] == "2026-12-31" and body["exercise_name"] == "Back squat"
    assert [(p["date"], p["session_id"]) for p in body["points"]] == [("2026-12-01", first), ("2026-12-08", early), ("2026-12-08", late)]
    unweighted, merged, single = body["points"]
    assert unweighted == {"date": "2026-12-01", "session_id": first, "top_weight": None, "best_reps": 10, "total_sets": 1,
                          "volume_kg": None, "estimated_1rm": None}  # no weighted set: no volume, no estimate
    assert merged == {
        "date": "2026-12-08", "session_id": early, "top_weight": "90.50", "best_reps": 12,
        "total_sets": 3,  # 8x80, 12 unweighted and 3x90.50; the failed and NULL-reps sets are excluded
        "volume_kg": "911.50",  # 8*80 + 3*90.50 (the unweighted 12 adds nothing)
        "estimated_1rm": {"value": "101.33", "source_weight": "80.00", "source_reps": 8, "date": "2026-12-08", "estimated": True},
    }
    assert single["total_sets"] == 1 and single["volume_kg"] == "500.00"
    assert single["estimated_1rm"]["value"] == "116.67"


def test_default_range_is_180_days_ending_today_in_the_users_timezone(
    client: TestClient, db: Session, alice: str, exercises: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, squat = user_id(db, "alice@example.com"), exercises["shared"]
    monkeypatch.setattr(progress, "_today", lambda user: date(2026, 12, 10))
    for day in (date(2026, 6, 13), date(2026, 6, 14), date(2026, 12, 10), date(2026, 12, 11)):
        log(db, owner, day, [(squat, "Back squat", [(5, "100")])])
    body = progress_of(client, alice, squat).json()
    assert (body["from"], body["to"]) == ("2026-06-14", "2026-12-10")  # 180 days, both ends included
    assert [p["date"] for p in body["points"]] == ["2026-06-14", "2026-12-10"]
    assert progress_of(client, alice, squat, "?from=2026-12-11").status_code == 422  # from is after today


def test_dates_come_from_the_stored_local_date_not_utc(client: TestClient, db: Session, alice: str, exercises: dict) -> None:
    owner, squat = user_id(db, "alice@example.com"), exercises["shared"]
    # 23:00 UTC on 29 March 2026 is after the clocks went forward (01:00 UTC), so London is already
    # on the 30th; the stored scheduled_date says so, whatever the UTC date is.
    dst = log(db, owner, date(2026, 3, 29), [(squat, "Back squat", [(5, "100")])], hour=23, scheduled=date(2026, 3, 30))
    legacy = log(db, owner, date(2026, 7, 1), [(squat, "Back squat", [(5, "100")])], hour=23, scheduled=None)  # NULL date
    winter = log(db, owner, date(2026, 12, 1), [(squat, "Back squat", [(5, "100")])], hour=23, scheduled=None)
    points = progress_of(client, alice, squat, "?from=2026-03-01&to=2026-12-31").json()["points"]
    assert [(p["session_id"], p["date"]) for p in points] == [(dst, "2026-03-30"), (legacy, "2026-07-02"), (winter, "2026-12-01")]
    only_dst = progress_of(client, alice, squat, "?from=2026-03-30&to=2026-03-30").json()["points"]
    assert [p["session_id"] for p in only_dst] == [dst]
    assert records(client, alice)[0]["heaviest_weight"]["date"] == "2026-03-30"  # the earliest of the tied sets


def test_range_validation_is_a_422_with_no_data_access(client: TestClient, alice: str, exercises: dict) -> None:
    squat = exercises["shared"]
    for query in ("?from=2026-12-02&to=2026-12-01", "?from=2025-01-01&to=2026-01-02", "?from=nonsense", "?to=2026-13-01"):
        assert progress_of(client, alice, squat, query).status_code == 422, query
    assert progress_of(client, alice, squat, "?from=2025-01-01&to=2026-01-01").status_code == 200  # 366 days inclusive
    assert progress_of(client, alice, squat, "?from=2026-01-01&to=2026-01-01").status_code == 200
    assert progress_of(client, alice, 0).status_code == 422


# --- the SQL agrees with app.analytics ------------------------------------------------------------------------------------

def test_sql_qualification_and_estimates_match_the_pure_helpers(client: TestClient, db: Session, alice: str) -> None:
    owner = user_id(db, "alice@example.com")
    cases = [(reps, weight) for reps in (None, 0, 1, 2, 11, 12, 13, 100) for weight in (None, "0", "0.01", "62.50", "99.99", "9999.99")]
    log(db, owner, D1, [(None, f"case-{n}", [(reps, weight)]) for n, (reps, weight) in enumerate(cases)])
    items = {i["exercise_name"]: i for i in records(client, alice, "?limit=100")}
    for n, (reps, weight) in enumerate(cases):
        value = None if weight is None else Decimal(weight)
        item = items.get(f"case-{n}")
        if not (is_weighted_set(reps, value) or is_unweighted_set(reps, value)):
            assert item is None, (reps, weight)
            continue
        assert (item["heaviest_weight"] is not None) == is_weighted_set(reps, value), (reps, weight)
        assert (item["bodyweight_best_reps"] is not None) == is_unweighted_set(reps, value), (reps, weight)
        expected = estimated_one_rep_max(value, reps)
        assert (None if item["estimated_1rm"] is None else Decimal(item["estimated_1rm"]["value"])) == expected, (reps, weight)
        if expected is not None:
            assert item["estimated_1rm"]["estimated"] is (reps != 1)


# --- query counts ----------------------------------------------------------------------------------------------------------

def test_query_counts_do_not_grow_with_history(client: TestClient, db: Session, alice: str, exercises: dict, scoped_engine: Engine) -> None:
    owner = user_id(db, "alice@example.com")
    squat, bench = exercises["shared"], exercises["shared2"]
    seen_counts: dict[str, list[int]] = {"records": [], "filtered": [], "progress": []}

    def measure() -> None:
        for label, path in (("records", "/progress/personal-records"),
                            ("filtered", f"/progress/personal-records?exercise_id={squat}"),
                            ("progress", f"/progress/exercises/{squat}?from=2026-01-01&to=2026-12-31")):  # range within the 366-day limit
            with recorded_statements(scoped_engine) as seen:
                assert call(client, alice, "GET", path).status_code == 200
            seen_counts[label].append(selects(seen))

    log(db, owner, D1, [(squat, "Back squat", [(5, "100")])])
    measure()
    for week in range(40):
        log(db, owner, D1 + timedelta(days=week + 1),
            [(squat, "Back squat", [(5, str(60 + n)) for n in range(5)]), (bench, "Bench press", [(8, "50")]),
             (None, f"Old {week % 7}", [(5, "20")])])
    measure()
    for label, (small, large) in seen_counts.items():
        assert small == large, (label, small, large)
    assert seen_counts["records"][0] <= 4 and seen_counts["filtered"][0] <= 5 and seen_counts["progress"][0] <= 5, seen_counts
