from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Path, status
from fastapi.exceptions import RequestValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.api.deps import CurrentUser, DbSession
from app.models import Exercise, Programme, ProgrammeDay, ProgrammeExercise, ScheduleHistory, User
from app.schemas.programme import (
    ProgrammeCreate,
    ProgrammeDetailResponse,
    ProgrammeResponse,
    ProgrammeUpdate,
    ScheduleUpdate,
)

router = APIRouter(prefix="/programmes", tags=["programmes"])

MAX_ID = 2_147_483_647  # programmes.id is a PostgreSQL integer; larger values would be a DB error

ProgrammeId = Annotated[int, Path(gt=0, le=MAX_ID)]

ONE_ACTIVE_INDEX = "uq_programmes_one_active_per_user"
UNIQUE_VIOLATION = "23505"  # SQLSTATE
ANOTHER_ACTIVE = "Another programme is already active"


def _record_active_schedule(db: Session, user: User, weekdays: Collection[int]) -> None:
    """Append the user's planned weekdays, effective today in their timezone, for streaks. Called
    inside the request's transaction, with the programme row locked, whenever the active schedule
    changes. Rows are never replaced: several changes on one day are all kept, in order, so a later
    change cannot erase what was planned earlier that day. No weekdays = no active plan."""
    today = datetime.now(ZoneInfo(user.timezone)).date()
    db.add(ScheduleHistory(user_id=user.id, effective_from=today, weekdays=sorted(weekdays)))


def _get_owned(
    db: Session, user: User, programme_id: int, *, lock: bool = False, with_schedule: bool = False
) -> Programme:
    """The user's programme, or 404 (the same answer whether it does not exist or belongs
    to someone else). Every lookup goes through here, so the owner filter is never missed.

    lock=True takes a row lock (SELECT ... FOR UPDATE) until the transaction ends, so a
    concurrent request changing the same programme waits and then sees the result: if it
    was deleted meanwhile, this finds nothing and the caller gets a clean 404.

    with_schedule=True also loads the days and their planned exercises with a fixed number
    of queries (no N+1): one per collection, each planned exercise joined to its exercise.
    The relationships' own order_by gives days by weekday and exercises by position.
    """
    statement = select(Programme).where(Programme.id == programme_id, Programme.user_id == user.id)
    if lock:
        statement = statement.with_for_update()
    if with_schedule:
        statement = statement.options(
            selectinload(Programme.days)
            .selectinload(ProgrammeDay.exercises)
            .joinedload(ProgrammeExercise.exercise)
        )
    programme = db.scalar(statement)
    if programme is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Programme not found")
    return programme


@router.get("", response_model=list[ProgrammeResponse])
def list_programmes(user: CurrentUser, db: DbSession) -> Sequence[Programme]:
    """The user's programmes, newest first."""
    statement = (
        select(Programme)
        .where(Programme.user_id == user.id)
        .order_by(Programme.created_at.desc(), Programme.id.desc())
    )
    return db.scalars(statement).all()


@router.get("/{programme_id}", response_model=ProgrammeDetailResponse)
def get_programme(programme_id: ProgrammeId, user: CurrentUser, db: DbSession) -> Programme:
    """The programme with its weekly schedule. The list endpoint stays a summary."""
    return _get_owned(db, user, programme_id, with_schedule=True)


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ProgrammeResponse)
def create_programme(body: ProgrammeCreate, user: CurrentUser, db: DbSession) -> Programme:
    # Owner and status are decided here, never by the client (the schema forbids both).
    programme = Programme(user_id=user.id, name=body.name, status="draft")
    db.add(programme)
    db.flush()
    db.refresh(programme)  # the database sets created_at and updated_at; read inside the transaction
    db.commit()
    return programme


@router.patch("/{programme_id}", response_model=ProgrammeResponse)
def update_programme(
    programme_id: ProgrammeId, body: ProgrammeUpdate, user: CurrentUser, db: DbSession
) -> Programme:
    """Rename. `{}` changes nothing; the status is never changed here."""
    programme = _get_owned(db, user, programme_id, lock=True)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(programme, field, value)
    db.flush()
    # Read updated_at (set by the database on a real change) while the row lock is still held:
    # after the commit a waiting DELETE could remove the row and make the refresh fail.
    db.refresh(programme)
    db.commit()  # also releases the row lock
    return programme


@router.delete("/{programme_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_programme(programme_id: ProgrammeId, user: CurrentUser, db: DbSession) -> None:
    """Drafts and archived programmes only. The database removes its days and their planned
    exercises (CASCADE); workout sessions keep their history with programme links set to
    NULL. Exercises are never touched."""
    programme = _get_owned(db, user, programme_id, lock=True)
    if programme.status == "active":
        # Nothing was changed; the session's rollback on close releases the lock.
        raise HTTPException(status.HTTP_409_CONFLICT, "Archive the programme before deleting it")
    db.delete(programme)
    db.commit()


def _is_second_active_programme(exc: IntegrityError) -> bool:
    """True only for the unique-index violation that means "a second active programme"."""
    orig = exc.orig
    constraint = getattr(getattr(orig, "diag", None), "constraint_name", None)
    return getattr(orig, "sqlstate", None) == UNIQUE_VIOLATION and constraint == ONE_ACTIVE_INDEX


@router.post("/{programme_id}/activate", response_model=ProgrammeResponse)
def activate_programme(programme_id: ProgrammeId, user: CurrentUser, db: DbSession) -> Programme:
    """draft -> active. Never switches programmes automatically: if another one is active,
    the user must archive it first (409)."""
    programme = _get_owned(db, user, programme_id, lock=True)
    if programme.status == "active":
        return programme  # already done: no write
    if programme.status == "archived":
        raise HTTPException(status.HTTP_409_CONFLICT, "Archived programmes cannot be activated")

    # The normal case of "another one is active" gives a clear 409 without trying the write.
    # Not locked: the unique index below is what decides a race between two activations.
    other_active = db.scalar(
        select(Programme.id).where(
            Programme.user_id == user.id, Programme.status == "active", Programme.id != programme.id
        )
    )
    if other_active is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, ANOTHER_ACTIVE)

    programme.status = "active"
    try:
        db.flush()  # a concurrent activation of another draft fails here, on the unique index
    except IntegrityError as exc:
        db.rollback()
        if _is_second_active_programme(exc):
            raise HTTPException(status.HTTP_409_CONFLICT, ANOTHER_ACTIVE) from None
        raise  # anything else is unexpected: a generic 500, nothing leaked
    weekdays = db.scalars(select(ProgrammeDay.day_of_week).where(ProgrammeDay.programme_id == programme.id)).all()
    _record_active_schedule(db, user, weekdays)
    db.refresh(programme)  # updated_at, read while the row lock is held
    db.commit()
    return programme


