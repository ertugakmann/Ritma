"""PUT /programmes/{id}/schedule without a database.

The session hands the endpoint real ORM objects and imitates what PostgreSQL does on flush
(ids for new rows, links to exercises, the new updated_at), so the endpoint's own logic runs
unchanged. Real cascades, SET NULL and lock behaviour are covered by the PostgreSQL tests.
"""
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql.elements import ClauseElement

from app.models import Exercise, Programme, ProgrammeDay, ProgrammeExercise
from tests.test_programmes_unit import NOT_FOUND, ORIGIN, USER, FakeSession, make_client, programme, request, sql

LATER = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
CATALOGUE = {
    1: Exercise(id=1, user_id=None, name="Back squat"),  # shared
    2: Exercise(id=2, user_id=USER.id, name="My row"),  # the user's own
    3: Exercise(id=3, user_id=99, name="Their curl"),  # someone else's
}
VISIBLE = {1, 2}  # what the owner-filtered exercise query can return


class ScheduleSession(FakeSession):
    """scalar(): the locked lookup and the reload both return `found`.
    scalars(): the exercise check, answered with the ids visible to the user.
    flush(): ids for new rows, exercise links and the database's new updated_at."""

    def __init__(self, found=None, *, flush_error: Exception | None = None) -> None:
        super().__init__(found=found)
        self.flush_error = flush_error
        self.updated_at_was_sql = False
        self.updated_at_sql: str | None = None
        self._next_id = 500

    def scalars(self, statement):
        self.statements.append(statement)
        return SimpleNamespace(all=lambda: sorted(VISIBLE))

    def flush(self) -> None:
        self.calls.append("flush")
        if self.flush_error:
            raise self.flush_error
        target = self.found
        self.updated_at_was_sql = isinstance(target.updated_at, ClauseElement)
        if self.updated_at_was_sql:
            self.updated_at_sql = str(target.updated_at.compile(dialect=postgresql.dialect()))
        target.updated_at = LATER  # what the database clock gives
        for day in target.days:
            if day.id is None:
                day.id, self._next_id = self._next_id, self._next_id + 1
            for planned in day.exercises:
                if planned.id is None:
                    planned.id, self._next_id = self._next_id, self._next_id + 1
                planned.exercise = CATALOGUE[planned.exercise_id]


def existing_programme(status: str = "draft") -> Programme:
    """Mon (id 10) with two planned exercises, Wed (id 11) empty, Fri (id 12) with one."""
    shared, mine = CATALOGUE[1], CATALOGUE[2]
    return programme(status=status, days=[
        ProgrammeDay(id=10, day_of_week=0, name="Mon", exercises=[
            ProgrammeExercise(id=100, position=0, exercise_id=1, exercise=shared, target_sets=3, target_reps=5),
            ProgrammeExercise(id=101, position=1, exercise_id=2, exercise=mine, target_sets=3, target_reps=8),
        ]),
        ProgrammeDay(id=11, day_of_week=2, name="Wed", exercises=[]),
        ProgrammeDay(id=12, day_of_week=4, name="Fri", exercises=[
            ProgrammeExercise(id=102, position=0, exercise_id=1, exercise=shared, target_sets=5, target_reps=5),
        ]),
    ])


def planned(exercise_id: int, sets: int = 3, reps: int = 5, **extra) -> dict:
    return {"exercise_id": exercise_id, "target_sets": sets, "target_reps": reps, **extra}


def put(session, body: dict, programme_id: int = 5, *, signed_in: bool = True, headers: dict | None = None):
    client = make_client(session, signed_in=signed_in)
    return client.put(f"/programmes/{programme_id}/schedule", json=body, headers=ORIGIN if headers is None else headers)


def exercise_queries(session) -> list:
    return [s for s in session.statements if "FROM exercises" in sql(s)[0]]


# --- replacement --------------------------------------------------------------------------------------

@pytest.mark.parametrize("status", ["draft", "active"])
def test_schedule_is_replaced_for_draft_and_active_programmes(status: str) -> None:
    session = ScheduleSession(found=existing_programme(status))
    response = put(session, {"days": [{"day_of_week": 1, "name": "Tue", "exercises": [planned(1)]}]})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == status
    assert [(d["day_of_week"], d["name"]) for d in body["days"]] == [(1, "Tue")]
    assert session.calls == ["flush", "commit"] and session.commits == 1


