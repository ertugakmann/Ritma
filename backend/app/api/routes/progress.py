"""Personal records and per-exercise performance history, derived from logged sets.

Only the user's completed sessions count. A set counts when it has reps >= 1 (reps 0 is a failed
attempt, NULL reps is unknown); `workout_sets.completed_at` is never used. The rules are the
ones in app.analytics, expressed in SQL so PostgreSQL does the ranking and only the winning sets
reach Python (the SQL and the helpers are cross-checked by the PostgreSQL tests).
"""
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Path, Query
from fastapi.exceptions import RequestValidationError
from sqlalchemy import (
    ColumnElement, Date, Numeric, Select, String, and_, case, cast, false, func, literal_column, or_, select, true,
)

from app.analytics import MAX_ESTIMATE_REPS, estimated_one_rep_max
from app.api.deps import CurrentUser, DbSession
from app.api.routes.exercises import _get_visible  # the shared "visible or 404" lookup
from app.api.routes.workout_sessions import _duration_seconds
from app.models import Exercise, User, WorkoutSession, WorkoutSessionExercise, WorkoutSet
from app.schemas.programme import MAX_ID
from app.schemas.progress import (
    BodyweightRecord, ExerciseProgressResponse, OneRepMax, PersonalRecordItem, PersonalRecordsResponse,
    ProgressPoint, ProgressSummaryResponse, WeightRecord,
)

router = APIRouter(prefix="/progress", tags=["progress"])

DEFAULT_RANGE_DAYS = 180  # "from" defaults to this many days ending at "to" (inclusive)
MAX_RANGE_DAYS = 366  # inclusive: from..to may cover at most this many calendar days

ExerciseId = Annotated[int, Path(gt=0, le=MAX_ID)]
Entry = WorkoutSessionExercise


def _today(user: User) -> date:
    """Today's date in the user's timezone (never the client's clock)."""
    return datetime.now(ZoneInfo(user.timezone)).date()


def session_local_date(user: User) -> ColumnElement[date]:
    """The session's calendar date for analytics: the stored local date, else (legacy rows) the
    start time in the user's timezone. Shared by every analytics query."""
    return func.coalesce(
        WorkoutSession.scheduled_date, cast(func.timezone(user.timezone, WorkoutSession.started_at), Date)
    )


def _successful_sets(
    user: User, *, exercise_id: int | None = None, date_from: date | None = None, date_to: date | None = None
) -> Select:
    """Every successful set (reps >= 1) of the user's completed sessions, with what the rankings need.

    - local_date: the session's stored local date, else the start time in the user's timezone;
    - weighted: weight > 0 (otherwise the set is unweighted: NULL or 0 weight);
    - estimate: the 1RM value used for ranking, mirroring app.analytics.estimated_one_rep_max
      (1 to 12 reps, weighted; a single rep is the weight itself; round() is half-up for positives);
    - gkey: the exercise's history group. A live exercise is grouped by id; an orphaned entry
      (exercise deleted) only by lower(name_snapshot), so it never merges with a live exercise.
    """
    weight, reps = WorkoutSet.weight, WorkoutSet.reps
    local_date = session_local_date(user)
    weighted = case((weight > 0, true()), else_=false())
    estimate = case((
        and_(weight > 0, reps <= MAX_ESTIMATE_REPS),
        func.round(cast(case((reps == 1, weight), else_=weight * (30 + reps) / 30), Numeric), 2),
    ))
    # Typed literals (not bound parameters) so PostgreSQL never has to guess a parameter's type.
    group_key = case(
        (Entry.exercise_id.is_not(None), literal_column("'e'", String) + cast(Entry.exercise_id, String)),
        else_=literal_column("'n'", String) + func.lower(Entry.name_snapshot),
    )
    statement = (
        select(
            group_key.label("gkey"),
            Entry.exercise_id.label("exercise_id"),
            func.coalesce(Exercise.name, Entry.name_snapshot).label("name"),
            WorkoutSession.id.label("session_id"),
            WorkoutSession.started_at.label("started_at"),
            local_date.label("local_date"),
            Entry.id.label("entry_id"),
            WorkoutSet.set_number.label("set_number"),
            reps.label("reps"),
            weight.label("weight"),
            weighted.label("weighted"),
            estimate.label("estimate"),
        )
        .select_from(WorkoutSet)
        .join(Entry, Entry.id == WorkoutSet.workout_session_exercise_id)
        .join(WorkoutSession, WorkoutSession.id == Entry.workout_session_id)
        # The exercise must be visible to the user (shared or their own); orphaned entries have none.
        .outerjoin(Exercise, and_(Exercise.id == Entry.exercise_id, or_(Exercise.user_id.is_(None), Exercise.user_id == user.id)))
        .where(
            WorkoutSession.user_id == user.id,
            WorkoutSession.status == "completed",
            reps >= 1,
            or_(Entry.exercise_id.is_(None), Exercise.id.is_not(None)),
        )
    )
    if exercise_id is not None:
        statement = statement.where(Entry.exercise_id == exercise_id)
    if date_from is not None:
        statement = statement.where(local_date >= date_from)
    if date_to is not None:
        statement = statement.where(local_date <= date_to)
    return statement


