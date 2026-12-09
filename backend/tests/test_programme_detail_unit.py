"""GET /programmes/{id} with its weekly schedule, without a database.

The session returns real ORM objects, as the eager-loaded query would. Database ordering and
the statement count (no N+1) are verified against PostgreSQL in the integration tests.
"""
from decimal import Decimal

import pytest

from app.models import Exercise, Programme, ProgrammeDay, ProgrammeExercise
from tests.test_programmes_unit import (
    CREATED,
    NOT_FOUND,
    USER,
    FakeSession,
    make_client,
    programme,
    request,
    sql,
)

SHARED = {"id": 1, "name": "Back squat", "muscle_group": "Legs", "equipment": "Barbell", "is_shared": True}
PERSONAL = {"id": 2, "name": "Cable row", "muscle_group": None, "equipment": None, "is_shared": False}


def scheduled_programme() -> Programme:
    """Days and positions in the order the ordered relationships deliver them."""
    shared = Exercise(id=1, user_id=None, name="Back squat", muscle_group="Legs", equipment="Barbell")
    personal = Exercise(id=2, user_id=USER.id, name="Cable row")
    monday = ProgrammeDay(id=10, day_of_week=0, name="Lower", exercises=[
        ProgrammeExercise(id=100, position=0, exercise=shared, target_sets=5, target_reps=5,
                          target_weight=Decimal("100.00"), rest_seconds=180),
        ProgrammeExercise(id=101, position=1, exercise=shared, target_sets=3, target_reps=8,
                          target_weight=Decimal("62.5"), rest_seconds=None),
        ProgrammeExercise(id=102, position=2, exercise=personal, target_sets=3, target_reps=12,
                          target_weight=None, rest_seconds=60),
    ])
    thursday = ProgrammeDay(id=11, day_of_week=3, name="Upper", exercises=[
        ProgrammeExercise(id=103, position=0, exercise=personal, target_sets=4, target_reps=10,
                          target_weight=Decimal("40.00"), rest_seconds=90),
    ])
    saturday = ProgrammeDay(id=12, day_of_week=5, name="Mobility", exercises=[])
    return programme(status="active", days=[monday, thursday, saturday])


def get_detail(found: Programme | None):
    session = FakeSession(found=found)
    return session, request(make_client(session), "GET", "/programmes/5")


# --- the full detail ------------------------------------------------------------------------------------

def test_detail_returns_the_programme_with_its_schedule() -> None:
    _, response = get_detail(scheduled_programme())
    assert response.status_code == 200
    assert response.json() == {
        "id": 5, "name": "PPL", "status": "active",
        "created_at": "2026-12-08T09:00:00Z", "updated_at": "2026-12-08T09:00:00Z",
        "days": [
            {"id": 10, "day_of_week": 0, "name": "Lower", "exercises": [
                {"id": 100, "position": 0, "exercise": SHARED, "target_sets": 5, "target_reps": 5,
                 "target_weight": "100.00", "rest_seconds": 180},
                {"id": 101, "position": 1, "exercise": SHARED, "target_sets": 3, "target_reps": 8,
                 "target_weight": "62.50", "rest_seconds": None},
                {"id": 102, "position": 2, "exercise": PERSONAL, "target_sets": 3, "target_reps": 12,
                 "target_weight": None, "rest_seconds": 60},
            ]},
            {"id": 11, "day_of_week": 3, "name": "Upper", "exercises": [
                {"id": 103, "position": 0, "exercise": PERSONAL, "target_sets": 4, "target_reps": 10,
                 "target_weight": "40.00", "rest_seconds": 90},
            ]},
            {"id": 12, "day_of_week": 5, "name": "Mobility", "exercises": []},
        ],
    }


def test_a_programme_without_days_has_an_empty_schedule() -> None:
    _, response = get_detail(programme(status="draft", days=[]))
    assert response.status_code == 200 and response.json()["days"] == []


def test_days_come_by_weekday_and_exercises_by_position() -> None:
    days = get_detail(scheduled_programme())[1].json()["days"]
    assert [d["day_of_week"] for d in days] == [0, 3, 5]
    for day in days:
        positions = [e["position"] for e in day["exercises"]]
        assert positions == sorted(positions)


def test_the_relationships_define_the_order_the_endpoint_relies_on() -> None:
    """The eager loads use the relationships' own order_by; this guards that contract."""
    assert [str(c) for c in Programme.days.property.order_by] == ["programme_days.day_of_week"]
    assert [str(c) for c in ProgrammeDay.exercises.property.order_by] == ["programme_exercises.position"]


def test_nested_exercises_never_expose_an_owner() -> None:
    _, response = get_detail(scheduled_programme())
    for day in response.json()["days"]:
        for planned in day["exercises"]:
            assert set(planned["exercise"]) == {"id", "name", "muscle_group", "equipment", "is_shared"}
    assert "user_id" not in response.text and "programme_day_id" not in response.text
    assert "programme_id" not in response.text and "exercise_id" not in response.text


@pytest.mark.parametrize(("stored", "expected"), [
    (Decimal("62.5"), "62.50"), (Decimal("60.00"), "60.00"), (Decimal("100"), "100.00"), (None, None),
])
def test_target_weight_is_a_two_decimal_string(stored, expected) -> None:
    item = ProgrammeExercise(id=1, position=0, exercise=Exercise(id=1, user_id=None, name="Squat"),
                             target_sets=3, target_reps=5, target_weight=stored, rest_seconds=None)
    found = programme(days=[ProgrammeDay(id=1, day_of_week=0, name="D", exercises=[item])])
    assert get_detail(found)[1].json()["days"][0]["exercises"][0]["target_weight"] == expected


# --- lookup, ownership, errors ----------------------------------------------------------------------------

def test_detail_lookup_is_scoped_to_the_user_and_takes_no_lock() -> None:
    session, _ = get_detail(scheduled_programme())
    assert len(session.statements) == 1  # one ORM query; its eager loads are part of it
    text, params = sql(session.statements[0])
    assert "programmes.user_id = %(user_id_1)s" in text and params["user_id_1"] == USER.id
    assert "FOR UPDATE" not in text


def test_missing_and_foreign_programmes_are_the_same_404() -> None:
    """The owner-filtered query finds nothing in both cases."""
    session, response = get_detail(None)
    assert response.status_code == 404 and response.json() == NOT_FOUND
    assert session.commits == 0


def test_requires_a_session() -> None:
    response = request(make_client(signed_in=False), "GET", "/programmes/5")
    assert response.status_code == 401 and response.json() == {"detail": "Not authenticated"}


@pytest.mark.parametrize("programme_id", ["0", "-1", "2147483648", "abc", "1.5"])
def test_invalid_ids_are_422_before_any_database_access(programme_id: str) -> None:
    session = FakeSession(found=scheduled_programme())
    assert request(make_client(session), "GET", f"/programmes/{programme_id}").status_code == 422
    assert session.statements == []


def test_largest_valid_id_reaches_the_lookup() -> None:
    session = FakeSession(found=None)
    assert request(make_client(session), "GET", "/programmes/2147483647").status_code == 404
    assert len(session.statements) == 1


# --- the list stays a summary ---------------------------------------------------------------------------

def test_list_still_returns_summaries_without_days() -> None:
    session = FakeSession(rows=[scheduled_programme(), programme(id=4, name="Other", created_at=CREATED)])
    response = request(make_client(session), "GET", "/programmes")
    assert response.status_code == 200
    for item in response.json():
        assert set(item) == {"id", "name", "status", "created_at", "updated_at"}
