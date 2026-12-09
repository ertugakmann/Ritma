"""Weekly schedule request/response schemas (no database).

Inputs are validated from JSON text, as the endpoint will receive them. Non-ASCII test
inputs are built with chr() so this file stays plain ASCII.
"""
import json
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.models import Exercise, Programme, ProgrammeDay, ProgrammeExercise
from app.schemas.programme import (
    MAX_ID,
    PlannedExerciseIn,
    ProgrammeDayIn,
    ProgrammeDetailResponse,
    ProgrammeResponse,
    ScheduleUpdate,
)
from app.schemas.text import MAX_RAW_TEXT_LENGTH

ZWSP, NUL, ACUTE, E_ACUTE = chr(0x200B), chr(0x00), chr(0x0301), chr(0x00E9)


def planned(**overrides) -> dict:
    return {"exercise_id": 1, "target_sets": 3, "target_reps": 8, **overrides}


def day(day_of_week: int = 0, name: str = "Push", exercises: list | None = None, **extra) -> dict:
    return {"day_of_week": day_of_week, "name": name, "exercises": [planned()] if exercises is None else exercises, **extra}


def schedule(*days: dict, **extra) -> ScheduleUpdate:
    return ScheduleUpdate.model_validate_json(json.dumps({"days": list(days), **extra}))


def rejected(body: dict) -> list[tuple]:
    with pytest.raises(ValidationError) as exc:
        ScheduleUpdate.model_validate_json(json.dumps(body))
    return [(tuple(e["loc"]), e["type"]) for e in exc.value.errors()]


def locs(body: dict) -> set[tuple]:
    return {loc for loc, _ in rejected(body)}


# --- valid schedules ---------------------------------------------------------------------------------

def test_a_full_schedule_is_accepted_in_the_order_sent() -> None:
    body = schedule(
        day(0, "Push", [planned(exercise_id=4, target_sets=5, target_reps=5, target_weight=100, rest_seconds=180),
                        planned(exercise_id=9)]),
        day(3, "Pull", [planned(exercise_id=2, target_weight=60.5)]),
    )
    assert [d.day_of_week for d in body.days] == [0, 3]
    first = body.days[0].exercises
    assert [p.exercise_id for p in first] == [4, 9]  # the list order is the planned order
    assert (first[0].target_weight, first[0].rest_seconds) == (Decimal("100"), 180)
    assert (first[1].target_weight, first[1].rest_seconds) == (None, None)
    assert body.days[1].exercises[0].target_weight == Decimal("60.5")


def test_an_empty_schedule_and_empty_days_are_accepted() -> None:
    assert schedule().days == []
    assert schedule(day(2, "Rest-ish mobility", [])).days[0].exercises == []


def test_the_same_exercise_may_appear_twice_in_a_day() -> None:
    body = schedule(day(0, "Squat twice", [planned(exercise_id=7), planned(exercise_id=7, target_reps=3)]))
    assert [p.exercise_id for p in body.days[0].exercises] == [7, 7]


def test_all_seven_weekdays_in_any_order() -> None:
    body = schedule(*[day(d, f"Day {d}", []) for d in (6, 0, 3, 1, 5, 2, 4)])
    assert sorted(d.day_of_week for d in body.days) == list(range(7))


# --- weekdays ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("weekday", [0, 6])
def test_weekday_bounds_are_accepted(weekday: int) -> None:
    assert schedule(day(weekday)).days[0].day_of_week == weekday


@pytest.mark.parametrize("weekday", [-1, 7, 100, True, 1.0, "1", None])
def test_weekday_must_be_a_strict_integer_from_0_to_6(weekday) -> None:
    assert locs({"days": [day(weekday)]}) == {("days", 0, "day_of_week")}


def test_duplicate_weekdays_are_rejected() -> None:
    errors = rejected({"days": [day(1, "A"), day(4, "B"), day(1, "C")]})
    assert [loc for loc, _ in errors] == [("days",)]
    with pytest.raises(ValidationError, match=r"only once \(repeated: \[1\]\)"):
        ScheduleUpdate.model_validate_json(json.dumps({"days": [day(1, "A"), day(1, "C")]}))


def test_more_than_seven_days_are_rejected() -> None:
    errors = rejected({"days": [day(d % 7, f"D{d}", []) for d in range(8)]})
    assert errors == [(("days",), "too_long")]


# --- day names ---------------------------------------------------------------------------------------

def test_day_names_are_cleaned_like_other_names() -> None:
    body = schedule(day(0, "  Upper   body\tA "), day(1, "Cafe" + ACUTE))
    assert [d.name for d in body.days] == ["Upper body A", "Caf" + E_ACUTE]


@pytest.mark.parametrize("name", ["", "   ", "a" * 101, "x" + " " * MAX_RAW_TEXT_LENGTH, "Push" + NUL, "Push" + ZWSP, None, 5])
def test_invalid_day_names_are_rejected(name) -> None:
    assert locs({"days": [day(0, name)]}) == {("days", 0, "name")}


def test_day_name_length_is_counted_after_cleaning() -> None:
    assert schedule(day(0, "  " + "a" * 100 + "  ")).days[0].name == "a" * 100


