"""Workout Session API schemas (no database).

Requests are validated from JSON text, as the endpoints will receive them. Responses are
built from real SQLAlchemy model instances.
"""
import json
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import TypeAdapter, ValidationError

from app.models import WorkoutSession, WorkoutSessionExercise, WorkoutSet
from app.schemas.programme import MAX_ID
from app.schemas.workout import (
    SessionCreate,
    SessionExerciseCreate,
    SessionExerciseResponse,
    SessionExerciseUpdate,
    SessionHistoryResponse,
    SessionSetsReplace,
    WorkoutSessionResponse,
    WorkoutSessionSummaryResponse,
    WorkoutSetResponse,
)

STARTED = datetime(2026, 12, 9, 9, 30, tzinfo=UTC)
ENDED = datetime(2026, 12, 9, 10, 45, tzinfo=UTC)


def parse(schema, body: dict):
    return schema.model_validate_json(json.dumps(body))


def error_locs(schema, body: dict) -> set[tuple]:
    with pytest.raises(ValidationError) as exc:
        parse(schema, body)
    return {tuple(e["loc"]) for e in exc.value.errors()}


# --- SessionCreate -----------------------------------------------------------------------------------------

def test_start_without_a_programme_day_is_a_manual_session() -> None:
    assert parse(SessionCreate, {}).programme_day_id is None
    assert parse(SessionCreate, {"programme_day_id": None}).programme_day_id is None


@pytest.mark.parametrize("value", [1, 123, MAX_ID])
def test_start_from_a_programme_day(value: int) -> None:
    assert parse(SessionCreate, {"programme_day_id": value}).programme_day_id == value


@pytest.mark.parametrize("value", [0, -1, MAX_ID + 1, True, False, 1.0, 1.5, "1", [1]])
def test_start_rejects_invalid_programme_day_ids(value) -> None:
    assert error_locs(SessionCreate, {"programme_day_id": value}) == {("programme_day_id",)}


@pytest.mark.parametrize("field", ["user_id", "programme_id", "status", "started_at", "completed_at",
                                   "title", "exercises", "scheduled_date", "local_date"])
def test_start_rejects_server_controlled_fields(field: str) -> None:
    assert error_locs(SessionCreate, {field: 1}) == {(field,)}


# --- SessionExerciseCreate ---------------------------------------------------------------------------------

@pytest.mark.parametrize("value", [1, 42, MAX_ID])
def test_add_exercise_accepts_valid_ids(value: int) -> None:
    assert parse(SessionExerciseCreate, {"exercise_id": value}).exercise_id == value


@pytest.mark.parametrize("value", [0, -5, MAX_ID + 1, True, 2.0, "3", None])
def test_add_exercise_rejects_invalid_ids(value) -> None:
    assert error_locs(SessionExerciseCreate, {"exercise_id": value}) == {("exercise_id",)}


def test_add_exercise_requires_the_id() -> None:
    assert error_locs(SessionExerciseCreate, {}) == {("exercise_id",)}


@pytest.mark.parametrize("field", ["name", "name_snapshot", "position", "completed", "target_sets",
                                   "target_reps", "target_weight", "workout_session_id", "user_id"])
def test_add_exercise_rejects_client_controlled_fields(field: str) -> None:
    assert error_locs(SessionExerciseCreate, {"exercise_id": 1, field: 1}) == {(field,)}


# --- SessionExerciseUpdate ---------------------------------------------------------------------------------

@pytest.mark.parametrize("value", [True, False])
def test_completion_accepts_real_booleans(value: bool) -> None:
    assert parse(SessionExerciseUpdate, {"completed": value}).completed is value


@pytest.mark.parametrize("value", ["true", "false", "yes", 1, 0, 1.0, None, []])
def test_completion_rejects_anything_but_a_boolean(value) -> None:
    assert error_locs(SessionExerciseUpdate, {"completed": value}) == {("completed",)}


def test_completion_is_required_and_the_only_field() -> None:
    assert error_locs(SessionExerciseUpdate, {}) == {("completed",)}
    for field in ("name", "position", "exercise_id", "sets", "target_sets"):
        assert error_locs(SessionExerciseUpdate, {"completed": True, field: 1}) == {(field,)}


# --- SessionSetsReplace ------------------------------------------------------------------------------------