def test_kept_weekdays_keep_their_rows_new_ones_are_added_and_omitted_ones_removed() -> None:
    session = ScheduleSession(found=existing_programme())
    response = put(session, {"days": [
        {"day_of_week": 0, "name": "  Lower   A ", "exercises": [planned(2)]},  # kept and renamed
        {"day_of_week": 2, "name": "Wed", "exercises": []},  # kept
        {"day_of_week": 3, "name": "Thu", "exercises": [planned(1)]},  # new
    ]})  # Friday (4) is left out
    assert response.status_code == 200
    days = {d["day_of_week"]: d for d in response.json()["days"]}
    assert set(days) == {0, 2, 3}
    assert (days[0]["id"], days[0]["name"]) == (10, "Lower A")  # same row as before
    assert days[2]["id"] == 11
    assert days[3]["id"] not in {10, 11, 12}  # a new row
    assert 4 not in days and all(d.day_of_week != 4 for d in session.found.days)


def test_planned_exercises_are_replaced_in_the_submitted_order() -> None:
    session = ScheduleSession(found=existing_programme())
    response = put(session, {"days": [{"day_of_week": 0, "name": "Mon", "exercises": [
        planned(2, 4, 6, target_weight="62.5", rest_seconds=120),
        planned(1, 3, 5),
        planned(2, 2, 10, target_weight=40),  # the same exercise again: allowed
    ]}]})
    exercises = response.json()["days"][0]["exercises"]
    assert [e["position"] for e in exercises] == [0, 1, 2]
    assert [e["exercise"]["id"] for e in exercises] == [2, 1, 2]
    assert [e["target_weight"] for e in exercises] == ["62.50", None, "40.00"]
    assert {e["id"] for e in exercises}.isdisjoint({100, 101})  # the old planned exercises are gone
    assert exercises[0] == {"id": exercises[0]["id"], "position": 0,
                            "exercise": {"id": 2, "name": "My row", "muscle_group": None, "equipment": None, "is_shared": False},
                            "target_sets": 4, "target_reps": 6, "target_weight": "62.50", "rest_seconds": 120}


def test_an_empty_schedule_removes_every_day() -> None:
    session = ScheduleSession(found=existing_programme())
    response = put(session, {"days": []})
    assert response.status_code == 200 and response.json()["days"] == []
    assert session.found.days == [] and exercise_queries(session) == []  # nothing to check


def test_an_empty_exercise_list_keeps_the_day_without_exercises() -> None:
    session = ScheduleSession(found=existing_programme())
    response = put(session, {"days": [{"day_of_week": 0, "name": "Mon", "exercises": []}]})
    assert response.json()["days"] == [{"id": 10, "day_of_week": 0, "name": "Mon", "exercises": []}]


def test_shared_and_own_exercises_are_accepted() -> None:
    response = put(ScheduleSession(found=existing_programme()),
                   {"days": [{"day_of_week": 0, "name": "Mon", "exercises": [planned(1), planned(2)]}]})
    assert response.status_code == 200
    assert [e["exercise"]["is_shared"] for e in response.json()["days"][0]["exercises"]] == [True, False]


def test_updated_at_is_set_by_the_database() -> None:
    session = ScheduleSession(found=existing_programme())
    response = put(session, {"days": []})
    assert session.updated_at_was_sql  # the database clock, not a client or Python value
    # clock_timestamp(): the time of the write, after the row lock. now() would be the
    # transaction start, which can precede the lock wait and go backwards.
    assert session.updated_at_sql == "clock_timestamp()"
    assert response.json()["updated_at"] == "2026-12-09T12:00:00Z"


def test_the_result_is_read_back_inside_the_transaction() -> None:
    session = ScheduleSession(found=existing_programme())
    put(session, {"days": []})
    assert session.calls == ["flush", "commit"]
    reload = session.statements[-1]
    assert "FROM programmes" in sql(reload)[0]
    assert reload.get_execution_options().get("populate_existing") is True  # fresh collections


# --- exercise references ----------------------------------------------------------------------------------

def test_another_users_exercise_and_a_missing_one_get_the_same_422() -> None:
    responses = [
        put(ScheduleSession(found=existing_programme()),
            {"days": [{"day_of_week": 0, "name": "Mon", "exercises": [planned(1), planned(ref)]}]})
        for ref in (3, 999)  # someone else's personal exercise, then one that does not exist
    ]
    assert [r.status_code for r in responses] == [422, 422]
    assert responses[0].json() == responses[1].json() == {"detail": [
        {"loc": ["body", "days", 0, "exercises", 1, "exercise_id"], "msg": "Unknown exercise", "type": "value_error"},
    ]}
    assert "Their curl" not in responses[0].text


