from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, status
from pydantic import AfterValidator
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.api.deps import CurrentUser, DbSession
from app.models import Exercise, User
from app.schemas.exercise import (
    MAX_RAW_TEXT_LENGTH,
    ExerciseCreate,
    ExerciseResponse,
    ExerciseUpdate,
    clean_search,
)

router = APIRouter(prefix="/exercises", tags=["exercises"])

PERSONAL_NAME_INDEX = "uq_exercises_user_name"
FOREIGN_KEY_VIOLATION = "23503"  # SQLSTATE: still referenced (programme_exercises is RESTRICT)
MAX_ID = 2_147_483_647  # exercises.id is a PostgreSQL integer; larger values would be a DB error

ExerciseId = Annotated[int, Path(gt=0, le=MAX_ID)]
SearchQuery = Annotated[str | None, Query(max_length=MAX_RAW_TEXT_LENGTH), AfterValidator(clean_search)]


def _visible_to(user: User) -> ColumnElement[bool]:
    """Shared exercises plus the user's own. Every query goes through this filter, so
    another user's personal exercise is never loaded at all."""
    return or_(Exercise.user_id.is_(None), Exercise.user_id == user.id)


def _not_found() -> HTTPException:
    # One answer for "does not exist", "belongs to someone else" and "was just deleted".
    return HTTPException(status.HTTP_404_NOT_FOUND, "Exercise not found")


def _get_visible(db: Session, user: User, exercise_id: int) -> Exercise:
    exercise = db.scalar(select(Exercise).where(Exercise.id == exercise_id, _visible_to(user)))
    if exercise is None:
        raise _not_found()
    return exercise


def _get_owned(db: Session, user: User, exercise_id: int) -> Exercise:
    exercise = _get_visible(db, user, exercise_id)
    if exercise.is_shared:
        # Shared exercises are visible to everyone, so admitting they exist leaks nothing.
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Shared exercises cannot be changed")
    return exercise


def _db_error(exc: IntegrityError) -> tuple[str | None, str | None]:
    """(SQLSTATE, constraint name) from the psycopg error, if present."""
    orig = exc.orig
    diag = getattr(orig, "diag", None)
    return getattr(orig, "sqlstate", None), getattr(diag, "constraint_name", None)


def _flush_name(db: Session) -> None:
    """Flush an insert or rename. The unique index, not a prior SELECT, decides duplicates,
    so two simultaneous requests cannot both succeed."""
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if _db_error(exc)[1] == PERSONAL_NAME_INDEX:
            raise HTTPException(status.HTTP_409_CONFLICT, "An exercise with this name already exists") from None
        raise  # anything else is unexpected: a generic 500, nothing leaked
    except StaleDataError:
        # A rename whose row was deleted (by a concurrent DELETE) after it was loaded.
        db.rollback()
        raise _not_found() from None


@router.get("", response_model=list[ExerciseResponse])
def list_exercises(user: CurrentUser, db: DbSession, q: SearchQuery = None) -> Sequence[Exercise]:
    """Shared exercises and the user's own, optionally filtered by a name search."""
    statement = select(Exercise).where(_visible_to(user))
    if q:
        # Case-insensitive "contains"; % and _ in the search are matched literally.
        statement = statement.where(Exercise.name.icontains(q, autoescape=True))
    return db.scalars(statement.order_by(func.lower(Exercise.name), Exercise.id)).all()


@router.get("/{exercise_id}", response_model=ExerciseResponse)
def get_exercise(exercise_id: ExerciseId, user: CurrentUser, db: DbSession) -> Exercise:
    return _get_visible(db, user, exercise_id)


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ExerciseResponse)
def create_exercise(body: ExerciseCreate, user: CurrentUser, db: DbSession) -> Exercise:
    exercise = Exercise(user_id=user.id, **body.model_dump())
    db.add(exercise)
    _flush_name(db)
    db.commit()
    return exercise


@router.patch("/{exercise_id}", response_model=ExerciseResponse)
def update_exercise(exercise_id: ExerciseId, body: ExerciseUpdate, user: CurrentUser, db: DbSession) -> Exercise:
    exercise = _get_owned(db, user, exercise_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(exercise, field, value)
    _flush_name(db)
    db.commit()
    return exercise


@router.delete("/{exercise_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_exercise(exercise_id: ExerciseId, user: CurrentUser, db: DbSession) -> None:
    exercise = _get_owned(db, user, exercise_id)
    db.delete(exercise)  # workout history keeps its name_snapshot (exercise_id SET NULL)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if _db_error(exc)[0] == FOREIGN_KEY_VIOLATION:
            raise HTTPException(status.HTTP_409_CONFLICT, "This exercise is used in a programme") from None
        raise
    db.commit()