def test_sets_are_accepted_in_the_order_sent() -> None:
    body = parse(SessionSetsReplace, {"sets": [{"reps": 8, "weight": "80.00"}, {"reps": 6, "weight": 82.5}, {"reps": 12}]})
    assert [(s.reps, s.weight) for s in body.sets] == [(8, Decimal("80.00")), (6, Decimal("82.5")), (12, None)]


def test_an_empty_list_removes_all_sets_and_the_list_is_required() -> None:
    assert parse(SessionSetsReplace, {"sets": []}).sets == []
    assert error_locs(SessionSetsReplace, {}) == {("sets",)}
    assert error_locs(SessionSetsReplace, {"sets": None}) == {("sets",)}


def test_at_most_twenty_sets() -> None:
    assert len(parse(SessionSetsReplace, {"sets": [{"reps": 5}] * 20}).sets) == 20
    with pytest.raises(ValidationError) as exc:
        parse(SessionSetsReplace, {"sets": [{"reps": 5}] * 21})
    assert [(tuple(e["loc"]), e["type"]) for e in exc.value.errors()] == [(("sets",), "too_long")]


@pytest.mark.parametrize("reps", [0, 1, 99, 100])
def test_reps_boundaries(reps: int) -> None:
    assert parse(SessionSetsReplace, {"sets": [{"reps": reps}]}).sets[0].reps == reps


@pytest.mark.parametrize("reps", [-1, 101, True, False, 8.0, 8.5, "8", None])
def test_invalid_reps_are_rejected(reps) -> None:
    assert error_locs(SessionSetsReplace, {"sets": [{"reps": reps}]}) == {("sets", 0, "reps")}


def test_reps_are_required() -> None:
    assert error_locs(SessionSetsReplace, {"sets": [{"weight": 50}]}) == {("sets", 0, "reps")}


@pytest.mark.parametrize(("weight", "expected"), [
    (0, Decimal("0")), (80, Decimal("80")), (62.5, Decimal("62.5")), (62.25, Decimal("62.25")),
    ("80.00", Decimal("80.00")), ("0.05", Decimal("0.05")), (9999.99, Decimal("9999.99")), ("9999.99", Decimal("9999.99")),
])
def test_valid_weights_keep_their_exact_decimal_value(weight, expected) -> None:
    parsed = parse(SessionSetsReplace, {"sets": [{"reps": 5, "weight": weight}]}).sets[0].weight
    assert isinstance(parsed, Decimal) and parsed == expected


def test_omitted_or_null_weight_means_not_recorded() -> None:
    body = parse(SessionSetsReplace, {"sets": [{"reps": 10}, {"reps": 10, "weight": None}]})
    assert [s.weight for s in body.sets] == [None, None]


@pytest.mark.parametrize("weight", [62.125, "62.125", 0.001, -0.01, -1, 10000, "10000.00", 99999.99,
                                    True, False, "NaN", "Infinity", "-Infinity", "heavy", [80]])
def test_invalid_weights_are_rejected_not_rounded(weight) -> None:
    assert error_locs(SessionSetsReplace, {"sets": [{"reps": 5, "weight": weight}]}) == {("sets", 0, "weight")}


@pytest.mark.parametrize("field", ["set_number", "completed_at", "id", "workout_session_exercise_id", "user_id", "rpe"])
def test_set_level_server_fields_are_rejected(field: str) -> None:
    assert error_locs(SessionSetsReplace, {"sets": [{"reps": 5, field: 1}]}) == {("sets", 0, field)}


@pytest.mark.parametrize("field", ["entry_id", "completed", "exercise_id", "user_id"])
def test_top_level_unknown_fields_are_rejected(field: str) -> None:
    assert error_locs(SessionSetsReplace, {"sets": [], field: 1}) == {(field,)}


# --- responses: ORM mapping ----------------------------------------------------------------------------------

def entry(**overrides) -> WorkoutSessionExercise:
    values = {"id": 11, "workout_session_id": 3, "position": 0, "exercise_id": 7, "name_snapshot": "Bench press",
              "completed": True, "target_sets": 3, "target_reps": 8, "target_weight": Decimal("62.5"),
              "sets": [WorkoutSet(id=101, set_number=1, reps=8, weight=Decimal("80")),
                       WorkoutSet(id=102, set_number=2, reps=6, weight=Decimal("82.50")),
                       WorkoutSet(id=103, set_number=3, reps=12, weight=None)]}
    return WorkoutSessionExercise(**{**values, **overrides})