def _one_rep_max(weight: Decimal, reps: int, day: date) -> OneRepMax | None:
    value = estimated_one_rep_max(weight, reps)
    if value is None:
        return None
    return OneRepMax(value=value, source_weight=weight, source_reps=reps, date=day, estimated=reps != 1)


def _build_items(rows) -> list[PersonalRecordItem]:
    """Turn the winning rows (already in group order) into one item per group."""
    groups: dict[str, dict] = {}
    for row in rows:
        group = groups.setdefault(row["gkey"], {"exercise_id": row["exercise_id"], "name": None})
        if row["rn_latest"] == 1:
            group["name"] = row["name"]
        day = row["local_date"]
        if row["weighted"]:
            record = WeightRecord(weight=row["weight"], reps=row["reps"], date=day)
            if row["rn_weight"] == 1:
                group["heaviest_weight"] = record
            if row["rn_reps"] == 1:
                group["best_reps_at_weight"] = record
        elif row["rn_reps"] == 1:
            group["bodyweight_best_reps"] = BodyweightRecord(reps=row["reps"], date=day)
        if row["estimate"] is not None and row["rn_estimate"] == 1:
            group["estimated_1rm"] = _one_rep_max(row["weight"], row["reps"], day)
    return [
        PersonalRecordItem(
            exercise_id=g["exercise_id"], exercise_name=g["name"],
            heaviest_weight=g.get("heaviest_weight"), best_reps_at_weight=g.get("best_reps_at_weight"),
            bodyweight_best_reps=g.get("bodyweight_best_reps"), estimated_1rm=g.get("estimated_1rm"),
        )
        for g in groups.values()
    ]


@router.get("/personal-records", response_model=PersonalRecordsResponse)
def personal_records(
    user: CurrentUser,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    exercise_id: Annotated[int | None, Query(gt=0, le=MAX_ID)] = None,
) -> PersonalRecordsResponse:
    """One item per exercise history group, with its records (each null when no set qualifies).

    Groups are ordered by their latest successful set (local date, then started_at, then session
    id, newest first), then by lower(name) and exercise id; `limit` counts groups. Within a group
    every record is decided by: higher value, then earlier local date, earlier started_at, lower
    session id, lower set number (then lower entry id, for duplicate entries in one session).
    With `exercise_id`, only that live exercise (404 if missing or someone else's).
    """
    if exercise_id is not None:
        _get_visible(db, user, exercise_id)

    sets = _successful_sets(user, exercise_id=exercise_id).cte("sets")
    c = sets.c
    ties = [c.local_date.asc(), c.started_at.asc(), c.session_id.asc(), c.set_number.asc(), c.entry_id.asc()]
    ranked = select(
        sets,
        func.row_number().over(
            partition_by=c.gkey,
            order_by=[c.local_date.desc(), c.started_at.desc(), c.session_id.desc(), c.entry_id.desc(), c.set_number.desc()],
        ).label("rn_latest"),
        # Partitioned by `weighted` so weighted and unweighted sets are never ranked against each other.
        func.row_number().over(
            partition_by=[c.gkey, c.weighted], order_by=[c.weight.desc().nulls_last(), *ties]
        ).label("rn_weight"),
        func.row_number().over(partition_by=[c.gkey, c.weighted], order_by=[c.reps.desc(), *ties]).label("rn_reps"),
        func.row_number().over(
            partition_by=[c.gkey, c.estimate.is_not(None)], order_by=[c.estimate.desc().nulls_last(), *ties]
        ).label("rn_estimate"),
    ).cte("ranked")
    r = ranked.c
    groups = (
        select(
            r.gkey,
            func.row_number().over(
                order_by=[r.local_date.desc(), r.started_at.desc(), r.session_id.desc(),
                          func.lower(r.name).asc(), r.exercise_id.asc().nulls_last(), r.gkey.asc()]
            ).label("group_order"),
        )
        .where(r.rn_latest == 1)
        .cte("groups")
    )
    statement = (
        select(ranked, groups.c.group_order)
        .join(groups, groups.c.gkey == r.gkey)
        .where(
            groups.c.group_order <= limit,
            or_(
                r.rn_latest == 1,
                and_(r.weighted, r.rn_weight == 1),
                r.rn_reps == 1,
                and_(r.estimate.is_not(None), r.rn_estimate == 1),
            ),
        )
        .order_by(groups.c.group_order, r.rn_latest)
    )
    rows = db.execute(statement).mappings().all()
    return PersonalRecordsResponse(items=_build_items(rows))


