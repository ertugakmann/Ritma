"""Workout sessions: start, current, history, detail, end and abandon (Phase 4.4, 6.3).

Every query is scoped to the signed-in user. Times come from PostgreSQL (clock_timestamp()),
never from the application server, and durations are computed by PostgreSQL too.
"""
from datetime import date, datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Path, Query, status
from fastapi.exceptions import RequestValidationError
from pydantic import AwareDatetime
from sqlalchemy import ColumnElement, Integer, case, cast, func, or_, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.api.deps import CurrentUser, DbSession
from app.models import (
    Exercise,
    Programme,
    ProgrammeDay,
    ProgrammeExercise,
    User,
    WorkoutSession,
    WorkoutSessionExercise,
    WorkoutSet,
)
from app.schemas.programme import MAX_ID
from app.schemas.workout import (
    SessionCreate,
    SessionExerciseCreate,
    SessionExerciseResponse,
    SessionExerciseUpdate,
    SessionHistoryResponse,
    SessionSetsReplace,
    SessionStatus,
    WorkoutSessionResponse,
    WorkoutSessionSummaryResponse,
)

router = APIRouter(prefix="/workout-sessions", tags=["workout-sessions"])

ONE_ACTIVE_SESSION_INDEX = "uq_workout_sessions_one_active_per_user"
UNIQUE_VIOLATION = "23505"  # SQLSTATE
ALREADY_ACTIVE = "A workout session is already active."
NOT_FOUND = "Workout session not found"
UNKNOWN_PROGRAMME_DAY = "Unknown programme day"

SessionId = Annotated[int, Path(gt=0, le=MAX_ID)]


# --- helpers ----------------------------------------------------------------------------------------------

def _duration_seconds() -> ColumnElement[int]:
    """Whole seconds, computed by PostgreSQL: end - start for finished sessions, the time so far
    for the active one, 0 for an abandoned session that never recorded an end."""
    end = case(
        (WorkoutSession.status == "in_progress", func.clock_timestamp()),
        else_=func.coalesce(WorkoutSession.completed_at, WorkoutSession.started_at),
    )
    seconds = func.floor(func.extract("epoch", end - WorkoutSession.started_at))
    return func.greatest(cast(seconds, Integer), 0).label("duration_seconds")


def _session_with_duration(user: User):
    """The user's sessions with their entries and sets (one query per collection, no N+1;
    entries come by position and sets by set_number through the relationships' order_by)."""
    return (
        select(WorkoutSession, _duration_seconds())
        .where(WorkoutSession.user_id == user.id)
        .options(selectinload(WorkoutSession.exercises).selectinload(WorkoutSessionExercise.sets))
    )


def _get_owned(
    db: Session, user: User, session_id: int, *, lock: bool = False, refresh: bool = False
) -> tuple[WorkoutSession, int]:
    """The user's session and its duration, or 404 (the same for missing and someone else's).

    lock=True takes FOR UPDATE on the session row only, so changes to one session run one after
    the other. refresh=True re-reads rows already in the session (after this request's writes).
    """
    statement = _session_with_duration(user).where(WorkoutSession.id == session_id)
    if lock:
        statement = statement.with_for_update(of=WorkoutSession)
    if refresh:
        statement = statement.execution_options(populate_existing=True)
    row = db.execute(statement).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return row[0], row[1]


def _detail(session: WorkoutSession, duration_seconds: int) -> WorkoutSessionResponse:
    return WorkoutSessionResponse.model_validate({
        "id": session.id,
        "status": session.status,
        "title": session.title,
        "started_at": session.started_at,
        "completed_at": session.completed_at,
        "local_date": session.scheduled_date,
        "duration_seconds": duration_seconds,
        "programme_id": session.programme_id,
        "programme_day_id": session.programme_day_id,
        "exercises": session.exercises,
    })


def local_date(instant: datetime, timezone: str) -> date:
    """The calendar date of `instant` in the user's IANA timezone (DST-aware)."""
    return instant.astimezone(ZoneInfo(timezone)).date()


def _is_second_active_session(exc: IntegrityError) -> bool:
    orig = exc.orig
    constraint = getattr(getattr(orig, "diag", None), "constraint_name", None)
    return getattr(orig, "sqlstate", None) == UNIQUE_VIOLATION and constraint == ONE_ACTIVE_SESSION_INDEX