def test_every_offending_position_is_reported_and_nothing_is_changed() -> None:
    session = ScheduleSession(found=existing_programme())
    before = [(d.id, d.day_of_week, [p.id for p in d.exercises]) for d in session.found.days]
    response = put(session, {"days": [
        {"day_of_week": 0, "name": "Mon", "exercises": [planned(3), planned(1), planned(3)]},
        {"day_of_week": 6, "name": "Sun", "exercises": [planned(404)]},
    ]})
    assert response.status_code == 422
    assert [tuple(e["loc"]) for e in response.json()["detail"]] == [
        ("body", "days", 0, "exercises", 0, "exercise_id"),
        ("body", "days", 0, "exercises", 2, "exercise_id"),
        ("body", "days", 1, "exercises", 0, "exercise_id"),
    ]
    assert session.calls == [] and session.commits == 0  # rejected before any change
    assert [(d.id, d.day_of_week, [p.id for p in d.exercises]) for d in session.found.days] == before


def test_exercises_are_checked_with_one_locked_bulk_query() -> None:
    session = ScheduleSession(found=existing_programme())
    days = [{"day_of_week": d, "name": f"D{d}", "exercises": [planned(1 + (i % 2)) for i in range(30)]} for d in range(7)]
    assert put(session, {"days": days}).status_code == 200  # 210 references
    [query] = exercise_queries(session)
    text, params = sql(query)
    assert "FOR KEY SHARE" in text  # blocks deleting them, not renaming or other schedules
    assert "exercises.user_id IS NULL OR exercises.user_id = " in text and USER.id in params.values()
    assert sorted(next(v for v in params.values() if isinstance(v, list))) == [1, 2]  # distinct ids only


def test_duplicate_references_are_allowed_and_checked_once() -> None:
    session = ScheduleSession(found=existing_programme())
    response = put(session, {"days": [{"day_of_week": 0, "name": "Mon", "exercises": [planned(1), planned(1), planned(1)]}]})
    assert response.status_code == 200 and len(response.json()["days"][0]["exercises"]) == 3
    assert len(exercise_queries(session)) == 1


# --- programme lookup, lifecycle, auth ----------------------------------------------------------------------

def test_the_programme_is_locked_and_scoped_to_the_user() -> None:
    session = ScheduleSession(found=existing_programme())
    put(session, {"days": []})
    text, params = sql(session.statements[0])
    assert "FOR UPDATE" in text and "programmes.user_id = %(user_id_1)s" in text and params["user_id_1"] == USER.id


def test_archived_programme_cannot_be_edited_and_stays_unchanged() -> None:
    target = existing_programme("archived")
    session = ScheduleSession(found=target)
    response = put(session, {"days": []})
    assert response.status_code == 409 and response.json() == {"detail": "Archived programmes cannot be edited"}
    assert [d.id for d in target.days] == [10, 11, 12]
    assert session.calls == [] and exercise_queries(session) == []


def test_missing_or_foreign_programme_is_the_same_404() -> None:
    session = ScheduleSession(found=None)
    response = put(session, {"days": [{"day_of_week": 0, "name": "Mon", "exercises": [planned(1)]}]})
    assert response.status_code == 404 and response.json() == NOT_FOUND
    assert session.calls == [] and exercise_queries(session) == []


def test_requires_a_session_and_an_allowed_origin() -> None:
    assert put(ScheduleSession(found=existing_programme()), {"days": []}, signed_in=False).status_code == 401
    session = ScheduleSession(found=existing_programme())
    assert put(session, {"days": []}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert session.statements == []


@pytest.mark.parametrize("programme_id", ["0", "-1", "2147483648", "abc"])
def test_invalid_programme_ids_are_422_before_any_database_access(programme_id: str) -> None:
    session = ScheduleSession(found=existing_programme())
    assert put(session, {"days": []}, programme_id=programme_id).status_code == 422
    assert session.statements == []


def test_invalid_body_is_422_before_any_database_access() -> None:
    session = ScheduleSession(found=existing_programme())
    for body in ({}, {"days": [{"day_of_week": 0, "name": "Mon", "exercises": [planned(1, position=0)]}]},
                 {"days": [{"day_of_week": 1, "name": "A", "exercises": []}, {"day_of_week": 1, "name": "B", "exercises": []}]}):
        assert put(session, body).status_code == 422
    assert session.statements == []


# --- failures -----------------------------------------------------------------------------------------------

def test_a_failed_flush_commits_nothing() -> None:
    error = IntegrityError("INSERT ...", {}, Exception("SECRET-DB-DETAIL"))
    session = ScheduleSession(found=existing_programme(), flush_error=error)
    response = put(session, {"days": [{"day_of_week": 3, "name": "Thu", "exercises": [planned(1)]}]})
    assert response.status_code == 500 and response.json() == {"detail": "Internal server error"}
    assert session.commits == 0  # the transaction is discarded: no partial schedule is stored
    assert "SECRET-DB-DETAIL" not in response.text
