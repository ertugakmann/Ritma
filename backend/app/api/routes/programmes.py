from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, DbSession
from app.models import Programme, User
from app.schemas.programme import ProgrammeCreate, ProgrammeResponse, ProgrammeUpdate

router = APIRouter(prefix="/programmes", tags=["programmes"])

MAX_ID = 2_147_483_647  # programmes.id is a PostgreSQL integer; larger values would be a DB error

ProgrammeId = Annotated[int, Path(gt=0, le=MAX_ID)]

ONE_ACTIVE_INDEX = "uq_programmes_one_active_per_user"
UNIQUE_VIOLATION = "23505"  # SQLSTATE
ANOTHER_ACTIVE = "Another programme is already active"


def _get_owned(db: Session, user: User, programme_id: int, *, lock: bool = False) -> Programme:
    """The user's programme, or 404 (the same answer whether it does not exist or belongs
    to someone else). Every lookup goes through here, so the owner filter is never missed.

    lock=True takes a row lock (SELECT ... FOR UPDATE) until the transaction ends, so a
    concurrent request changing the same programme waits and then sees the result: if it
    was deleted meanwhile, this finds nothing and the caller gets a clean 404.
    """
    statement = select(Programme).where(Programme.id == programme_id, Programme.user_id == user.id)
    if lock:
        statement = statement.with_for_update()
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


@router.get("/{programme_id}", response_model=ProgrammeResponse)
def get_programme(programme_id: ProgrammeId, user: CurrentUser, db: DbSession) -> Programme:
    return _get_owned(db, user, programme_id)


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
    db.flush()
    db.refresh(programme)  # updated_at, read while the row lock is held
    db.commit()
    return programme