# --- planned exercises ---------------------------------------------------------------------------------

def test_thirty_exercises_per_day_are_accepted_and_thirty_one_are_not() -> None:
    assert len(schedule(day(0, "Big", [planned()] * 30)).days[0].exercises) == 30
    assert rejected({"days": [day(0, "Too big", [planned()] * 31)]}) == [(("days", 0, "exercises"), "too_long")]


@pytest.mark.parametrize(("field", "good", "bad"), [
    ("exercise_id", [1, MAX_ID], [0, -1, MAX_ID + 1, True, 1.0, "5", None]),
    ("target_sets", [1, 20], [0, 21, -1, True, 3.0, "3", None]),
    ("target_reps", [1, 100], [0, 101, True, 8.0, "8", "8-10", [8, 10], None]),
    ("rest_seconds", [0, 3600, None], [-1, 3601, True, 90.0, "90"]),
])
def test_integer_targets_have_strict_bounds(field: str, good: list, bad: list) -> None:
    for value in good:
        parsed = schedule(day(0, "D", [planned(**{field: value})])).days[0].exercises[0]
        assert getattr(parsed, field) == value
    for value in bad:
        assert locs({"days": [day(0, "D", [planned(**{field: value})])]}) == {("days", 0, "exercises", 0, field)}, value


@pytest.mark.parametrize(("value", "expected"), [
    (None, None), (0, Decimal("0")), (60, Decimal("60")), (60.5, Decimal("60.5")),
    (62.25, Decimal("62.25")), (9999.99, Decimal("9999.99")), ("60.5", Decimal("60.5")),
])
def test_weight_accepts_up_to_two_decimals_from_0_to_9999_99(value, expected) -> None:
    assert schedule(day(0, "D", [planned(target_weight=value)])).days[0].exercises[0].target_weight == expected


@pytest.mark.parametrize("value", [60.125, 10000, 99999.99, -0.5, -1, True, "NaN", "Infinity", "heavy"])
def test_weight_outside_the_rules_is_rejected(value) -> None:
    assert locs({"days": [day(0, "D", [planned(target_weight=value)])]}) == {("days", 0, "exercises", 0, "target_weight")}


def test_optional_targets_may_be_omitted() -> None:
    parsed = PlannedExerciseIn.model_validate_json('{"exercise_id": 3, "target_sets": 4, "target_reps": 6}')
    assert (parsed.target_weight, parsed.rest_seconds) == (None, None)


@pytest.mark.parametrize("missing", ["exercise_id", "target_sets", "target_reps"])
def test_required_targets_must_be_sent(missing: str) -> None:
    item = planned()
    del item[missing]
    assert locs({"days": [day(0, "D", [item])]}) == {("days", 0, "exercises", 0, missing)}


# --- required structure and client-controlled fields ----------------------------------------------------

def test_days_and_each_days_fields_are_required() -> None:
    assert locs({}) == {("days",)}
    for field in ("day_of_week", "name", "exercises"):
        incomplete = day(0, "D")
        del incomplete[field]
        assert locs({"days": [incomplete]}) == {("days", 0, field)}


@pytest.mark.parametrize("field", ["status", "user_id", "id", "name", "programme_id"])
def test_schedule_level_unknown_fields_are_rejected(field: str) -> None:
    assert locs({"days": [], field: 1}) == {(field,)}


@pytest.mark.parametrize("field", ["id", "programme_id", "position", "user_id", "exercise_count"])
def test_day_level_server_fields_are_rejected(field: str) -> None:
    assert locs({"days": [day(0, "D", **{field: 1})]}) == {("days", 0, field)}


@pytest.mark.parametrize("field", ["id", "position", "programme_day_id", "user_id", "exercise", "name"])
def test_planned_exercise_server_fields_are_rejected(field: str) -> None:
    assert locs({"days": [day(0, "D", [planned(**{field: 1})])]}) == {("days", 0, "exercises", 0, field)}


def test_day_model_can_be_validated_on_its_own() -> None:
    parsed = ProgrammeDayIn.model_validate_json(json.dumps(day(5, " Legs ", [])))
    assert (parsed.day_of_week, parsed.name, parsed.exercises) == (5, "Legs", [])


# --- responses -----------------------------------------------------------------------------------------

STAMP = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


def programme_with_schedule() -> Programme:
    shared = Exercise(id=1, user_id=None, name="Back squat", muscle_group="Legs", equipment="Barbell")
    personal = Exercise(id=2, user_id=42, name="Cable row")
    monday = ProgrammeDay(id=10, day_of_week=0, name="Lower", exercises=[
        ProgrammeExercise(id=100, exercise=shared, target_sets=5, target_reps=5, target_weight=Decimal("100.00"), rest_seconds=180, position=0),
        ProgrammeExercise(id=101, exercise=shared, target_sets=3, target_reps=8, target_weight=Decimal("62.50"), rest_seconds=None, position=1),
    ])
    thursday = ProgrammeDay(id=11, day_of_week=3, name="Upper", exercises=[
        ProgrammeExercise(id=102, exercise=personal, target_sets=4, target_reps=10, target_weight=None, rest_seconds=90, position=0),
    ])
    rest = ProgrammeDay(id=12, day_of_week=5, name="Mobility", exercises=[])
    return Programme(id=3, user_id=42, name="Upper/Lower", status="active", created_at=STAMP, updated_at=STAMP,
                     days=[monday, thursday, rest])


