"""Exercise request/response schemas (no database)."""
import unicodedata

import pytest
from pydantic import ValidationError

from app.models import Exercise
from app.schemas.exercise import (
    MAX_DETAIL_LENGTH,
    MAX_NAME_LENGTH,
    MAX_RAW_TEXT_LENGTH,
    ExerciseCreate,
    ExerciseResponse,
    ExerciseUpdate,
    clean_search,
)

CONTROL_CHARACTERS = ["\x00", "\x07", "\x1b", "\x7f", "\x9f"]


def error_fields(exc: ValidationError) -> set[str]:
    return {".".join(str(part) for part in error["loc"]) for error in exc.errors()}


# --- name ---------------------------------------------------------------------------------

@pytest.mark.parametrize(("raw", "expected"), [
    ("Squat", "Squat"),
    ("  Bench   press  ", "Bench press"),
    ("Romanian\tdeadlift\n", "Romanian deadlift"),
    ("Pull\u00a0up", "Pull up"),  # non-breaking space
    ("Cafe\u0301 press", "Café press"),  # decomposed -> composed (NFC)
])
def test_name_is_stored_in_one_canonical_form(raw: str, expected: str) -> None:
    name = ExerciseCreate(name=raw).name
    assert name == expected
    assert unicodedata.is_normalized("NFC", name)


def test_name_length_is_counted_after_cleaning() -> None:
    assert ExerciseCreate(name="a" * MAX_NAME_LENGTH).name == "a" * MAX_NAME_LENGTH
    assert ExerciseCreate(name="  " + "a" * MAX_NAME_LENGTH + "  ").name == "a" * MAX_NAME_LENGTH
    with pytest.raises(ValidationError):
        ExerciseCreate(name="a" * (MAX_NAME_LENGTH + 1))


@pytest.mark.parametrize("name", ["", " ", "\t\n", "\u00a0"])
def test_blank_name_rejected(name: str) -> None:
    with pytest.raises(ValidationError) as exc:
        ExerciseCreate(name=name)
    assert error_fields(exc.value) == {"name"}


def test_name_is_required_and_must_be_a_string() -> None:
    for body in ({}, {"name": None}, {"name": 123}, {"name": ["Squat"]}, {"name": {"x": 1}}):
        with pytest.raises(ValidationError):
            ExerciseCreate.model_validate(body)


@pytest.mark.parametrize("char", CONTROL_CHARACTERS)
def test_control_characters_rejected_everywhere(char: str) -> None:
    for body in ({"name": f"Sq{char}uat"}, {"name": "Squat", "muscle_group": f"Le{char}gs"},
                 {"name": "Squat", "equipment": f"Bar{char}"}):
        with pytest.raises(ValidationError, match="control characters"):
            ExerciseCreate.model_validate(body)
    with pytest.raises(ValueError, match="control characters"):
        clean_search(f"sq{char}")


def test_lone_surrogate_in_json_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ExerciseCreate.model_validate_json('{"name": "\\ud800 squat"}')


def test_raw_input_is_capped_before_cleaning() -> None:
    with pytest.raises(ValidationError):
        ExerciseCreate(name="a" + " " * MAX_RAW_TEXT_LENGTH)


# --- muscle_group and equipment -----------------------------------------------------------------

def test_details_are_optional_free_text() -> None:
    body = ExerciseCreate(name="Squat")
    assert body.muscle_group is None and body.equipment is None
    body = ExerciseCreate(name="Squat", muscle_group="  Quads  and glutes ", equipment="Barbell")
    assert body.muscle_group == "Quads and glutes" and body.equipment == "Barbell"


@pytest.mark.parametrize("blank", ["", "   ", None])
def test_blank_details_become_null(blank: str | None) -> None:
    body = ExerciseCreate(name="Squat", muscle_group=blank, equipment=blank)
    assert body.muscle_group is None and body.equipment is None


def test_detail_length_limit() -> None:
    assert ExerciseCreate(name="Squat", equipment="e" * MAX_DETAIL_LENGTH).equipment == "e" * MAX_DETAIL_LENGTH
    with pytest.raises(ValidationError) as exc:
        ExerciseCreate(name="Squat", muscle_group="m" * (MAX_DETAIL_LENGTH + 1))
    assert error_fields(exc.value) == {"muscle_group"}


# --- unknown fields -----------------------------------------------------------------------------

