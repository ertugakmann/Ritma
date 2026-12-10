"""Response shapes for the analytics endpoints."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.programme import WeightOut

Granularity = Literal["week", "month"]


class FrequencyBucket(BaseModel):
    period_start: date  # the Monday of the week, or the first day of the month
    sessions: int
    training_seconds: int


class WorkoutFrequencyResponse(BaseModel):
    """Completed sessions per period, oldest first, with empty periods included (zeros). `from` and
    `to` are the requested range widened to whole periods."""

    model_config = ConfigDict(populate_by_name=True)

    granularity: Granularity
    from_date: date = Field(alias="from")
    to_date: date = Field(alias="to")
    buckets: list[FrequencyBucket]


class VolumeBucket(BaseModel):
    period_start: date
    volume_kg: WeightOut  # sum of reps x weight; "0.00" for an empty period
    weighted_sets: int


class TrainingVolumeResponse(BaseModel):
    """Weighted training volume per period (empty periods included). Volume is the sum of
    reps x weight over successful sets (reps >= 1) with a recorded weight > 0 in completed sessions.
    Sets with no weight or weight 0 add nothing: no bodyweight load is ever assumed. The values are
    exact (two-decimal weights times whole reps), so nothing is rounded."""

    model_config = ConfigDict(populate_by_name=True)

    granularity: Granularity
    from_date: date = Field(alias="from")
    to_date: date = Field(alias="to")
    total_volume_kg: WeightOut
    buckets: list[VolumeBucket]


class ExerciseVolume(BaseModel):
    exercise_id: int | None  # null: an exercise that was later deleted, grouped by its stored name
    exercise_name: str
    volume_kg: WeightOut
    weighted_sets: int


class ExerciseVolumeResponse(BaseModel):
    """Weighted volume per exercise over a date range, largest first. `total_volume_kg` covers every
    exercise in the range, not only the `limit` listed."""

    model_config = ConfigDict(populate_by_name=True)

    from_date: date = Field(alias="from")
    to_date: date = Field(alias="to")
    total_volume_kg: WeightOut
    items: list[ExerciseVolume]


class StreakResponse(BaseModel):
    """Streaks of planned workout days, counted from `tracking_since` (earlier schedules are unknown).
    A planned day counts when a completed session started from a programme day falls on it (several
    on one day count once). Missing a planned day ends the streak, today excepted until it has
    passed; rest days and manual sessions neither end nor extend it."""

    current_streak: int
    longest_streak: int
    streak_start_date: date | None  # first day of the current streak
    last_workout_date: date | None  # most recent planned day that was done
    tracking_since: date | None  # null when the user has never had an active programme
