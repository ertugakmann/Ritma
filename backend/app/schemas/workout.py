"""Workout Session API schemas (Phase 4.4).

Requests carry only what the user decides: which programme day to start from, which
exercise to add, whether an entry is done, and the sets they logged. Everything else
(owner, status, timestamps, titles, names, positions, set numbers) is decided by the server,
so any such field is an unknown field and gets a 422.

Ids, weights and their JSON format reuse the programme schema's validated types.
"""
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    model_validator,
)

from app.schemas.programme import MAX_ID, ExerciseRef, TargetWeight, WeightOut

MAX_SETS_PER_ENTRY = 20
MAX_SET_REPS = 100

ProgrammeDayRef = Annotated[StrictInt, Field(gt=0, le=MAX_ID)]
SetReps = Annotated[StrictInt, Field(ge=0, le=MAX_SET_REPS)]  # 0 = a failed attempt
NonNegativeInt = Annotated[int, Field(ge=0)]
PositiveInt = Annotated[int, Field(gt=0)]

# The values ck_workout_sessions_status allows.
SessionStatus = Literal["in_progress", "completed", "abandoned"]


# --- requests ---------------------------------------------------------------------------------------------

class SessionCreate(BaseModel):
    """Start a session. Omitted or null `programme_day_id` means a manual session."""

    model_config = ConfigDict(extra="forbid")

    programme_day_id: ProgrammeDayRef | None = None


class SessionExerciseCreate(BaseModel):
    """Add an exercise to an active session. Its name is snapshotted by the server."""

    model_config = ConfigDict(extra="forbid")

    exercise_id: ExerciseRef


class SessionExerciseUpdate(BaseModel):
    """Mark an entry done or not done; nothing else about an entry is editable."""

    model_config = ConfigDict(extra="forbid")

    completed: StrictBool


class WorkoutSetIn(BaseModel):
    """One logged set. `weight` null means bodyweight or not recorded. Weights keep their
    exact Decimal value (more than two decimals is refused, never rounded)."""

    model_config = ConfigDict(extra="forbid")

    reps: SetReps
    weight: TargetWeight | None = None


class SessionSetsReplace(BaseModel):
    """All logged sets of one entry, replaced as a whole. The server numbers them from 1 in
    the order sent; `{"sets": []}` removes every logged set."""

    model_config = ConfigDict(extra="forbid")

    sets: Annotated[list[WorkoutSetIn], Field(max_length=MAX_SETS_PER_ENTRY)]


# --- responses --------------------------------------------------------------------------------------------
#
# Read from ORM objects. Renamed fields use validation_alias, which only affects reading:
# the JSON keys stay `name` and `local_date` (FastAPI serialises with by_alias=True). Session
# responses also accept their field names, because the API layer adds `duration_seconds`,
# which is not a column, when it builds them.

class WorkoutSetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    set_number: PositiveInt
    reps: int
    weight: WeightOut | None  # JSON: a string with two decimals, e.g. "80.00"


class SessionExerciseResponse(BaseModel):
    """An entry. `name` is the snapshot taken when it was added, so it survives the exercise
    being renamed or deleted (then `exercise_id` is null)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    position: NonNegativeInt
    exercise_id: int | None
    name: str = Field(validation_alias="name_snapshot")
    completed: bool
    target_sets: int | None
    target_reps: int | None
    target_weight: WeightOut | None
    sets: list[WorkoutSetResponse]


class WorkoutSessionResponse(BaseModel):
    """A session with its entries. Timestamps must be timezone-aware (naive values are
    refused, never guessed); `local_date` is the user's calendar date of the start."""

    model_config = ConfigDict(from_attributes=True, validate_by_name=True, validate_by_alias=True)

    id: int
    status: SessionStatus
    title: str | None
    started_at: AwareDatetime
    completed_at: AwareDatetime | None
    local_date: date = Field(validation_alias="scheduled_date")
    duration_seconds: NonNegativeInt  # computed by the API layer, not stored
    programme_id: int | None
    programme_day_id: int | None
    exercises: list[SessionExerciseResponse]


class WorkoutSessionSummaryResponse(BaseModel):
    """One row of the history list: no entries, only counts."""

    model_config = ConfigDict(from_attributes=True, validate_by_name=True, validate_by_alias=True)

    id: int
    status: SessionStatus
    title: str | None
    local_date: date = Field(validation_alias="scheduled_date")
    started_at: AwareDatetime
    completed_at: AwareDatetime | None
    duration_seconds: NonNegativeInt
    exercise_count: NonNegativeInt
    completed_exercise_count: NonNegativeInt
    set_count: NonNegativeInt


class SessionHistoryResponse(BaseModel):
    """A page of history, newest first (started_at DESC, id DESC). The next page starts
    after (next_before_started_at, next_before_id); both are null on the last page."""

    items: list[WorkoutSessionSummaryResponse]
    next_before_started_at: AwareDatetime | None = None
    next_before_id: PositiveInt | None = None

    @model_validator(mode="after")
    def _cursor_is_complete_or_absent(self) -> "SessionHistoryResponse":
        if (self.next_before_started_at is None) != (self.next_before_id is None):
            raise ValueError("next_before_started_at and next_before_id must both be set or both be null")
        return self