def _unknown_programme_day() -> RequestValidationError:
    # One answer for "does not exist", "belongs to someone else" and "was just deleted".
    return RequestValidationError([
        {"loc": ("body", "programme_day_id"), "msg": UNKNOWN_PROGRAMME_DAY, "type": "value_error"}
    ])


def _planned_day(db: Session, user: User, programme_day_id: int) -> tuple[ProgrammeDay, list[ProgrammeExercise]]:
    """The day and its planned exercises, read consistently with the schedule.

    1. Which programme the day belongs to (owner-scoped, no lock).
    2. Lock that programme FOR SHARE: waits for a schedule save (FOR UPDATE) to finish and
       blocks new ones until this transaction ends; returns the programme's latest state.
    3. Read the day and its planned exercises with fresh statements after the lock. (A locked
       join would re-check only the programme row and could return a day the schedule save
       just deleted.)
    """
    programme_id = db.scalar(
        select(ProgrammeDay.programme_id)
        .join(Programme, Programme.id == ProgrammeDay.programme_id)
        .where(ProgrammeDay.id == programme_day_id, Programme.user_id == user.id)
    )
    if programme_id is None:
        raise _unknown_programme_day()
    programme = db.scalar(
        select(Programme)
        .where(Programme.id == programme_id, Programme.user_id == user.id)
        .with_for_update(read=True, of=Programme)
    )
    if programme is None:  # deleted meanwhile
        raise _unknown_programme_day()
    if programme.status != "active":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only an active programme can be used to start a session.")
    day = db.scalar(
        select(ProgrammeDay).where(ProgrammeDay.id == programme_day_id, ProgrammeDay.programme_id == programme.id)
    )
    if day is None:  # removed by a schedule save that committed while we waited
        raise _unknown_programme_day()
    planned = db.scalars(
        select(ProgrammeExercise)
        .where(ProgrammeExercise.programme_day_id == day.id)
        .order_by(ProgrammeExercise.position)
        .options(joinedload(ProgrammeExercise.exercise))
    ).all()
    return day, list(planned)


# --- endpoints --------------------------------------------------------------------------------------------

@router.post("", status_code=status.HTTP_201_CREATED, response_model=WorkoutSessionResponse)
def start_session(body: SessionCreate, user: CurrentUser, db: DbSession) -> WorkoutSessionResponse:
    """Start a session, manual or from one of the user's active programme's days.

    The pre-check gives the usual 409; the partial unique index decides two simultaneous starts.
    """
    active = db.scalar(
        select(WorkoutSession.id).where(WorkoutSession.user_id == user.id, WorkoutSession.status == "in_progress")
    )
    if active is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, ALREADY_ACTIVE)

    session = WorkoutSession(user_id=user.id, status="in_progress")
    if body.programme_day_id is not None:
        day, planned = _planned_day(db, user, body.programme_day_id)
        session.programme_id = day.programme_id
        session.programme_day_id = day.id
        session.is_planned = True
        session.title = day.name
        session.exercises = [
            WorkoutSessionExercise(
                exercise_id=item.exercise_id,
                name_snapshot=item.exercise.name,
                position=position,
                completed=False,
                target_sets=item.target_sets,
                target_reps=item.target_reps,
                target_weight=item.target_weight,
            )
            for position, item in enumerate(planned)
        ]
    # Taken now, after any lock wait above: now() would be the transaction start, which the
    # authentication query fixed before waiting.
    session.started_at = func.clock_timestamp()
    db.add(session)
    try:
        db.flush()  # a simultaneous start fails here, on the unique index
    except IntegrityError as exc:
        db.rollback()
        if _is_second_active_session(exc):
            raise HTTPException(status.HTTP_409_CONFLICT, ALREADY_ACTIVE) from None
        raise  # anything else is unexpected: a generic 500, nothing leaked

    db.refresh(session, ["started_at"])  # the instant PostgreSQL recorded
    session.scheduled_date = local_date(session.started_at, user.timezone)
    db.flush()
    session, duration = _get_owned(db, user, session.id, refresh=True)
    db.commit()
    return _detail(session, duration)


