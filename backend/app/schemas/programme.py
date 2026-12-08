from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints, field_validator

from app.schemas.text import MAX_RAW_TEXT_LENGTH, clean_text

MAX_PROGRAMME_NAME_LENGTH = 100  # programmes.name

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
