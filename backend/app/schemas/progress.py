"""Response shapes for the progress endpoints. Weights are two-decimal strings (e.g. "80.00"),
dates are the user's local session dates, and no user id is ever included."""
from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.programme import WeightOut


class WeightRecord(BaseModel):
    """A recorded set: the weight lifted, the reps done with it, and the local date."""

    weight: WeightOut
    reps: int
    date: date


class BodyweightRecord(BaseModel):
    """Most reps in a set with no positive weight recorded. NULL weight means bodyweight OR
    "not recorded"; the data cannot tell them apart, so this is not proof of a bodyweight exercise."""

    reps: int
    date: date


class OneRepMax(BaseModel):
    """`estimated` is false when the source set was a single rep (value is then the weight actually
    lifted) and true when the value was calculated with the Epley formula from 2 to 12 reps."""

    value: WeightOut
    source_weight: WeightOut
    source_reps: int
    date: date
    estimated: bool


class PersonalRecordItem(BaseModel):
    exercise_id: int | None  # null: history of an exercise that was later deleted
    exercise_name: str
    heaviest_weight: WeightRecord | None
    best_reps_at_weight: WeightRecord | None
    bodyweight_best_reps: BodyweightRecord | None
    estimated_1rm: OneRepMax | None


class PersonalRecordsResponse(BaseModel):
    items: list[PersonalRecordItem]


class ProgressPoint(BaseModel):
    """One completed session's performance of the exercise (its entries merged)."""

    date: date
    session_id: int
    top_weight: WeightOut | None  # heaviest positive weight with successful reps
    best_reps: int  # most reps in one successful set, weighted or not
    total_sets: int  # successful logged sets (reps >= 1), weighted or not
    volume_kg: WeightOut | None  # sum of reps x weight over weighted sets; null when there are none
    estimated_1rm: OneRepMax | None


class ExerciseProgressResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    exercise_id: int
    exercise_name: str
    from_date: date = Field(alias="from")
    to_date: date = Field(alias="to")
    points: list[ProgressPoint]


class ProgressSummaryResponse(BaseModel):
    """Totals over every completed session. Duration is completed_at - started_at in whole seconds
    per session, so a session left open for hours counts for all of it."""

    total_completed_sessions: int
    total_training_seconds: int
    average_duration_seconds: int | None  # null with no sessions; rounded half up
    last_session_date: date | None  # local date of the most recent completed session
    exercises_with_records: int  # exercise history groups with at least one successful set