@router.get("/current", response_model=WorkoutSessionResponse | None)
def current_session(user: CurrentUser, db: DbSession) -> WorkoutSessionResponse | None:
    """The active session, or JSON null when there is none."""
    row = db.execute(_session_with_duration(user).where(WorkoutSession.status == "in_progress")).first()
    return None if row is None else _detail(row[0], row[1])


@router.get("", response_model=SessionHistoryResponse)
def session_history(
    user: CurrentUser,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    before_started_at: Annotated[AwareDatetime | None, Query()] = None,
    before_id: Annotated[int | None, Query(gt=0, le=MAX_ID)] = None,
    session_status: Annotated[SessionStatus | None, Query(alias="status")] = None,
) -> SessionHistoryResponse:
    """Newest first (started_at DESC, id DESC), one page per call. Pass the previous page's
    next_before_started_at and next_before_id together to get the following page.

    `status` keeps only sessions with that status (in_progress, completed or abandoned); without
    it every status is listed. The ordering and the cursor are the same either way, so keep
    passing the same `status` while following next_before_*."""
    if (before_started_at is None) != (before_id is None):
        raise RequestValidationError([
            {"loc": ("query", "before_started_at" if before_started_at is None else "before_id"),
             "msg": "before_started_at and before_id must be given together", "type": "value_error"}
        ])

    entry = WorkoutSessionExercise
    exercise_count = (
        select(func.count(entry.id)).where(entry.workout_session_id == WorkoutSession.id).scalar_subquery()
    )
    completed_count = (
        select(func.count(entry.id))
        .where(entry.workout_session_id == WorkoutSession.id, entry.completed.is_(True))
        .scalar_subquery()
    )
    set_count = (
        select(func.count(WorkoutSet.id))
        .join(entry, entry.id == WorkoutSet.workout_session_exercise_id)
        .where(entry.workout_session_id == WorkoutSession.id)
        .scalar_subquery()
    )
    statement = select(
        WorkoutSession.id,
        WorkoutSession.status,
        WorkoutSession.title,
        WorkoutSession.scheduled_date.label("local_date"),
        WorkoutSession.started_at,
        WorkoutSession.completed_at,
        _duration_seconds(),
        exercise_count.label("exercise_count"),
        completed_count.label("completed_exercise_count"),
        set_count.label("set_count"),
    ).where(WorkoutSession.user_id == user.id)
    if session_status is not None:
        statement = statement.where(WorkoutSession.status == session_status)
    if before_started_at is not None:
        statement = statement.where(
            tuple_(WorkoutSession.started_at, WorkoutSession.id) < tuple_(before_started_at, before_id)
        )
    rows = db.execute(
        statement.order_by(WorkoutSession.started_at.desc(), WorkoutSession.id.desc()).limit(limit + 1)
    ).mappings().all()

    page = rows[:limit]  # the extra row only says whether another page exists
    items = [WorkoutSessionSummaryResponse.model_validate(dict(row)) for row in page]
    if len(rows) > limit:
        last = page[-1]
        return SessionHistoryResponse(items=items, next_before_started_at=last["started_at"], next_before_id=last["id"])
    return SessionHistoryResponse(items=items)


@router.get("/{session_id}", response_model=WorkoutSessionResponse)
def get_session(session_id: SessionId, user: CurrentUser, db: DbSession) -> WorkoutSessionResponse:
    session, duration = _get_owned(db, user, session_id)
    return _detail(session, duration)


@router.post("/{session_id}/end", response_model=WorkoutSessionResponse)
def end_session(session_id: SessionId, user: CurrentUser, db: DbSession) -> WorkoutSessionResponse:
    """in_progress -> completed. Ending a completed session again returns it unchanged.

    The session row is locked FOR UPDATE, so End and any change to the session's entries or
    sets run one after the other: a change that commits first is kept, one that comes after
    sees a completed session.
    """
    session, duration = _get_owned(db, user, session_id, lock=True)
    if session.status == "completed":
        return _detail(session, duration)  # already done: completed_at is never moved
    if session.status != "in_progress":
        raise HTTPException(status.HTTP_409_CONFLICT, "An abandoned session cannot be ended.")
    session.status = "completed"
    # The time of this write (after the lock), never earlier than the start.
    session.completed_at = func.greatest(func.clock_timestamp(), WorkoutSession.started_at)
    db.flush()
    session, duration = _get_owned(db, user, session.id, refresh=True)
    db.commit()
    return _detail(session, duration)


