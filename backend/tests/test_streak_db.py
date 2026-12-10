"""Planned-workout streaks against real PostgreSQL: `pytest -m integration`."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.api.routes import analytics
from app.models import ScheduleHistory, WorkoutSession
from tests.test_programme_schedule_db import (  # noqa: F401  (fixtures used by name)
    alice, bob, call, create_programme, exercises, put_schedule, recorded_statements, selects, user_id,
)
from tests.test_progress_db import log
from tests.test_workout_sessions_db import end, start

pytestmark = pytest.mark.integration

MON_WED_FRI = [0, 2, 4]
MONDAY = date(2026, 11, 30)


def streak(client: TestClient, token: str) -> dict:
    response = call(client, token, "GET", "/analytics/streak")
    assert response.status_code == 200, response.text
    return response.json()


def schedule(db: Session, owner: int, *changes: tuple[date, list[int]]) -> None:
    db.add_all([ScheduleHistory(user_id=owner, effective_from=day, weekdays=weekdays) for day, weekdays in changes])
    db.commit()


def planned(db: Session, owner: int, day: date, **kwargs) -> int:
    return log(db, owner, day, [], planned=True, **kwargs)


@pytest.fixture
def today(monkeypatch: pytest.MonkeyPatch) -> date:
    monkeypatch.setattr(analytics, "_today", lambda user: date(2026, 12, 9))  # a Wednesday
    return date(2026, 12, 9)


def test_no_history(client: TestClient, alice: str, today: date) -> None:
    assert streak(client, alice) == {"current_streak": 0, "longest_streak": 0, "streak_start_date": None,
                                     "last_workout_date": None, "tracking_since": None}


def test_streak_counts_planned_days_and_ignores_everything_else(
    client: TestClient, db: Session, alice: str, bob: str, today: date
) -> None:
    a, b = user_id(db, "alice@example.com"), user_id(db, "bob@example.com")
    schedule(db, a, (MONDAY, MON_WED_FRI))
    schedule(db, b, (MONDAY, MON_WED_FRI))
    planned(db, a, date(2026, 11, 30))                       # Mon
    planned(db, a, date(2026, 12, 2))                        # Wed
    planned(db, a, date(2026, 12, 4))                        # Fri
    planned(db, a, date(2026, 12, 4), hour=18)               # a second session the same day: still one day
    log(db, a, date(2026, 12, 3), [])                        # Thu: a manual session on a rest day changes nothing
    log(db, a, date(2026, 12, 7), [])                        # Mon: a manual session does not satisfy a planned day
    planned(db, a, date(2026, 12, 7), status="abandoned")    # abandoned and in-progress sessions don't count
    planned(db, a, date(2026, 12, 7), status="in_progress")
    for day in (date(2026, 11, 30), date(2026, 12, 2), date(2026, 12, 4), date(2026, 12, 7)):
        planned(db, b, day)                                   # another user's perfect streak
    # Monday 7 Dec was missed: the streak of 3 ended, and today (Wednesday) is still open.
    assert streak(client, alice) == {"current_streak": 0, "longest_streak": 3, "streak_start_date": None,
                                     "last_workout_date": "2026-12-04", "tracking_since": "2026-11-30"}
    assert streak(client, bob)["current_streak"] == 4
    planned(db, a, date(2026, 12, 7), hour=20)                # the missed Monday, done after all
    assert streak(client, alice) == {"current_streak": 4, "longest_streak": 4, "streak_start_date": "2026-11-30",
                                     "last_workout_date": "2026-12-07", "tracking_since": "2026-11-30"}
    planned(db, a, date(2026, 12, 9))                         # today's workout is counted as well
    assert streak(client, alice)["current_streak"] == 5


def test_a_rest_day_never_changes_the_count_and_today_is_not_yet_missed(client: TestClient, db: Session, alice: str, today: date) -> None:
    owner = user_id(db, "alice@example.com")
    schedule(db, owner, (date(2026, 12, 7), MON_WED_FRI))
    planned(db, owner, date(2026, 12, 7))
    # Tuesday the 8th is a rest day, and Wednesday the 9th (today) is planned but not done yet.
    assert streak(client, alice) == {"current_streak": 1, "longest_streak": 1, "streak_start_date": "2026-12-07",
                                     "last_workout_date": "2026-12-07", "tracking_since": "2026-12-07"}
    planned(db, owner, date(2026, 12, 8))  # a planned session on the rest day does not extend it
    assert streak(client, alice)["current_streak"] == 1
    planned(db, owner, date(2026, 12, 9))
    assert streak(client, alice)["current_streak"] == 2


def test_schedule_changes_apply_from_their_effective_date(client: TestClient, db: Session, alice: str, today: date) -> None:
    owner = user_id(db, "alice@example.com")
    schedule(db, owner, (MONDAY, MON_WED_FRI), (date(2026, 12, 7), [1, 3]))  # from Mon 7 Dec: Tue and Thu
    for day in (date(2026, 11, 30), date(2026, 12, 2), date(2026, 12, 4), date(2026, 12, 8)):
        planned(db, owner, day)
    # Monday the 7th is no longer planned; Thursday the 3rd... was a rest day. Tuesday the 8th done, today (Wed) is a rest day.
    assert streak(client, alice)["current_streak"] == 4
    schedule(db, owner, (date(2026, 12, 8), []))             # the plan is archived on Tuesday, after the workout
    assert streak(client, alice)["current_streak"] == 4  # Tuesday was planned when it was done: it keeps its credit
    planned(db, owner, date(2026, 12, 9))                    # Wednesday has no plan any more: a rest day, not counted
    assert streak(client, alice)["current_streak"] == 4


def test_the_stored_local_date_decides_the_day(client: TestClient, db: Session, alice: str, monkeypatch: pytest.MonkeyPatch) -> None:
    owner = user_id(db, "alice@example.com")
    monkeypatch.setattr(analytics, "_today", lambda user: date(2026, 7, 2))
    schedule(db, owner, (date(2026, 3, 23), [0]), (date(2026, 6, 29), [0, 3]))
    # 23:00 UTC on Sunday 29 March is already Monday 30 March in London (BST began that night).
    planned(db, owner, date(2026, 3, 29), hour=23, scheduled=date(2026, 3, 30))
    # Legacy row without a stored date: 23:00 UTC on Wednesday 1 July is Thursday 2 July in London.
    planned(db, owner, date(2026, 7, 1), hour=23, scheduled=None)
    body = streak(client, alice)
    assert (body["last_workout_date"], body["longest_streak"]) == ("2026-07-02", 1)  # 30 March and 2 July are far apart
    monkeypatch.setattr(analytics, "_today", lambda user: date(2026, 3, 30))
    assert streak(client, alice)["current_streak"] == 1  # counted on the 30th, not the 29th


def test_requires_authentication(client: TestClient) -> None:
    assert client.get("/analytics/streak").status_code == 401


def test_query_count_does_not_grow_with_history(client: TestClient, db: Session, alice: str, scoped_engine: Engine, today: date) -> None:
    owner = user_id(db, "alice@example.com")
    schedule(db, owner, (MONDAY, MON_WED_FRI))
    counts = []
    planned(db, owner, MONDAY)
    for _ in range(2):
        with recorded_statements(scoped_engine) as seen:
            assert call(client, alice, "GET", "/analytics/streak").status_code == 200
        counts.append(selects(seen))
        for day in range(2, 9):
            planned(db, owner, date(2026, 12, day))
    assert counts[0] == counts[1] <= 4, counts


# --- the programme lifecycle writes the history --------------------------------------------------------------------------

def history(engine: Engine, owner: int) -> list[tuple[date, list[int]]]:
    with Session(engine) as fresh:
        return [(r.effective_from, r.weekdays) for r in fresh.execute(
            select(ScheduleHistory).where(ScheduleHistory.user_id == owner)
            .order_by(ScheduleHistory.effective_from, ScheduleHistory.id)).scalars()]


def local_today() -> date:
    return datetime.now(ZoneInfo("Europe/London")).date()


def test_activate_edit_and_archive_append_to_the_history_in_order(
    client: TestClient, db: Session, alice: str, exercises: dict, scoped_engine: Engine
) -> None:
    owner = user_id(db, "alice@example.com")
    pid = create_programme(client, alice, "PPL")
    days = [{"day_of_week": 0, "name": "Mon", "exercises": []}, {"day_of_week": 3, "name": "Thu", "exercises": []}]
    assert put_schedule(client, alice, pid, days).status_code == 200
    assert history(scoped_engine, owner) == []                       # a draft's schedule is not a plan yet
    assert call(client, alice, "POST", f"/programmes/{pid}/activate").status_code == 200
    today = local_today()
    assert call(client, alice, "POST", f"/programmes/{pid}/activate").status_code == 200  # repeating changes nothing
    assert put_schedule(client, alice, pid, days[:1] + [{"day_of_week": 5, "name": "Sat", "exercises": []}]).status_code == 200
    assert call(client, alice, "POST", f"/programmes/{pid}/archive").status_code == 200
    # Every change of the day is kept, oldest first; nothing is overwritten.
    assert history(scoped_engine, owner) == [(today, [0, 3]), (today, [0, 5]), (today, [])]


def active_week(client: TestClient, token: str, name: str = "PPL", skip: int | None = None) -> tuple[int, int | None]:
    """An activated programme with every weekday planned (except `skip`); returns (programme id, today's day id)."""
    pid = create_programme(client, token, name)
    days = [{"day_of_week": w, "name": f"D{w}", "exercises": []} for w in range(7) if w != skip]
    response = put_schedule(client, token, pid, days)
    assert response.status_code == 200, response.text
    assert call(client, token, "POST", f"/programmes/{pid}/activate").status_code == 200
    day = next((d["id"] for d in response.json()["days"] if d["day_of_week"] == local_today().weekday()), None)
    return pid, day


def finish_planned_workout_today(client: TestClient, token: str, day_id: int) -> None:
    session_id = start(client, token, day_id).json()["id"]
    assert end(client, token, session_id).status_code == 200


def current(client: TestClient, token: str) -> tuple[int, int, str | None]:
    body = streak(client, token)
    return body["current_streak"], body["longest_streak"], body["streak_start_date"]


def test_archiving_after_todays_workout_keeps_it_counted(client: TestClient, alice: str) -> None:
    pid, day = active_week(client, alice)
    finish_planned_workout_today(client, alice, day)
    assert current(client, alice) == (1, 1, local_today().isoformat())
    assert call(client, alice, "POST", f"/programmes/{pid}/archive").status_code == 200
    assert current(client, alice) == (1, 1, local_today().isoformat())  # the day was planned when it was done


def test_editing_the_schedule_after_todays_workout_keeps_it_counted(client: TestClient, alice: str) -> None:
    pid, day = active_week(client, alice)
    finish_planned_workout_today(client, alice, day)
    without_today = [{"day_of_week": w, "name": f"D{w}", "exercises": []} for w in range(7) if w != local_today().weekday()]
    assert put_schedule(client, alice, pid, without_today).status_code == 200
    assert current(client, alice) == (1, 1, local_today().isoformat())
    assert put_schedule(client, alice, pid, []).status_code == 200  # even an empty plan
    assert current(client, alice) == (1, 1, local_today().isoformat())


def test_switching_programmes_on_the_same_day_keeps_the_workout_counted(client: TestClient, alice: str, scoped_engine: Engine, db: Session) -> None:
    first, day = active_week(client, alice, "A")
    finish_planned_workout_today(client, alice, day)
    assert call(client, alice, "POST", f"/programmes/{first}/archive").status_code == 200
    second, _ = active_week(client, alice, "B", skip=(local_today().weekday() + 3) % 7)
    assert current(client, alice) == (1, 1, local_today().isoformat())
    owner = user_id(db, "alice@example.com")
    assert [weekdays for _, weekdays in history(scoped_engine, owner)] == [
        list(range(7)), [], [w for w in range(7) if w != (local_today().weekday() + 3) % 7]]


# --- pinned dates: missed days, same-day changes and rest days ---------------------------------------------------------------

def test_a_planned_day_left_in_the_plan_and_skipped_is_still_missed(client: TestClient, db: Session, alice: str, today: date) -> None:
    owner = user_id(db, "alice@example.com")
    # The plan is re-saved unchanged on Monday the 7th, which was never done: a genuinely missed day.
    schedule(db, owner, (MONDAY, MON_WED_FRI), (date(2026, 12, 7), MON_WED_FRI))
    for day in (date(2026, 11, 30), date(2026, 12, 2), date(2026, 12, 4)):
        planned(db, owner, day)
    assert streak(client, alice)["current_streak"] == 0
    assert streak(client, alice)["longest_streak"] == 3


def test_a_day_removed_before_it_was_done_is_not_a_miss(client: TestClient, db: Session, alice: str, today: date) -> None:
    owner = user_id(db, "alice@example.com")
    schedule(db, owner, (MONDAY, MON_WED_FRI), (date(2026, 12, 7), []), (date(2026, 12, 7), [2, 4]))  # Monday dropped on Monday
    for day in (date(2026, 11, 30), date(2026, 12, 2), date(2026, 12, 4)):
        planned(db, owner, day)
    assert current(client, alice) == (3, 3, "2026-11-30")  # Monday the 7th is neutral, today (Wednesday) is still open


def test_a_day_planned_and_done_stays_counted_whatever_the_later_changes_of_that_day(client: TestClient, db: Session, alice: str, today: date) -> None:
    owner = user_id(db, "alice@example.com")
    schedule(db, owner, (MONDAY, MON_WED_FRI), (date(2026, 12, 2), []), (date(2026, 12, 2), [3]), (date(2026, 12, 2), []))
    for day in (date(2026, 11, 30), date(2026, 12, 2)):
        planned(db, owner, day)
    assert current(client, alice) == (2, 2, "2026-11-30")  # Wednesday was planned when it began and was done
    planned(db, owner, date(2026, 12, 3))                  # Thursday was never in force after the plan ended: a rest day
    assert streak(client, alice)["current_streak"] == 2


def test_changes_are_not_retroactive(client: TestClient, db: Session, alice: str, today: date) -> None:
    owner = user_id(db, "alice@example.com")
    schedule(db, owner, (MONDAY, MON_WED_FRI), (date(2026, 12, 7), [1]))  # from the 7th: Tuesday only
    for day in (date(2026, 11, 30), date(2026, 12, 2), date(2026, 12, 4), date(2026, 12, 8)):
        planned(db, owner, day)
    assert current(client, alice) == (4, 4, "2026-11-30")  # the earlier Wednesday and Friday were planned when they happened


def test_a_planned_session_stays_planned_after_its_programme_is_deleted(
    client: TestClient, db: Session, alice: str, scoped_engine: Engine
) -> None:
    pid = create_programme(client, alice, "PPL")
    days = [{"day_of_week": weekday, "name": f"D{weekday}", "exercises": []} for weekday in range(7)]
    response = put_schedule(client, alice, pid, days)
    day_id = next(d["id"] for d in response.json()["days"] if d["day_of_week"] == local_today().weekday())
    assert call(client, alice, "POST", f"/programmes/{pid}/activate").status_code == 200
    session_id = start(client, alice, day_id).json()["id"]
    assert end(client, alice, session_id).status_code == 200
    body = streak(client, alice)
    assert (body["current_streak"], body["longest_streak"], body["tracking_since"]) == (1, 1, local_today().isoformat())
    # A manual session is not planned, whatever else is going on.
    manual = start(client, alice).json()["id"]
    assert end(client, alice, manual).status_code == 200
    assert streak(client, alice)["current_streak"] == 1

    assert call(client, alice, "POST", f"/programmes/{pid}/archive").status_code == 200
    assert call(client, alice, "DELETE", f"/programmes/{pid}").status_code == 204
    with Session(scoped_engine) as fresh:
        rows = {s.id: (s.programme_day_id, s.is_planned) for s in fresh.scalars(select(WorkoutSession))}
    assert rows == {session_id: (None, True), manual: (None, False)}  # the link is gone, the flag stays
