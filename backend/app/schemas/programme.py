from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    StrictInt,
    StringConstraints,
    field_validator,
)

from app.schemas.exercise import ExerciseResponse
from app.schemas.text import MAX_RAW_TEXT_LENGTH, clean_text

MAX_PROGRAMME_NAME_LENGTH = 100  # programmes.name
MAX_DAY_NAME_LENGTH = 100  # programme_days.name
MAX_DAYS = 7
MAX_EXERCISES_PER_DAY = 30
# Ids are PostgreSQL integers. Same bound as the routers' path ids (MAX_ID in
# app/api/routes/exercises.py and programmes.py), which this step may not change.
MAX_ID = 2_147_483_647

# The values ck_programmes_status allows. Changed only through the lifecycle endpoints.
ProgrammeStatus = Literal["draft", "active", "archived"]


def _clean_name(value: str) -> str:
    value = clean_text(value)
    if not 1 <= len(value) <= MAX_PROGRAMME_NAME_LENGTH:
        raise ValueError(f"Name must be 1 to {MAX_PROGRAMME_NAME_LENGTH} characters")
    return value


ProgrammeName = Annotated[
    str, StringConstraints(max_length=MAX_RAW_TEXT_LENGTH), AfterValidator(_clean_name)
]


class ProgrammeCreate(BaseModel):
    """A new programme. It always starts as a draft and belongs to the session's user, so
    a client sending `status`, `user_id` or anything else unknown gets a 422."""

    model_config = ConfigDict(extra="forbid")

    name: ProgrammeName


class ProgrammeUpdate(BaseModel):
    """Partial update of the metadata: only the fields sent are changed, and `{}` changes
    nothing. The status is not editable here (activate/archive endpoints only)."""

    model_config = ConfigDict(extra="forbid")

    name: ProgrammeName | None = None

    @field_validator("name")
    @classmethod
    def _name_not_null(cls, value: str | None) -> str:
        # Runs only when "name" was sent; an omitted name keeps its default.
        if value is None:
            raise ValueError("Name cannot be removed")
        return value


class ProgrammeResponse(BaseModel):
    """The only programme fields the API exposes. Never the owner's user_id; days are
    added in Phase 4.3."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    status: ProgrammeStatus
    created_at: datetime
    updated_at: datetime


# --- weekly schedule (Phase 4.3) ---------------------------------------------------------------
#
# PUT /programmes/{id}/schedule replaces the whole week. Clients send content only: ids,
# positions (the list order), ownership and status are decided by the server, so any such
# field is an unknown field and gets a 422. Integers are strict: true, 1.0 and "1" are refused.

def _clean_day_name(value: str) -> str:
    value = clean_text(value)
    if not 1 <= len(value) <= MAX_DAY_NAME_LENGTH:
        raise ValueError(f"Name must be 1 to {MAX_DAY_NAME_LENGTH} characters")
    return value


Weekday = Annotated[StrictInt, Field(ge=0, le=6)]  # 0 = Monday ... 6 = Sunday
DayName = Annotated[
    str, StringConstraints(max_length=MAX_RAW_TEXT_LENGTH), AfterValidator(_clean_day_name)
]
ExerciseRef = Annotated[StrictInt, Field(gt=0, le=MAX_ID)]
TargetSets = Annotated[StrictInt, Field(ge=1, le=20)]
TargetReps = Annotated[StrictInt, Field(ge=1, le=100)]  # a single target, not a range
TargetWeight = Annotated[  # kg; fits programme_exercises.target_weight (Numeric(7, 2))
    Decimal, Field(ge=0, le=Decimal("9999.99"), max_digits=6, decimal_places=2, allow_inf_nan=False)
]
RestSeconds = Annotated[StrictInt, Field(ge=0, le=3600)]


class PlannedExerciseIn(BaseModel):
    """One planned exercise. The same exercise may appear more than once in a day."""

    model_config = ConfigDict(extra="forbid")

    exercise_id: ExerciseRef
    target_sets: TargetSets
    target_reps: TargetReps
    target_weight: TargetWeight | None = None
    rest_seconds: RestSeconds | None = None


class ProgrammeDayIn(BaseModel):
    """A training day. `exercises` is required (it may be empty) because the schedule is
    replaced as a whole; its order becomes the stored positions."""

    model_config = ConfigDict(extra="forbid")

    day_of_week: Weekday
    name: DayName
    exercises: Annotated[list[PlannedExerciseIn], Field(max_length=MAX_EXERCISES_PER_DAY)]


class ScheduleUpdate(BaseModel):
    """The complete weekly schedule. Weekdays left out are rest days; `{"days": []}` clears it."""

    model_config = ConfigDict(extra="forbid")

    days: Annotated[list[ProgrammeDayIn], Field(max_length=MAX_DAYS)]

    @field_validator("days")
    @classmethod
    def _one_entry_per_weekday(cls, days: list[ProgrammeDayIn]) -> list[ProgrammeDayIn]:
        weekdays = [day.day_of_week for day in days]
        repeated = sorted({weekday for weekday in weekdays if weekdays.count(weekday) > 1})
        if repeated:
            raise ValueError(f"Each weekday may appear only once (repeated: {repeated})")
        return days


def _weight_text(value: Decimal) -> str:
    # Always two decimals, as stored in programme_exercises.target_weight (Numeric(7, 2)):
    # Decimal("60") -> "60.00". Inputs allow at most two decimals, so nothing is rounded.
    return f"{value:.2f}"


# Exact in Python (Decimal) and in JSON: a string such as "60.00", never a binary float.
WeightOut = Annotated[Decimal, PlainSerializer(_weight_text, return_type=str, when_used="json")]


class PlannedExerciseResponse(BaseModel):
    """A planned exercise with its exercise summary (which never includes an owner).
    `position` is read-only: the server assigns it from the order of the submitted list."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    position: int
    exercise: ExerciseResponse
    target_sets: int
    target_reps: int
    target_weight: WeightOut | None
    rest_seconds: int | None


class ProgrammeDayResponse(BaseModel):
    """A training day; `exercises` come in their stored (position) order."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    day_of_week: int
    name: str
    exercises: list[PlannedExerciseResponse]


class ProgrammeDetailResponse(ProgrammeResponse):
    """A programme with its weekly schedule (days in weekday order). ProgrammeResponse
    itself stays the summary used by the list and lifecycle endpoints."""

    days: list[ProgrammeDayResponse]