def session(**overrides) -> WorkoutSession:
    values = {"id": 3, "user_id": 42, "status": "completed", "title": "Push day", "started_at": STARTED,
              "completed_at": ENDED, "scheduled_date": date(2026, 12, 9), "programme_id": 5, "programme_day_id": 8,
              "exercises": [entry()]}
    return WorkoutSession(**{**values, **overrides})


def detail(orm: WorkoutSession, duration_seconds: int = 4500) -> WorkoutSessionResponse:
    """How the API layer builds it: the ORM attributes plus the computed duration."""
    return WorkoutSessionResponse.model_validate({
        "id": orm.id, "status": orm.status, "title": orm.title, "started_at": orm.started_at,
        "completed_at": orm.completed_at, "local_date": orm.scheduled_date, "duration_seconds": duration_seconds,
        "programme_id": orm.programme_id, "programme_day_id": orm.programme_day_id, "exercises": orm.exercises,
    })


def test_entry_maps_from_the_model_with_name_from_the_snapshot() -> None:
    data = json.loads(SessionExerciseResponse.model_validate(entry()).model_dump_json())
    assert data == {
        "id": 11, "position": 0, "exercise_id": 7, "name": "Bench press", "completed": True,
        "target_sets": 3, "target_reps": 8, "target_weight": "62.50",
        "sets": [{"set_number": 1, "reps": 8, "weight": "80.00"},
                 {"set_number": 2, "reps": 6, "weight": "82.50"},
                 {"set_number": 3, "reps": 12, "weight": None}],
    }


def test_a_deleted_exercise_keeps_its_snapshot_name() -> None:
    data = SessionExerciseResponse.model_validate(entry(exercise_id=None, name_snapshot="Old name")).model_dump(mode="json")
    assert (data["exercise_id"], data["name"]) == (None, "Old name")


def test_unplanned_entry_has_null_targets_and_no_sets() -> None:
    data = SessionExerciseResponse.model_validate(
        entry(target_sets=None, target_reps=None, target_weight=None, completed=False, sets=[])).model_dump(mode="json")
    assert (data["target_sets"], data["target_reps"], data["target_weight"], data["completed"], data["sets"]) == (
        None, None, None, False, [])


@pytest.mark.parametrize(("stored", "expected"), [
    (Decimal("80"), "80.00"), (Decimal("62.5"), "62.50"), (Decimal("0"), "0.00"),
    (Decimal("9999.99"), "9999.99"), (Decimal("80.00"), "80.00"), (None, None),
])
def test_set_weight_is_a_two_decimal_string(stored, expected) -> None:
    set_row = WorkoutSet(set_number=1, reps=5, weight=stored)
    assert json.loads(WorkoutSetResponse.model_validate(set_row).model_dump_json())["weight"] == expected
    assert WorkoutSetResponse.model_validate(set_row).weight == stored  # still an exact Decimal in Python


def test_session_maps_local_date_and_nests_entries() -> None:
    data = json.loads(detail(session()).model_dump_json())
    assert data == {
        "id": 3, "status": "completed", "title": "Push day",
        "started_at": "2026-12-09T09:30:00Z", "completed_at": "2026-12-09T10:45:00Z",
        "local_date": "2026-12-09", "duration_seconds": 4500, "programme_id": 5, "programme_day_id": 8,
        "exercises": [json.loads(SessionExerciseResponse.model_validate(entry()).model_dump_json())],
    }


def test_session_maps_straight_from_the_model_when_the_duration_is_provided() -> None:
    orm = session()
    orm.duration_seconds = 4500  # instance attribute only; the model class is not changed
    assert WorkoutSessionResponse.model_validate(orm).local_date == date(2026, 12, 9)


def test_responses_never_expose_internal_fields() -> None:
    text = detail(session()).model_dump_json()
    for internal in ("user_id", "workout_session_id", "workout_session_exercise_id", "name_snapshot",
                     "scheduled_date", "\"42\"", ":42"):
        assert internal not in text
    # FastAPI serialises with by_alias=True: the public names must survive that too.
    by_alias = detail(session()).model_dump(by_alias=True)
    assert "local_date" in by_alias and "scheduled_date" not in by_alias
    assert by_alias["exercises"][0]["name"] == "Bench press" and "name_snapshot" not in by_alias["exercises"][0]