def _invalid_range(field: str, message: str) -> RequestValidationError:
    return RequestValidationError([{"loc": ("query", field), "msg": message, "type": "value_error"}])


def _resolve_range(user: User, start: date | None, end: date | None) -> tuple[date, date]:
    """`to` defaults to today in the user's timezone, `from` to 180 days ending at `to`."""
    end = end or _today(user)
    start = start or end - timedelta(days=DEFAULT_RANGE_DAYS - 1)
    if start > end:
        raise _invalid_range("from", "from must not be after to")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise _invalid_range("from", f"The date range may cover at most {MAX_RANGE_DAYS} days")
    return start, end


@router.get("/exercises/{exercise_id}", response_model=ExerciseProgressResponse, response_model_by_alias=True)
def exercise_progress(
    exercise_id: ExerciseId,
    user: CurrentUser,
    db: DbSession,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: Annotated[date | None, Query()] = None,
) -> ExerciseProgressResponse:
    """One point per completed session in which the exercise has successful sets, oldest first
    (local date, started_at, session id). A session's entries of the exercise are merged; two
    sessions on one date stay separate. The range is by the stored local session date."""
    exercise = _get_visible(db, user, exercise_id)
    start, end = _resolve_range(user, from_, to)

    sets = _successful_sets(user, exercise_id=exercise_id, date_from=start, date_to=end).cte("sets")
    c = sets.c
    best_estimate = (
        select(
            c.session_id, c.weight, c.reps,
            func.row_number().over(
                partition_by=c.session_id, order_by=[c.estimate.desc(), c.entry_id.asc(), c.set_number.asc()]
            ).label("rn"),
        )
        .where(c.estimate.is_not(None))
        .cte("best_estimate")
    )
    per_session = (
        select(
            c.session_id, c.started_at, c.local_date,
            func.max(c.weight).filter(c.weighted).label("top_weight"),
            func.max(c.reps).label("best_reps"),
            func.count().label("total_sets"),
            func.sum(c.reps * c.weight).filter(c.weighted).label("volume"),
        )
        .group_by(c.session_id, c.started_at, c.local_date)
        .cte("per_session")
    )
    p, b = per_session.c, best_estimate.c
    statement = (
        select(p, b.weight.label("estimate_weight"), b.reps.label("estimate_reps"))
        .outerjoin(best_estimate, and_(b.session_id == p.session_id, b.rn == 1))
        .order_by(p.local_date, p.started_at, p.session_id)
    )
    points = [
        ProgressPoint(
            date=row["local_date"], session_id=row["session_id"], top_weight=row["top_weight"],
            best_reps=row["best_reps"], total_sets=row["total_sets"], volume_kg=row["volume"],
            estimated_1rm=(
                None if row["estimate_reps"] is None
                else _one_rep_max(row["estimate_weight"], row["estimate_reps"], row["local_date"])
            ),
        )
        for row in db.execute(statement).mappings().all()
    ]
    return ExerciseProgressResponse(
        exercise_id=exercise.id, exercise_name=exercise.name, from_date=start, to_date=end, points=points
    )


@router.get("/summary", response_model=ProgressSummaryResponse)
def progress_summary(user: CurrentUser, db: DbSession) -> ProgressSummaryResponse:
    """Totals over the user's completed sessions (in-progress and abandoned ones never count)."""
    local_date = session_local_date(user)
    total, seconds, last_date = db.execute(
        select(func.count(), func.coalesce(func.sum(_duration_seconds().element), 0), func.max(local_date))
        .where(WorkoutSession.user_id == user.id, WorkoutSession.status == "completed")
    ).one()
    groups = _successful_sets(user).cte("sets")
    tracked = db.scalar(select(func.count(func.distinct(groups.c.gkey))))
    seconds = int(seconds)
    average = None if total == 0 else (2 * seconds + total) // (2 * total)  # half up, integer arithmetic
    return ProgressSummaryResponse(
        total_completed_sessions=total, total_training_seconds=seconds, average_duration_seconds=average,
        last_session_date=last_date, exercises_with_records=tracked,
    )
