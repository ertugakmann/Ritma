"""Programme request/response schemas (no database)."""
import unicodedata
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.models import Programme
from app.schemas.programme import (
    MAX_PROGRAMME_NAME_LENGTH,
    ProgrammeCreate,
    ProgrammeResponse,
    ProgrammeUpdate,
)
from app.schemas.text import MAX_RAW_TEXT_LENGTH

CONTROL = ["\x00", "\x07", "\x1b", "\x7f", "\x9f"]
INVISIBLE = ["\u200b", "\ufeff", *[chr(c) for c in range(0x202A, 0x202F)], *[chr(c) for c in range(0x2066, 0x206A)]]


def error_fields(exc: ValidationError) -> set[str]:
    return {".".join(str(part) for part in error["loc"]) for error in exc.errors()}


# --- valid names and cleaning ------------------------------------------------------------------

@pytest.mark.parametrize(("raw", "expected"), [
    ("Push Pull Legs", "Push Pull Legs"),
    ("5/3/1 (BBB)", "5/3/1 (BBB)"),
    ("  Upper   lower  ", "Upper lower"),
    ("Full\tbody\nA", "Full body A"),
    ("Strength\u00a0block", "Strength block"),  # non-breaking space
    ("Cafe\u0301 circuit", "Caf\u00e9 circuit"),  # decomposed -> composed (NFC)
    ("\U0001F3CB\ufe0f\u200d\u2640\ufe0f Block", "\U0001F3CB\ufe0f\u200d\u2640\ufe0f Block"),  # ZWJ emoji kept
])
def test_names_are_stored_in_one_canonical_form(raw: str, expected: str) -> None:
    for name in (ProgrammeCreate(name=raw).name, ProgrammeUpdate(name=raw).name):
        assert name == expected
        assert unicodedata.is_normalized("NFC", name)


def test_name_length_is_counted_after_cleaning() -> None:
    longest = "a" * MAX_PROGRAMME_NAME_LENGTH
    assert ProgrammeCreate(name=longest).name == longest
    assert ProgrammeCreate(name=f"   {longest}   ").name == longest
    with pytest.raises(ValidationError) as exc:
        ProgrammeCreate(name=longest + "a")
    assert error_fields(exc.value) == {"name"}


def test_raw_input_is_capped_before_cleaning() -> None:
    with pytest.raises(ValidationError):
        ProgrammeCreate(name="a" + " " * MAX_RAW_TEXT_LENGTH)


@pytest.mark.parametrize("name", ["", " ", "\t\n", "\u00a0"])
@pytest.mark.parametrize("schema", [ProgrammeCreate, ProgrammeUpdate])
def test_blank_names_are_rejected(schema, name: str) -> None:
    with pytest.raises(ValidationError) as exc:
        schema.model_validate({"name": name})
    assert error_fields(exc.value) == {"name"}


@pytest.mark.parametrize("value", [None, 123, 1.5, True, ["PPL"], {"x": 1}])
def test_create_needs_a_string_name(value) -> None:
    with pytest.raises(ValidationError):
        ProgrammeCreate.model_validate({"name": value})
    with pytest.raises(ValidationError):
        ProgrammeCreate.model_validate({})


@pytest.mark.parametrize("char", CONTROL, ids=lambda c: f"U+{ord(c):04X}")
@pytest.mark.parametrize("schema", [ProgrammeCreate, ProgrammeUpdate])
def test_control_characters_are_rejected(schema, char: str) -> None:
    with pytest.raises(ValidationError, match="control characters"):
        schema.model_validate({"name": f"Push{char}Pull"})


@pytest.mark.parametrize("char", INVISIBLE, ids=lambda c: f"U+{ord(c):04X}")
@pytest.mark.parametrize("where", ["start", "middle", "end"])
def test_invisible_and_bidi_characters_are_rejected(char: str, where: str) -> None:
    name = {"start": f"{char}PPL", "middle": f"P{char}PL", "end": f"PPL{char}"}[where]
    for schema in (ProgrammeCreate, ProgrammeUpdate):
        with pytest.raises(ValidationError, match="invisible or text-direction"):
            schema.model_validate({"name": name})


def test_lone_surrogate_in_json_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ProgrammeCreate.model_validate_json('{"name": "\\ud800 block"}')


# --- unknown fields: no client-chosen id, owner or status -----------------------------------------

@pytest.mark.parametrize("field", ["id", "user_id", "status", "created_at", "updated_at", "days", "nmae"])
@pytest.mark.parametrize("schema", [ProgrammeCreate, ProgrammeUpdate])
def test_unknown_fields_are_rejected(schema, field: str) -> None:
    with pytest.raises(ValidationError) as exc:
        schema.model_validate({"name": "PPL", field: "active"})
    assert error_fields(exc.value) == {field}


@pytest.mark.parametrize("status", ["active", "archived", "draft"])
def test_status_cannot_be_changed_through_patch(status: str) -> None:
    with pytest.raises(ValidationError) as exc:
        ProgrammeUpdate.model_validate({"status": status})
    assert error_fields(exc.value) == {"status"}


# --- PATCH semantics ------------------------------------------------------------------------------

def test_empty_patch_is_a_valid_no_op() -> None:
    body = ProgrammeUpdate.model_validate({})
    assert body.model_dump(exclude_unset=True) == {}


def test_omitted_name_means_unchanged_and_a_sent_name_is_cleaned() -> None:
    assert "name" not in ProgrammeUpdate.model_validate({}).model_fields_set
    assert ProgrammeUpdate.model_validate({"name": "  New   name "}).model_dump(exclude_unset=True) == {"name": "New name"}


def test_explicit_null_name_is_rejected() -> None:
    with pytest.raises(ValidationError) as exc:
        ProgrammeUpdate.model_validate({"name": None})
    assert error_fields(exc.value) == {"name"}
    assert "Name cannot be removed" in str(exc.value)


# --- response -------------------------------------------------------------------------------------

def make_programme(**overrides) -> Programme:
    stamp = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    fields = {"id": 3, "user_id": 42, "name": "PPL", "status": "active", "created_at": stamp, "updated_at": stamp}
    return Programme(**{**fields, **overrides})


def test_response_has_exactly_the_public_fields() -> None:
    response = ProgrammeResponse.model_validate(make_programme())
    assert response.model_dump() == {
        "id": 3, "name": "PPL", "status": "active",
        "created_at": datetime(2026, 12, 8, 12, 0, tzinfo=UTC),
        "updated_at": datetime(2026, 12, 8, 12, 0, tzinfo=UTC),
    }
    assert "user_id" not in ProgrammeResponse.model_fields and "days" not in ProgrammeResponse.model_fields


def test_response_json_has_iso_timestamps_and_no_owner() -> None:
    text = ProgrammeResponse.model_validate(make_programme(status="draft")).model_dump_json()
    assert text == ('{"id":3,"name":"PPL","status":"draft",'
                    '"created_at":"2026-12-08T12:00:00Z","updated_at":"2026-12-08T12:00:00Z"}')
    assert "42" not in text and "user_id" not in text


@pytest.mark.parametrize("status", ["draft", "active", "archived"])
def test_every_stored_status_serialises(status: str) -> None:
    assert ProgrammeResponse.model_validate(make_programme(status=status)).status == status


def test_response_refuses_a_status_outside_the_lifecycle() -> None:
    with pytest.raises(ValidationError):
        ProgrammeResponse.model_validate(make_programme(status="bogus"))