@router.post("/{programme_id}/archive", response_model=ProgrammeResponse)
def archive_programme(programme_id: ProgrammeId, user: CurrentUser, db: DbSession) -> Programme:
    """active -> archived. A draft is deleted instead (409)."""
    programme = _get_owned(db, user, programme_id, lock=True)
    if programme.status == "archived":
        return programme  # already done: no write
    if programme.status == "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only an active programme can be archived")
    programme.status = "archived"
    _record_active_schedule(db, user, [])
    db.flush()
    db.refresh(programme)  # updated_at, read while the row lock is held
    db.commit()
    return programme


UNKNOWN_EXERCISE = "Unknown exercise"


def _check_exercises(db: Session, user: User, body: ScheduleUpdate) -> None:
    """Every referenced exercise must be shared or the user's own; otherwise a 422 at each
    offending position, with one message for "does not exist" and "belongs to someone else".

    One query for all distinct ids. FOR KEY SHARE keeps those rows from being deleted (or
    their key changed) until this transaction ends, so the schedule cannot end up pointing
    at an exercise removed in between; renames and other schedules using them are not blocked.
    """
    wanted = {planned.exercise_id for day in body.days for planned in day.exercises}
    if not wanted:
        return
    allowed = set(
        db.scalars(
            select(Exercise.id)
            .where(Exercise.id.in_(wanted), or_(Exercise.user_id.is_(None), Exercise.user_id == user.id))
            .with_for_update(read=True, key_share=True)
        ).all()
    )
    errors = [
        {"loc": ("body", "days", i, "exercises", j, "exercise_id"), "msg": UNKNOWN_EXERCISE, "type": "value_error"}
        for i, day in enumerate(body.days)
        for j, planned in enumerate(day.exercises)
        if planned.exercise_id not in allowed
    ]
    if errors:
        raise RequestValidationError(errors)


@router.put("/{programme_id}/schedule", response_model=ProgrammeDetailResponse)
def replace_schedule(
    programme_id: ProgrammeId, body: ScheduleUpdate, user: CurrentUser, db: DbSession
) -> Programme:
    """Replace the whole weekly schedule (draft and active programmes only).

    Days are matched by weekday: a weekday that stays keeps its row (and id), so workout
    sessions linked to it keep their link (programme_day_id would be SET NULL on delete).
    Only weekdays left out are deleted. Each day's planned exercises are replaced, with
    positions taken from the submitted order. Everything happens in one transaction.
    """
    programme = _get_owned(db, user, programme_id, lock=True, with_schedule=True)
    if programme.status == "archived":
        raise HTTPException(status.HTTP_409_CONFLICT, "Archived programmes cannot be edited")
    _check_exercises(db, user, body)

    existing = {day.day_of_week: day for day in programme.days}
    submitted = {day.day_of_week for day in body.days}
    for weekday, day in existing.items():
        if weekday not in submitted:
            programme.days.remove(day)  # delete-orphan: deleted at flush, with its planned exercises

    for day_in in body.days:
        day = existing.get(day_in.day_of_week)
        if day is None:
            day = ProgrammeDay(day_of_week=day_in.day_of_week, name=day_in.name)
            programme.days.append(day)
        else:
            day.name = day_in.name  # same row: links from workout history survive
        day.exercises = [  # the old planned exercises become orphans and are deleted
            ProgrammeExercise(
                exercise_id=planned.exercise_id,
                target_sets=planned.target_sets,
                target_reps=planned.target_reps,
                target_weight=planned.target_weight,
                rest_seconds=planned.rest_seconds,
                position=position,
            )
            for position, planned in enumerate(day_in.exercises)
        ]

    # The schedule is part of the programme. clock_timestamp(), not now(): now() is the
    # transaction start, which (authentication runs first) can precede the wait for the row
    # lock, so a save that commits last could otherwise record an older time.
    programme.updated_at = func.clock_timestamp()
    if programme.status == "active":
        _record_active_schedule(db, user, submitted)
    db.flush()
    # Read back what the database now holds (ids, ordering, nested exercises, updated_at)
    # while the row lock is still held; populate_existing replaces the in-memory collections.
    db.scalar(
        select(Programme)
        .where(Programme.id == programme.id)
        .options(
            selectinload(Programme.days)
            .selectinload(ProgrammeDay.exercises)
            .joinedload(ProgrammeExercise.exercise)
        )
        .execution_options(populate_existing=True)
    )
    db.commit()
    return programme