def test_detail_response_serialises_the_whole_schedule() -> None:
    data = json.loads(ProgrammeDetailResponse.model_validate(programme_with_schedule()).model_dump_json())
    assert data == {
        "id": 3, "name": "Upper/Lower", "status": "active",
        "created_at": "2026-12-09T10:00:00Z", "updated_at": "2026-12-09T10:00:00Z",
        "days": [
            {"id": 10, "day_of_week": 0, "name": "Lower", "exercises": [
                {"id": 100, "position": 0,
                 "exercise": {"id": 1, "name": "Back squat", "muscle_group": "Legs", "equipment": "Barbell", "is_shared": True},
                 "target_sets": 5, "target_reps": 5, "target_weight": "100.00", "rest_seconds": 180},
                {"id": 101, "position": 1,
                 "exercise": {"id": 1, "name": "Back squat", "muscle_group": "Legs", "equipment": "Barbell", "is_shared": True},
                 "target_sets": 3, "target_reps": 8, "target_weight": "62.50", "rest_seconds": None},
            ]},
            {"id": 11, "day_of_week": 3, "name": "Upper", "exercises": [
                {"id": 102, "position": 0,
                 "exercise": {"id": 2, "name": "Cable row", "muscle_group": None, "equipment": None, "is_shared": False},
                 "target_sets": 4, "target_reps": 10, "target_weight": None, "rest_seconds": 90},
            ]},
            {"id": 12, "day_of_week": 5, "name": "Mobility", "exercises": []},
        ],
    }


def test_responses_never_expose_an_owner_or_internal_foreign_keys() -> None:
    text = ProgrammeDetailResponse.model_validate(programme_with_schedule()).model_dump_json()
    assert "user_id" not in text and "42" not in text
    assert "programme_day_id" not in text and "programme_id" not in text


def test_position_is_serialised_read_only() -> None:
    """Position is part of the response (stored order), but clients can never send it."""
    detail = ProgrammeDetailResponse.model_validate(programme_with_schedule())
    assert [p.position for p in detail.days[0].exercises] == [0, 1]
    assert [p["position"] for p in json.loads(detail.model_dump_json())["days"][0]["exercises"]] == [0, 1]
    assert "position" not in PlannedExerciseIn.model_fields
    assert locs({"days": [day(0, "D", [planned(position=0)])]}) == {("days", 0, "exercises", 0, "position")}


def weight_json(value: Decimal | None) -> object:
    item = ProgrammeExercise(id=1, exercise=Exercise(id=1, user_id=None, name="Squat"), target_sets=3,
                             target_reps=5, target_weight=value, rest_seconds=None, position=0)
    day_row = ProgrammeDay(id=1, day_of_week=0, name="D", exercises=[item])
    detail = ProgrammeDetailResponse.model_validate(
        Programme(id=1, user_id=9, name="P", status="draft", created_at=STAMP, updated_at=STAMP, days=[day_row]))
    return json.loads(detail.model_dump_json())["days"][0]["exercises"][0]["target_weight"]


@pytest.mark.parametrize(("stored", "expected"), [
    (Decimal("60.00"), "60.00"),  # trailing zeros kept
    (Decimal("62.50"), "62.50"),
    (Decimal("62.5"), "62.50"),  # always two decimals, whatever the Decimal's own exponent
    (Decimal("100"), "100.00"),
    (Decimal("0"), "0.00"),
    (Decimal("0.05"), "0.05"),
    (Decimal("9999.99"), "9999.99"),
    (None, None),
])
def test_weight_is_a_json_string_with_two_decimals(stored, expected) -> None:
    assert weight_json(stored) == expected


def test_weight_stays_an_exact_decimal_in_python() -> None:
    detail = ProgrammeDetailResponse.model_validate(programme_with_schedule())
    weight = detail.days[0].exercises[1].target_weight
    assert isinstance(weight, Decimal) and weight == Decimal("62.50")
    assert detail.model_dump()["days"][0]["exercises"][1]["target_weight"] == Decimal("62.50")


def test_a_programme_without_days_has_an_empty_schedule() -> None:
    bare = Programme(id=4, user_id=42, name="New", status="draft", created_at=STAMP, updated_at=STAMP, days=[])
    assert ProgrammeDetailResponse.model_validate(bare).days == []


def test_programme_summary_response_is_unchanged_and_has_no_days() -> None:
    assert list(ProgrammeResponse.model_fields) == ["id", "name", "status", "created_at", "updated_at"]
    summary = json.loads(ProgrammeResponse.model_validate(programme_with_schedule()).model_dump_json())
    assert set(summary) == {"id", "name", "status", "created_at", "updated_at"}
    assert list(ProgrammeDetailResponse.model_fields) == ["id", "name", "status", "created_at", "updated_at", "days"]