@pytest.mark.parametrize("status", ["in_progress", "completed", "abandoned"])
def test_every_stored_status_is_accepted(status: str) -> None:
    ended = None if status == "in_progress" else ENDED
    assert detail(session(status=status, completed_at=ended)).status == status


def test_unknown_status_is_rejected() -> None:
    with pytest.raises(ValidationError):
        detail(session(status="paused"))


def test_active_session_has_no_end_and_a_running_duration() -> None:
    data = detail(session(status="in_progress", completed_at=None), duration_seconds=125).model_dump(mode="json")
    assert (data["completed_at"], data["duration_seconds"]) == (None, 125)


def test_naive_timestamps_are_rejected_not_guessed() -> None:
    for overrides in ({"started_at": STARTED.replace(tzinfo=None)}, {"completed_at": ENDED.replace(tzinfo=None)}):
        with pytest.raises(ValidationError):
            detail(session(**overrides))


def test_aware_timestamps_keep_their_instant() -> None:
    plus_two = timezone(timedelta(hours=2))
    response = detail(session(started_at=datetime(2026, 12, 9, 11, 30, tzinfo=plus_two)))
    assert response.started_at == STARTED  # same instant
    assert response.started_at.utcoffset() == timedelta(hours=2)  # not converted to the machine's zone


def test_negative_duration_is_rejected() -> None:
    with pytest.raises(ValidationError):
        detail(session(), duration_seconds=-1)


# --- summary and history -----------------------------------------------------------------------------------------

def summary(**overrides) -> dict:
    values = {"id": 3, "status": "completed", "title": None, "local_date": date(2026, 12, 9),
              "started_at": STARTED, "completed_at": ENDED, "duration_seconds": 4500,
              "exercise_count": 5, "completed_exercise_count": 4, "set_count": 14}
    return {**values, **overrides}


def test_summary_has_counts_and_no_entries() -> None:
    data = json.loads(WorkoutSessionSummaryResponse.model_validate(summary()).model_dump_json())
    assert data == {"id": 3, "status": "completed", "title": None, "local_date": "2026-12-09",
                    "started_at": "2026-12-09T09:30:00Z", "completed_at": "2026-12-09T10:45:00Z",
                    "duration_seconds": 4500, "exercise_count": 5, "completed_exercise_count": 4, "set_count": 14}
    assert "exercises" not in WorkoutSessionSummaryResponse.model_fields


@pytest.mark.parametrize("field", ["duration_seconds", "exercise_count", "completed_exercise_count", "set_count"])
def test_summary_counts_cannot_be_negative(field: str) -> None:
    with pytest.raises(ValidationError):
        WorkoutSessionSummaryResponse.model_validate(summary(**{field: -1}))


def test_summary_rejects_naive_timestamps() -> None:
    with pytest.raises(ValidationError):
        WorkoutSessionSummaryResponse.model_validate(summary(started_at=STARTED.replace(tzinfo=None)))


def test_history_cursor_is_complete_or_absent() -> None:
    last_page = SessionHistoryResponse(items=[WorkoutSessionSummaryResponse.model_validate(summary())])
    assert (last_page.next_before_started_at, last_page.next_before_id) == (None, None)
    page = SessionHistoryResponse(items=[], next_before_started_at=STARTED, next_before_id=3)
    assert json.loads(page.model_dump_json()) == {
        "items": [], "next_before_started_at": "2026-12-09T09:30:00Z", "next_before_id": 3}
    for one_sided in ({"next_before_started_at": STARTED}, {"next_before_id": 3}):
        with pytest.raises(ValidationError, match="both be set or both be null"):
            SessionHistoryResponse(items=[], **one_sided)


def test_history_cursor_values_are_validated() -> None:
    for bad in ({"next_before_started_at": STARTED.replace(tzinfo=None), "next_before_id": 3},
                {"next_before_started_at": STARTED, "next_before_id": 0}):
        with pytest.raises(ValidationError):
            SessionHistoryResponse(items=[], **bad)


# --- current session: nullable at the route, no wrapper ------------------------------------------------------------

def test_current_session_is_the_detail_or_json_null() -> None:
    current = TypeAdapter(WorkoutSessionResponse | None)  # what `response_model=... | None` declares
    assert current.validate_python(None) is None
    assert current.dump_json(None) == b"null"
    active = detail(session(status="in_progress", completed_at=None), duration_seconds=60)
    assert json.loads(current.dump_json(active))["status"] == "in_progress"
