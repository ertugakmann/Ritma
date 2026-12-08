from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints, field_validator

from app.schemas.text import MAX_RAW_TEXT_LENGTH, clean_text

MAX_NAME_LENGTH = 100  # exercises.name
MAX_DETAIL_LENGTH = 50  # exercises.muscle_group and exercises.equipment


def _clean_name(value: str) -> str:
    value = clean_text(value)
    if not 1 <= len(value) <= MAX_NAME_LENGTH:
        raise ValueError(f"Name must be 1 to {MAX_NAME_LENGTH} characters")
    return value


def _clean_detail(value: str | None) -> str | None:
    if value is None:
        return None
    value = clean_text(value)
    if len(value) > MAX_DETAIL_LENGTH:
        raise ValueError(f"Must be at most {MAX_DETAIL_LENGTH} characters")
    return value or None  # blank means "not set"


def clean_search(value: str | None) -> str | None:
    """The ?q= search term, cleaned like names. Blank means no filter."""
    if value is None:
        return None
    value = clean_text(value)
    if len(value) > MAX_NAME_LENGTH:
        raise ValueError(f"Must be at most {MAX_NAME_LENGTH} characters")
    return value or None


RawText = Annotated[str, StringConstraints(max_length=MAX_RAW_TEXT_LENGTH)]
ExerciseName = Annotated[RawText, AfterValidator(_clean_name)]
ExerciseDetail = Annotated[RawText | None, AfterValidator(_clean_detail)]


class ExerciseCreate(BaseModel):
    """A new personal exercise. Ownership always comes from the session, so a client
    sending `user_id` (or anything else unknown) gets a 422."""

    model_config = ConfigDict(extra="forbid")

    name: ExerciseName
    muscle_group: ExerciseDetail = None
    equipment: ExerciseDetail = None


class ExerciseUpdate(BaseModel):
    """Partial update: only the fields sent are changed. `null` clears muscle_group or
    equipment; the name can be changed but never removed."""

    model_config = ConfigDict(extra="forbid")

    name: ExerciseName | None = None
    muscle_group: ExerciseDetail = None
    equipment: ExerciseDetail = None

    @field_validator("name")
    @classmethod
    def _name_not_null(cls, value: str | None) -> str:
        # Runs only when "name" was sent; an omitted name keeps its default.
        if value is None:
            raise ValueError("Name cannot be removed")
        return value


class ExerciseResponse(BaseModel):
    """The only exercise fields the API exposes. Never the owner's user_id."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    muscle_group: str | None
    equipment: str | None
    is_shared: bool
