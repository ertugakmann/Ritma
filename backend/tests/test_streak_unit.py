"""Planned-workout streaks without a database: the pure streak walk, the endpoint's shape and scope,
and which programme actions write schedule history. Real queries, the migration and end-to-end
behaviour are covered in test_streak_db.py."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.analytics import StreakResult, planned_streaks
from app.api.deps import get_current_user
from app.api.routes import analytics
from app.db.session import get_db
from app.models import ScheduleHistory
from app.main import create_app
from tests.test_programme_lifecycle_unit import LifecycleSession, post
from tests.test_programme_schedule_unit import ScheduleSession, existing_programme, planned, put
from tests.test_programmes_unit import ORIGIN, USER, programme, sql

MON_WED_FRI = [0, 2, 4]


def d(day: int, month: int = 12) -> date:  # 2026: 30 Nov is a Monday
    return date(2026, month, day)


def streaks(schedule, done, today) -> tuple[int, int, date | None, date | None]:
    r = planned_streaks(schedule, set(done), today)
    return r.current, r.longest, r.current_start, r.last_counted


# --- the pure walk ---------------------------------------------------------------------------------------------

def test_no_schedule_means_no_streak() -> None:
    assert planned_streaks([], {d(1)}, d(10)) == StreakResult(0, 0, None, None)


def test_one_planned_day_done() -> None:
    assert streaks([(d(30, 11), MON_WED_FRI)], [d(30, 11)], d(30, 11)) == (1, 1, d(30, 11), d(30, 11))


def test_rest_days_neither_break_nor_extend_the_streak() -> None:
    done = [d(30, 11), d(2), d(4)]  # Mon, Wed, Fri; Tue and Thu are rest days
    assert streaks([(d(30, 11), MON_WED_FRI)], done, d(4)) == (3, 3, d(30, 11), d(4))
    assert streaks([(d(30, 11), MON_WED_FRI)], done, d(6)) == (3, 3, d(30, 11), d(4))  # the weekend changes nothing


def test_a_planned_session_on_a_rest_day_does_not_count() -> None:
    assert streaks([(d(30, 11), [0])], [d(1)], d(1)) == (0, 0, None, None)  # Tuesday is a rest day


def test_a_missed_planned_day_ends_the_streak_and_the_longest_is_kept() -> None:
    done = [d(2, 11), d(4, 11), d(6, 11), d(9, 11), d(13, 11)]  # Nov 11 (Wed) missed
    assert streaks([(d(2, 11), MON_WED_FRI)], done, d(13, 11)) == (1, 4, d(13, 11), d(13, 11))


def test_today_is_open_until_it_has_passed() -> None:
    schedule = [(d(30, 11), MON_WED_FRI)]
    assert streaks(schedule, [d(30, 11), d(2)], d(4)) == (2, 2, d(30, 11), d(2))  # Friday not done yet: still alive
    assert streaks(schedule, [d(30, 11), d(2)], d(5)) == (0, 2, None, d(2))        # Saturday: Friday was missed


def test_a_streak_never_started_and_a_missed_first_day() -> None:
    assert streaks([(d(30, 11), [0])], [], d(1)) == (0, 0, None, None)
    assert streaks([(d(30, 11), [0])], [], d(30, 11)) == (0, 0, None, None)  # nothing missed yet


def test_schedule_changes_apply_from_their_effective_date() -> None:
    schedule = [(d(30, 11), [0, 2, 4]), (d(7), [1, 3])]  # from Mon 7 Dec: Tue and Thu instead
    done = [d(30, 11), d(2), d(4), d(8), d(10)]
    assert streaks(schedule, done, d(10)) == (5, 5, d(30, 11), d(10))  # Monday the 7th is no longer planned
    assert streaks(schedule, [d(30, 11), d(2), d(4), d(10)], d(10))[0] == 1  # Tuesday 8th missed


def test_a_period_without_a_plan_misses_nothing() -> None:
    schedule = [(d(30, 11), [0]), (d(1), [])]  # archived: no weekdays
    assert streaks(schedule, [d(30, 11)], d(20)) == (1, 1, d(30, 11), d(30, 11))


def test_dates_before_the_first_schedule_are_ignored_and_a_future_start_gives_nothing() -> None:
    assert streaks([(d(7), [0])], [d(30, 11), d(7)], d(7)) == (1, 1, d(7), d(7))
    assert streaks([(d(20), [0])], [d(20)], d(10)) == (0, 0, None, None)


def test_one_date_counts_once_however_many_sessions_it_had() -> None:
    # `done` is a set of dates, so two sessions on a day are one entry.
    assert streaks([(d(30, 11), [0])], {d(30, 11), d(30, 11)}, d(30, 11))[0] == 1


# --- several changes on one date (a later change must not rewrite the date) --------------------------------------------

def test_a_done_planned_day_still_counts_when_the_plan_is_archived_later_that_day() -> None:
    schedule = [(d(30, 11), [0]), (d(30, 11), [])]  # planned Monday, then archived the same Monday
    assert streaks(schedule, [d(30, 11)], d(30, 11)) == (1, 1, d(30, 11), d(30, 11))
    assert streaks(schedule, [d(30, 11)], d(10)) == (1, 1, d(30, 11), d(30, 11))  # and later on


def test_a_done_planned_day_still_counts_when_the_day_is_edited_out_later_that_day() -> None:
    schedule = [(d(30, 11), [0, 2]), (d(2), [2]), (d(2), [4])]  # Wednesday planned, done, then changed to Friday
    assert streaks(schedule, [d(30, 11), d(2), d(4)], d(4)) == (3, 3, d(30, 11), d(4))


def test_switching_programmes_on_one_day_keeps_the_days_credit() -> None:
    schedule = [(d(30, 11), [0, 2]), (d(2), []), (d(2), [1, 3])]  # on Wednesday: archive A (Mon, Wed), activate B (Tue, Thu)
    assert streaks(schedule, [d(30, 11), d(2), d(3)], d(3)) == (3, 3, d(30, 11), d(3))  # Wednesday done under A still counts
    assert streaks(schedule, [d(30, 11), d(3)], d(3)) == (2, 2, d(30, 11), d(3))        # an undone Wednesday was switched away: no miss


def test_removing_a_planned_day_before_doing_it_misses_nothing_but_leaving_it_does() -> None:
    base = [(d(30, 11), MON_WED_FRI)]
    done = [d(30, 11), d(2), d(4)]
    removed = base + [(d(7), []), (d(7), [2, 4])]       # Monday dropped during Monday, never done
    assert streaks(removed, done, d(9)) == (3, 3, d(30, 11), d(4))  # today (Wed) is still open
    assert streaks(base + [(d(7), MON_WED_FRI)], done, d(9)) == (0, 3, None, d(4))  # same plan, skipped: missed


def test_a_day_added_later_and_skipped_is_missed_once_it_has_passed() -> None:
    schedule = [(d(30, 11), [0]), (d(1), [0, 1])]  # Tuesday gets planned during Tuesday itself
    assert streaks(schedule, [d(30, 11)], d(1)) == (1, 1, d(30, 11), d(30, 11))      # still open that day
    assert streaks(schedule, [d(30, 11)], d(2)) == (0, 1, None, d(30, 11))           # skipped: missed once it has passed
    assert streaks(schedule, [d(30, 11), d(1)], d(2)) == (2, 2, d(30, 11), d(1))     # done: counts


def test_same_day_changes_apply_in_order_and_a_rest_day_stays_neutral() -> None:
    schedule = [(d(30, 11), [0]), (d(1), [1]), (d(1), [])]  # Tuesday planned then dropped again, never done
    assert streaks(schedule, [d(30, 11)], d(8)) == (1, 1, d(30, 11), d(30, 11))
    # A session on Tuesday (credited by the intra-day plan) counts; the same session on Wednesday would not.
    assert streaks(schedule, [d(30, 11), d(1)], d(8))[0] == 2
    assert streaks(schedule, [d(30, 11), d(2)], d(8))[0] == 1


def test_earlier_dates_keep_the_schedule_that_applied_to_them() -> None:
    # Wednesday the 2nd was planned and done; changing the plan on the 7th must not touch it.
    schedule = [(d(30, 11), MON_WED_FRI), (d(7), [1])]
    assert streaks(schedule, [d(30, 11), d(2), d(4)], d(6)) == (3, 3, d(30, 11), d(4))


# --- the endpoint -------------------------------------------------------------------------------------------------

class FakeDb:
    def __init__(self, schedule=(), done=()) -> None:
        self.schedule, self.done, self.statements = list(schedule), list(done), []

    def execute(self, statement):
        self.statements.append(statement)
        return SimpleNamespace(all=lambda: self.schedule)

    def scalars(self, statement):
        self.statements.append(statement)
        return SimpleNamespace(all=lambda: self.done)


def streak(db: FakeDb | None, *, signed_in: bool = True):
    app = create_app()
    if db is not None:
        app.dependency_overrides[get_db] = lambda: db
    if signed_in:
        app.dependency_overrides[get_current_user] = lambda: USER
    return TestClient(app, raise_server_exceptions=False).get("/analytics/streak", headers=ORIGIN)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(analytics, "_today", lambda user: d(10))


def test_requires_a_session() -> None:
    db = FakeDb()
    assert streak(db, signed_in=False).status_code == 401 and db.statements == []


def test_streak_response() -> None:
    db = FakeDb([SimpleNamespace(effective_from=d(30, 11), weekdays=MON_WED_FRI)], [d(30, 11), d(2), d(4), d(7), d(9)])
    assert streak(db).json() == {"current_streak": 5, "longest_streak": 5, "streak_start_date": "2026-11-30",
                                 "last_workout_date": "2026-12-09", "tracking_since": "2026-11-30"}


def test_a_user_who_never_had_an_active_programme() -> None:
    assert streak(FakeDb()).json() == {"current_streak": 0, "longest_streak": 0, "streak_start_date": None,
                                       "last_workout_date": None, "tracking_since": None}


def test_both_queries_are_user_scoped_and_the_done_dates_are_completed_planned_sessions() -> None:
    db = FakeDb()
    streak(db)
    schedule_sql, schedule_params = sql(db.statements[0])
    done_sql, done_params = sql(db.statements[1])
    assert "schedule_history.user_id" in schedule_sql and USER.id in schedule_params.values()
    assert "workout_sessions.user_id" in done_sql and USER.id in done_params.values()
    assert "completed" in done_params.values() and "workout_sessions.is_planned" in done_sql
    assert "DISTINCT" in done_sql


# --- schedule history is written when (and only when) the active schedule changes ------------------------------------

def history_writes(session) -> list[dict]:
    return [{"user_id": row.user_id, "effective_from": row.effective_from, "weekdays": row.weekdays}
            for row in session.added if isinstance(row, ScheduleHistory)]


def local_today() -> set[date]:  # either side of a midnight that passes mid-test
    now = datetime.now(ZoneInfo(USER.timezone))
    return {now.date(), (now - timedelta(seconds=5)).date()}


def test_activating_records_the_programmes_weekdays_from_today() -> None:
    session = LifecycleSession(found=programme(status="draft"))
    session.rows = [0, 2, 4]
    assert post(session, "/programmes/5/activate").status_code == 200
    [write] = history_writes(session)
    assert write["weekdays"] == [0, 2, 4] and write["user_id"] == USER.id and write["effective_from"] in local_today()


def test_archiving_records_an_empty_plan() -> None:
    session = LifecycleSession(found=programme(status="active"))
    assert post(session, "/programmes/5/archive").status_code == 200
    [write] = history_writes(session)
    assert write["weekdays"] == []


@pytest.mark.parametrize(("action", "status"), [("activate", "active"), ("archive", "archived")])
def test_repeating_a_lifecycle_action_writes_nothing(action: str, status: str) -> None:
    session = LifecycleSession(found=programme(status=status))
    assert post(session, f"/programmes/5/{action}").status_code == 200
    assert history_writes(session) == []


def test_saving_the_schedule_of_the_active_programme_records_it_but_a_draft_does_not() -> None:
    body = {"days": [{"day_of_week": 4, "name": "Fri", "exercises": [planned(1)]}, {"day_of_week": 1, "name": "Tue", "exercises": []}]}
    active = ScheduleSession(found=existing_programme("active"))
    assert put(active, body).status_code == 200
    [write] = history_writes(active)
    assert write["weekdays"] == [1, 4]
    draft = ScheduleSession(found=existing_programme("draft"))
    assert put(draft, body).status_code == 200
    assert history_writes(draft) == []