@router.post("/{session_id}/abandon", response_model=WorkoutSessionResponse)
def abandon_session(session_id: SessionId, user: CurrentUser, db: DbSession) -> WorkoutSessionResponse:
    """in_progress -> abandoned. Abandoning an abandoned session again returns it unchanged
    (idempotent, like End); a completed session cannot be abandoned (409).

    Same locking as End, so Abandon and End on one session take turns and exactly one wins: the
    other then sees the new status (End after Abandon is 409, Abandon after End is 409). Entries
    and sets are kept. completed_at records when it was abandoned (the session's end time, which
    is what gives it a duration); it is never moved by a repeat request. An abandoned session
    never counts as a completed workout anywhere.
    """
    session, duration = _get_owned(db, user, session_id, lock=True)
    if session.status == "abandoned":
        return _detail(session, duration)  # already done: completed_at is never moved
    if session.status != "in_progress":
        raise HTTPException(status.HTTP_409_CONFLICT, "A completed session cannot be abandoned.")
    session.status = "abandoned"
    session.completed_at = func.greatest(func.clock_timestamp(), WorkoutSession.started_at)
    db.flush()
    session, duration = _get_owned(db, user, session.id, refresh=True)
    db.commit()
    return _detail(session, duration)


# --- entries and sets of an active session -------------------------------------------------------------------
#
# Every change below first locks the session row (FOR UPDATE OF workout_sessions, the same lock
# End takes) and only then looks at its status. End and these changes therefore run one after
# the other: a change that gets the lock first commits before End completes the session, and a
# change that comes after End sees a completed session and gets 409. Nothing changes a session
# after it has ended.

MAX_ENTRIES_PER_SESSION = 50
SESSION_ENDED = "This workout session has ended."
ENTRY_NOT_FOUND = "Session exercise not found"
UNKNOWN_EXERCISE = "Unknown exercise"

EntryId = Annotated[int, Path(gt=0, le=MAX_ID)]


def _lock_active_session(db: Session, user: User, session_id: int) -> WorkoutSession:
    """The user's session, locked FOR UPDATE; 404 if missing or someone else's, 409 unless it
    is in progress. The status is read only after the lock is held."""
    session = db.scalar(
        select(WorkoutSession)
        .where(WorkoutSession.id == session_id, WorkoutSession.user_id == user.id)
        .with_for_update(of=WorkoutSession)
    )
    if session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    if session.status != "in_progress":
        raise HTTPException(status.HTTP_409_CONFLICT, SESSION_ENDED)
    return session


def _get_entry(db: Session, session: WorkoutSession, entry_id: int, *, with_sets: bool = False) -> WorkoutSessionExercise:
    """An entry of this (already locked) session, or 404 - also for another session's entry."""
    statement = select(WorkoutSessionExercise).where(
        WorkoutSessionExercise.id == entry_id, WorkoutSessionExercise.workout_session_id == session.id
    )
    if with_sets:
        statement = statement.options(selectinload(WorkoutSessionExercise.sets))
    entry = db.scalar(statement)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, ENTRY_NOT_FOUND)
    return entry


def _entry_response(db: Session, entry_id: int) -> SessionExerciseResponse:
    """The entry as stored after this request's writes (fresh row and sets, by set_number)."""
    entry = db.scalar(
        select(WorkoutSessionExercise)
        .where(WorkoutSessionExercise.id == entry_id)
        .options(selectinload(WorkoutSessionExercise.sets))
        .execution_options(populate_existing=True)
    )
    return SessionExerciseResponse.model_validate(entry)