@pytest.mark.parametrize("schema", [ExerciseCreate, ExerciseUpdate])
@pytest.mark.parametrize("field", ["user_id", "is_shared", "id", "created_at", "nmae"])
def test_unknown_fields_are_rejected(schema, field: str) -> None:
    with pytest.raises(ValidationError) as exc:
        schema.model_validate({"name": "Squat", field: 1})
    assert error_fields(exc.value) == {field}


# --- partial update -----------------------------------------------------------------------------

def test_update_changes_only_the_fields_sent() -> None:
    assert ExerciseUpdate.model_validate({}).model_dump(exclude_unset=True) == {}
    assert ExerciseUpdate.model_validate({"name": "  New  name "}).model_dump(exclude_unset=True) == {"name": "New name"}
    assert ExerciseUpdate.model_validate({"equipment": None}).model_dump(exclude_unset=True) == {"equipment": None}
    assert ExerciseUpdate.model_validate({"muscle_group": "  "}).model_dump(exclude_unset=True) == {"muscle_group": None}


def test_update_cannot_remove_the_name() -> None:
    for name in (None, "", "   "):
        with pytest.raises(ValidationError) as exc:
            ExerciseUpdate.model_validate({"name": name})
        assert error_fields(exc.value) == {"name"}


# --- response -----------------------------------------------------------------------------------

def test_response_exposes_is_shared_and_never_the_owner() -> None:
    shared = ExerciseResponse.model_validate(Exercise(id=1, user_id=None, name="Squat"))
    personal = ExerciseResponse.model_validate(Exercise(id=2, user_id=42, name="Row", equipment="Cable"))
    assert shared.model_dump() == {"id": 1, "name": "Squat", "muscle_group": None, "equipment": None, "is_shared": True}
    assert personal.model_dump() == {"id": 2, "name": "Row", "muscle_group": None, "equipment": "Cable", "is_shared": False}
    assert "user_id" not in ExerciseResponse.model_fields


# --- search term --------------------------------------------------------------------------------

def test_search_term_is_cleaned_and_blank_means_no_filter() -> None:
    assert clean_search(None) is None
    assert clean_search("   ") is None
    assert clean_search("  bench   PRESS ") == "bench PRESS"
    assert clean_search("50%_off") == "50%_off"  # wildcards are escaped by the query, not here
    assert clean_search("a" * MAX_NAME_LENGTH) == "a" * MAX_NAME_LENGTH
    with pytest.raises(ValueError):
        clean_search("a" * (MAX_NAME_LENGTH + 1))


# --- invisible and text-direction characters (L2) --------------------------------------------

INVISIBLE = ["\u200b", "\ufeff", *[chr(c) for c in range(0x202A, 0x202F)], *[chr(c) for c in range(0x2066, 0x206A)]]


def test_the_rejected_set_is_exactly_the_reviewed_characters() -> None:
    assert len(INVISIBLE) == 2 + 5 + 4


@pytest.mark.parametrize("char", INVISIBLE, ids=lambda c: f"U+{ord(c):04X}")
@pytest.mark.parametrize("where", ["start", "middle", "end"])
def test_invisible_and_bidi_characters_are_rejected_everywhere(char: str, where: str) -> None:
    text = {"start": f"{char}Squat", "middle": f"Sq{char}uat", "end": f"Squat{char}"}[where]
    for body in ({"name": text}, {"name": "Squat", "muscle_group": text}, {"name": "Squat", "equipment": text}):
        with pytest.raises(ValidationError, match="invisible or text-direction"):
            ExerciseCreate.model_validate(body)
    with pytest.raises(ValidationError, match="invisible or text-direction"):
        ExerciseUpdate.model_validate({"name": text})
    with pytest.raises(ValueError, match="invisible or text-direction"):
        clean_search(text)


@pytest.mark.parametrize("name", [
    "\U0001F4AA Curl",  # flexed biceps
    "\U0001F3CB\uFE0F\u200D\u2640\uFE0F Deadlift",  # woman lifting weights: ZWJ sequence
    "\U0001F468\u200D\U0001F469\u200D\U0001F467 Family carry",  # ZWJ family
    "\U0001F1EC\U0001F1E7 Row",  # flag (regional indicators)
    "1\uFE0F\u20E3 Rep max",  # keycap
    "\U0001F44D\U0001F3FD Push-up",  # skin-tone modifier
])
def test_emoji_sequences_are_accepted_unchanged(name: str) -> None:
    assert ExerciseCreate(name=name).name == name
    assert clean_search(name) == name


def test_zero_width_joiner_is_allowed_on_its_own() -> None:
    assert ExerciseCreate(name="a\u200db").name == "a\u200db"
