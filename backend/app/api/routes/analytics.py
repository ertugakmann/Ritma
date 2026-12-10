"""Workout frequency: completed sessions per week or month, from the stored local session date."""
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import Date, cast, func, select
from sqlalchemy.dialects.postgresql import aggregate_order_by, array_agg

from app.analytics import month_start, planned_streaks, week_start
from app.api.deps import CurrentUser, DbSession
from app.api.routes.progress import _invalid_range, _resolve_range as _day_range, _successful_sets, _today, session_local_date
from app.api.routes.workout_sessions import _duration_seconds
from app.models import ScheduleHistory, User, WorkoutSession
from app.schemas.analytics import (
    ExerciseVolume, ExerciseVolumeResponse, FrequencyBucket, Granularity, TrainingVolumeResponse, VolumeBucket,
    StreakResponse, WorkoutFrequencyResponse,
)

router = APIRouter(prefix="/analytics", tags=["analytics"])

DEFAULT_PERIODS = 12  # the current period and the 11 before it
MAX_PERIODS = 120


def _period_start(granularity: str, day: date) -> date:
    return week_start(day) if granularity == "week" else month_start(day)


def _next_period(granularity: str, start: date) -> date:
    if granularity == "week":
        return start + timedelta(days=7)
    return date(start.year + start.month // 12, start.month % 12 + 1, 1)


def _previous_period(granularity: str, start: date) -> date:
    return _period_start(granularity, start - timedelta(days=1))


def _resolve_range(user: User, granularity: str, start: date | None, end: date | None) -> tuple[date, date]:
    """Whole periods: `to` defaults to today in the user's timezone, `from` to 11 periods before
    the one containing `to`. Both are widened to the period's first and last day."""
    end = end or _today(user)
    if start is None:
        start = _period_start(granularity, end)
        for _ in range(DEFAULT_PERIODS - 1):
            start = _previous_period(granularity, start)
    if start > end:
        raise _invalid_range("from", "from must not be after to")
    first = _period_start(granularity, start)
    last = _next_period(granularity, _period_start(granularity, end)) - timedelta(days=1)
    periods, cursor = 0, first
    while cursor <= last:
        periods, cursor = periods + 1, _next_period(granularity, cursor)
        if periods > MAX_PERIODS:
            raise _invalid_range("from", f"The range may cover at most {MAX_PERIODS} {granularity}s")
    return first, last


@router.get("/workout-frequency", response_model=WorkoutFrequencyResponse, response_model_by_alias=True)
def workout_frequency(
    user: CurrentUser,
    db: DbSession,
    granularity: Annotated[Granularity, Query()] = "week",
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: Annotated[date | None, Query()] = None,
) -> WorkoutFrequencyResponse:
    """Only the user's completed sessions count, by their stored local date (never reinterpreted in
    the current timezone). Weeks start on Monday. Periods without sessions appear with zeros, and a
    session counts even when it has no logged sets."""
    first, last = _resolve_range(user, granularity, from_, to)
    local_date = session_local_date(user)
    period = cast(func.date_trunc(granularity, local_date), Date)
    rows = db.execute(
        select(period.label("period_start"), func.count().label("sessions"),
               func.coalesce(func.sum(_duration_seconds().element), 0).label("training_seconds"))
        .where(WorkoutSession.user_id == user.id, WorkoutSession.status == "completed",
               local_date >= first, local_date <= last)
        .group_by(period)
    ).all()
    found = {row.period_start: row for row in rows}

    buckets, cursor = [], first
    while cursor <= last:
        row = found.get(cursor)
        buckets.append(FrequencyBucket(
            period_start=cursor, sessions=row.sessions if row else 0,
            training_seconds=int(row.training_seconds) if row else 0,
        ))
        cursor = _next_period(granularity, cursor)
    return WorkoutFrequencyResponse(granularity=granularity, from_date=first, to_date=last, buckets=buckets)


@router.get("/training-volume", response_model=TrainingVolumeResponse, response_model_by_alias=True)
def training_volume(
    user: CurrentUser,
    db: DbSession,
    granularity: Annotated[Granularity, Query()] = "week",
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: Annotated[date | None, Query()] = None,
) -> TrainingVolumeResponse:
    """Weighted volume per week or month, with the same whole-period ranges as workout-frequency.
    Only the user's completed sessions count, by their stored local date; a set counts when
    reps >= 1 and weight > 0 (see TrainingVolumeResponse)."""
    first, last = _resolve_range(user, granularity, from_, to)
    c = _successful_sets(user, date_from=first, date_to=last).cte("sets").c
    period = cast(func.date_trunc(granularity, c.local_date), Date)
    rows = db.execute(
        select(period.label("period_start"), func.sum(c.reps * c.weight).label("volume"),
               func.count().label("weighted_sets"))
        .where(c.weighted)
        .group_by(period)
    ).all()
    found = {row.period_start: row for row in rows}

    buckets, cursor = [], first
    while cursor <= last:
        row = found.get(cursor)
        buckets.append(VolumeBucket(
            period_start=cursor, volume_kg=row.volume if row else Decimal(0), weighted_sets=row.weighted_sets if row else 0))
        cursor = _next_period(granularity, cursor)
    return TrainingVolumeResponse(
        granularity=granularity, from_date=first, to_date=last,
        total_volume_kg=sum((row.volume for row in rows), Decimal(0)), buckets=buckets,
    )


@router.get("/training-volume/exercises", response_model=ExerciseVolumeResponse, response_model_by_alias=True)
def training_volume_by_exercise(
    user: CurrentUser,
    db: DbSession,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: Annotated[date | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ExerciseVolumeResponse:
    """Weighted volume per exercise history group, largest first (then by lower-cased name). Groups
    are as in personal-records: a live exercise by id (its current name), a deleted one by
    lower(name_snapshot) with its latest stored name, never merged with a live exercise. Exercises
    with no weighted set in the range are not listed. The range defaults to 180 days ending today in
    the user's timezone (at most 366 days)."""
    start, end = _day_range(user, from_, to)
    c = _successful_sets(user, date_from=start, date_to=end).cte("sets").c
    volume = func.sum(c.reps * c.weight)
    latest_name = array_agg(aggregate_order_by(c.name, c.started_at.desc(), c.entry_id.desc()))[1]
    rows = db.execute(
        select(func.max(c.exercise_id).label("exercise_id"), latest_name.label("name"), volume.label("volume"),
               func.count().label("weighted_sets"), func.sum(volume).over().label("total"))  # total before LIMIT
        .where(c.weighted)
        .group_by(c.gkey)
        .order_by(volume.desc(), func.lower(func.max(c.name)), c.gkey)
        .limit(limit)
    ).all()
    return ExerciseVolumeResponse(
        from_date=start, to_date=end, total_volume_kg=rows[0].total if rows else Decimal(0),
        items=[ExerciseVolume(exercise_id=r.exercise_id, exercise_name=r.name, volume_kg=r.volume,
                              weighted_sets=r.weighted_sets) for r in rows],
    )


@router.get("/streak", response_model=StreakResponse)
def workout_streak(user: CurrentUser, db: DbSession) -> StreakResponse:
    """Current and longest streak of planned workout days, in the user's timezone (see StreakResponse).
    Two queries: the user's schedule changes (a handful of rows) and the distinct local dates of
    their completed planned sessions; the walk over the days happens in app.analytics."""
    schedule = db.execute(
        select(ScheduleHistory.effective_from, ScheduleHistory.weekdays)
        .where(ScheduleHistory.user_id == user.id)
        .order_by(ScheduleHistory.effective_from, ScheduleHistory.id)
    ).all()
    done = set(db.scalars(
        select(session_local_date(user).distinct())
        .where(WorkoutSession.user_id == user.id, WorkoutSession.status == "completed", WorkoutSession.is_planned)
    ).all())
    result = planned_streaks([(row.effective_from, row.weekdays) for row in schedule], done, _today(user))
    return StreakResponse(
        current_streak=result.current, longest_streak=result.longest, streak_start_date=result.current_start,
        last_workout_date=result.last_counted, tracking_since=schedule[0].effective_from if schedule else None,
    )