@router.post(
    "/{session_id}/exercises", status_code=status.HTTP_201_CREATED, response_model=SessionExerciseResponse
)
def add_exercise(
    session_id: SessionId, body: SessionExerciseCreate, user: CurrentUser, db: DbSession
) -> SessionExerciseResponse:
    """Append an exercise (shared or the user's own). The same exercise may be added again."""
    session = _lock_active_session(db, user, session_id)
    # FOR KEY SHARE: the exercise cannot be deleted until this transaction ends, so the new
    # entry cannot point at a row removed in between. Renames are not blocked.
    exercise = db.scalar(
        select(Exercise)
        .where(Exercise.id == body.exercise_id, or_(Exercise.user_id.is_(None), Exercise.user_id == user.id))
        .with_for_update(read=True, key_share=True, of=Exercise)
    )
    if exercise is None:  # one answer for "does not exist" and "belongs to someone else"
        raise RequestValidationError([
            {"loc": ("body", "exercise_id"), "msg": UNKNOWN_EXERCISE, "type": "value_error"}
        ])
    entries, last_position = db.execute(
        select(func.count(WorkoutSessionExercise.id), func.max(WorkoutSessionExercise.position))
        .where(WorkoutSessionExercise.workout_session_id == session.id)
    ).one()
    if entries >= MAX_ENTRIES_PER_SESSION:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"A workout session can hold at most {MAX_ENTRIES_PER_SESSION} exercises."
        )
    entry = WorkoutSessionExercise(
        workout_session_id=session.id,
        exercise_id=exercise.id,
        name_snapshot=exercise.name,  # read under the lock
        position=0 if last_position is None else last_position + 1,
        completed=False,
        target_sets=None,
        target_reps=None,
        target_weight=None,
    )
    db.add(entry)
    db.flush()
    response = _entry_response(db, entry.id)
    db.commit()
    return response


@router.patch("/{session_id}/exercises/{entry_id}", response_model=SessionExerciseResponse)
def update_exercise(
    session_id: SessionId, entry_id: EntryId, body: SessionExerciseUpdate, user: CurrentUser, db: DbSession
) -> SessionExerciseResponse:
    """Mark an entry done or not done. Nothing else about the entry changes."""
    session = _lock_active_session(db, user, session_id)
    entry = _get_entry(db, session, entry_id)
    entry.completed = body.completed
    db.flush()
    response = _entry_response(db, entry.id)
    db.commit()
    return response


@router.put("/{session_id}/exercises/{entry_id}/sets", response_model=SessionExerciseResponse)
def replace_sets(
    session_id: SessionId, entry_id: EntryId, body: SessionSetsReplace, user: CurrentUser, db: DbSession
) -> SessionExerciseResponse:
    """Replace the entry's logged sets; they are numbered 1..n in the order sent.

    Reconciled by set number, never delete-all-then-insert: numbers that remain are updated in
    place, only missing numbers are inserted, surplus rows are deleted. An INSERT never reuses a
    number still present, so uq_workout_sets_exercise_number holds whatever order the flush
    runs its statements in. The entry's completion, name, targets and position are untouched.
    """
    session = _lock_active_session(db, user, session_id)
    entry = _get_entry(db, session, entry_id, with_sets=True)
    remaining = {logged.set_number: logged for logged in entry.sets}
    for number, wanted in enumerate(body.sets, start=1):
        logged = remaining.pop(number, None)
        if logged is None:
            entry.sets.append(WorkoutSet(set_number=number, reps=wanted.reps, weight=wanted.weight))
        else:
            logged.reps, logged.weight = wanted.reps, wanted.weight
    for surplus in remaining.values():
        entry.sets.remove(surplus)  # delete-orphan: deleted at flush
    db.flush()
    response = _entry_response(db, entry.id)
    db.commit()
    return response


@router.delete("/{session_id}/exercises/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_exercise(session_id: SessionId, entry_id: EntryId, user: CurrentUser, db: DbSession) -> None:
    """Remove an entry and its sets; the exercise itself is kept. Positions are renumbered 0..n-1."""
    session = _lock_active_session(db, user, session_id)
    entry = _get_entry(db, session, entry_id)
    # Position is not unique, so the remaining entries can be renumbered in the same flush that
    # deletes this one, whatever order its UPDATEs and DELETE run in.
    others = db.scalars(
        select(WorkoutSessionExercise)
        .where(WorkoutSessionExercise.workout_session_id == session.id, WorkoutSessionExercise.id != entry.id)
        .order_by(WorkoutSessionExercise.position, WorkoutSessionExercise.id)
    ).all()
    for position, other in enumerate(others):
        if other.position != position:
            other.position = position
    db.delete(entry)  # its sets go with it (ON DELETE CASCADE)
    db.flush()
    db.commit()
