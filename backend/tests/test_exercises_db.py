"""Exercise API against real PostgreSQL (throwaway schema): `pytest -m integration`.

Users are registered through the API. Shared exercises have no API (seeding is a later
step), so they are inserted directly.
"""
import threading
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.orm import Session

import app.api.routes.exercises as exercise_routes
from app.core.sessions import SESSION_COOKIE_NAME, SESSION_TTL
from app.models import (
    AuthSession, Exercise, Programme, ProgrammeDay, ProgrammeExercise, User,
    WorkoutSession, WorkoutSessionExercise,
)
from tests.auth_helpers import ORIGIN, count, register, token_of

pytestmark = pytest.mark.integration

NOT_FOUND = {"detail": "Exercise not found"}
SHARED = {"detail": "Shared exercises cannot be changed"}
DUPLICATE = {"detail": "An exercise with this name already exists"}


def call(client: TestClient, token: str, method: str, path: str, **kwargs):
    client.cookies.clear()  # send only the session the test names
    headers = {**ORIGIN, "Cookie": f"{SESSION_COOKIE_NAME}={token}"}
    return client.request(method, path, headers=headers, **kwargs)


def create(client: TestClient, token: str, name: str, **fields: str | None):
    return call(client, token, "POST", "/exercises", json={"name": name, **fields})


def names(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [item["name"] for item in response.json()]


def user_id(db: Session, email: str) -> int:
    return db.scalar(select(User.id).where(User.email == email))


def add_shared(db: Session, *names_: str) -> list[int]:
    exercises = [Exercise(name=name) for name in names_]
    db.add_all(exercises)
    db.commit()
    return [exercise.id for exercise in exercises]


def reload(db: Session, exercise_id: int) -> Exercise | None:
    db.expire_all()
    return db.get(Exercise, exercise_id)


@pytest.fixture
def alice(client: TestClient) -> str:
    return token_of(register(client, "alice@example.com"))


@pytest.fixture
def bob(client: TestClient) -> str:
    return token_of(register(client, "bob@example.com"))


# --- listing and search ---------------------------------------------------------------------------

def test_list_shows_shared_and_own_exercises_only(client: TestClient, db: Session, alice: str, bob: str) -> None:
    add_shared(db, "Back squat", "Bench press")
    assert create(client, alice, "Alice row").status_code == 201
    assert create(client, bob, "Bob curl").status_code == 201

    assert names(call(client, alice, "GET", "/exercises")) == ["Alice row", "Back squat", "Bench press"]
    assert names(call(client, bob, "GET", "/exercises")) == ["Back squat", "Bench press", "Bob curl"]
    listed = call(client, alice, "GET", "/exercises").json()
    assert {item["name"]: item["is_shared"] for item in listed} == {"Alice row": False, "Back squat": True, "Bench press": True}
    assert all(set(item) == {"id", "name", "muscle_group", "equipment", "is_shared"} for item in listed)


def test_list_is_empty_for_a_new_user_without_shared_exercises(client: TestClient, alice: str) -> None:
    assert names(call(client, alice, "GET", "/exercises")) == []


def test_list_is_sorted_case_insensitively_with_a_stable_tiebreak(client: TestClient, db: Session, alice: str) -> None:
    [shared_squat] = add_shared(db, "squat")
    for name in ("Zercher squat", "bench press", "Squat", "Arnold press"):
        assert create(client, alice, name).status_code == 201
    listed = call(client, alice, "GET", "/exercises").json()
    assert [item["name"] for item in listed] == ["Arnold press", "bench press", "squat", "Squat", "Zercher squat"]
    assert listed[2]["id"] == shared_squat  # same lower(name): the older id first


def test_search_is_case_insensitive_and_covers_both_scopes(client: TestClient, db: Session, alice: str) -> None:
    add_shared(db, "Back squat", "Bench press")
    create(client, alice, "Goblet SQUAT")
    assert names(call(client, alice, "GET", "/exercises", params={"q": "squat"})) == ["Back squat", "Goblet SQUAT"]
    assert names(call(client, alice, "GET", "/exercises", params={"q": "  BENCH  "})) == ["Bench press"]
    assert names(call(client, alice, "GET", "/exercises", params={"q": "deadlift"})) == []
    assert len(names(call(client, alice, "GET", "/exercises", params={"q": ""}))) == 3


def test_search_never_finds_other_users_exercises(client: TestClient, alice: str, bob: str) -> None:
    create(client, bob, "Secret bob lift")
    assert names(call(client, alice, "GET", "/exercises", params={"q": "secret"})) == []


def test_search_matches_wildcards_literally(client: TestClient, alice: str) -> None:
    for name in ("100% effort", "1000 effort", "a_b", "axb", "back/slash"):
        assert create(client, alice, name).status_code == 201
    assert names(call(client, alice, "GET", "/exercises", params={"q": "100%"})) == ["100% effort"]
    assert names(call(client, alice, "GET", "/exercises", params={"q": "a_b"})) == ["a_b"]
    assert names(call(client, alice, "GET", "/exercises", params={"q": "k/s"})) == ["back/slash"]


# --- reading one -----------------------------------------------------------------------------------

def test_get_own_and_shared_exercise(client: TestClient, db: Session, alice: str) -> None:
    [shared] = add_shared(db, "Back squat")
    own = create(client, alice, "Row", equipment="Cable").json()
    assert call(client, alice, "GET", f"/exercises/{own['id']}").json() == own
    assert call(client, alice, "GET", f"/exercises/{shared}").json()["is_shared"] is True


def test_other_users_exercise_looks_exactly_like_a_missing_one(client: TestClient, alice: str, bob: str) -> None:
    bobs = create(client, bob, "Bob curl").json()["id"]
    foreign = call(client, alice, "GET", f"/exercises/{bobs}")
    missing = call(client, alice, "GET", f"/exercises/{bobs + 1000}")
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json() == NOT_FOUND
    assert "Bob curl" not in foreign.text


# --- creating --------------------------------------------------------------------------------------

def test_create_personal_exercise(client: TestClient, db: Session, alice: str) -> None:
    response = create(client, alice, "  Goblet   squat ", muscle_group="Quads", equipment=" ")
    assert response.status_code == 201
    body = response.json()
    assert body == {"id": body["id"], "name": "Goblet squat", "muscle_group": "Quads", "equipment": None, "is_shared": False}
    stored = reload(db, body["id"])
    assert stored.user_id == user_id(db, "alice@example.com") and stored.name == "Goblet squat"


@pytest.mark.parametrize("duplicate", ["Squat", "SQUAT", "squat", "  Squat  ", "Squat\t"])
def test_duplicate_personal_name_is_409(client: TestClient, db: Session, alice: str, duplicate: str) -> None:
    assert create(client, alice, "Squat").status_code == 201
    response = create(client, alice, duplicate)
    assert response.status_code == 409 and response.json() == DUPLICATE
    assert count(db, Exercise) == 1


def test_unicode_forms_count_as_duplicates(client: TestClient, db: Session, alice: str) -> None:
    assert create(client, alice, "Café press").status_code == 201  # composed
    assert create(client, alice, "Cafe\u0301 press").status_code == 409  # decomposed, same text
    assert count(db, Exercise) == 1


def test_same_name_is_allowed_across_scopes(client: TestClient, db: Session, alice: str, bob: str) -> None:
    add_shared(db, "Squat")
    assert create(client, alice, "Squat").status_code == 201  # same as a shared one (D5)
    assert create(client, bob, "squat").status_code == 201  # same as another user's
    assert count(db, Exercise) == 3


def test_simultaneous_duplicate_creates_give_one_201_and_one_409(app, db: Session, alice: str) -> None:
    barrier = threading.Barrier(2)
    statuses: list[int] = []

    def post() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            barrier.wait(timeout=5)
            statuses.append(create(client, alice, "Race").status_code)

    threads = [threading.Thread(target=post) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(statuses) == [201, 409]
    assert count(db, Exercise) == 1


def test_client_cannot_choose_the_owner(client: TestClient, db: Session, alice: str, bob: str) -> None:
    bob_id = user_id(db, "bob@example.com")
    for body in ({"name": "Sneaky", "user_id": bob_id}, {"name": "Sneaky", "user_id": None}, {"name": "Sneaky", "is_shared": True}):
        assert call(client, alice, "POST", "/exercises", json=body).status_code == 422
    assert count(db, Exercise) == 0


@pytest.mark.parametrize("body", [
    {}, {"name": ""}, {"name": "   "}, {"name": "a" * 101}, {"name": "nul\u0000byte"},
    {"name": 5}, {"name": "Ok", "equipment": "e" * 51},
])
def test_invalid_input_is_422_and_stores_nothing(client: TestClient, db: Session, alice: str, body: dict) -> None:
    assert call(client, alice, "POST", "/exercises", json=body).status_code == 422
    assert count(db, Exercise) == 0


# --- updating --------------------------------------------------------------------------------------

def test_update_own_exercise(client: TestClient, db: Session, alice: str) -> None:
    own = create(client, alice, "Row", muscle_group="Back", equipment="Cable").json()["id"]
    response = call(client, alice, "PATCH", f"/exercises/{own}", json={"name": " Seated  row ", "equipment": None})
    assert response.status_code == 200
    assert response.json() == {"id": own, "name": "Seated row", "muscle_group": "Back", "equipment": None, "is_shared": False}
    stored = reload(db, own)
    assert (stored.name, stored.muscle_group, stored.equipment) == ("Seated row", "Back", None)


def test_update_with_no_fields_changes_nothing(client: TestClient, db: Session, alice: str) -> None:
    own = create(client, alice, "Row", equipment="Cable").json()
    assert call(client, alice, "PATCH", f"/exercises/{own['id']}", json={}).json() == own


def test_case_only_rename_of_own_exercise_is_allowed(client: TestClient, alice: str) -> None:
    own = create(client, alice, "squat").json()["id"]
    response = call(client, alice, "PATCH", f"/exercises/{own}", json={"name": "Squat"})
    assert response.status_code == 200 and response.json()["name"] == "Squat"


def test_rename_into_a_duplicate_is_409_and_changes_nothing(client: TestClient, db: Session, alice: str) -> None:
    create(client, alice, "Squat")
    own = create(client, alice, "Row").json()["id"]
    response = call(client, alice, "PATCH", f"/exercises/{own}", json={"name": "SQUAT"})
    assert response.status_code == 409 and response.json() == DUPLICATE
    assert reload(db, own).name == "Row"


def test_shared_exercise_cannot_be_updated(client: TestClient, db: Session, alice: str) -> None:
    [shared] = add_shared(db, "Back squat")
    response = call(client, alice, "PATCH", f"/exercises/{shared}", json={"name": "Hijacked"})
    assert response.status_code == 403 and response.json() == SHARED
    stored = reload(db, shared)
    assert stored.name == "Back squat" and stored.user_id is None


def test_other_users_exercise_cannot_be_updated(client: TestClient, db: Session, alice: str, bob: str) -> None:
    bobs = create(client, bob, "Bob curl").json()["id"]
    response = call(client, alice, "PATCH", f"/exercises/{bobs}", json={"name": "Hijacked"})
    assert response.status_code == 404 and response.json() == NOT_FOUND
    assert reload(db, bobs).name == "Bob curl"


def test_update_cannot_change_the_owner(client: TestClient, db: Session, alice: str) -> None:
    own = create(client, alice, "Row").json()["id"]
    for body in ({"user_id": None}, {"user_id": user_id(db, "alice@example.com") + 1}, {"is_shared": True}):
        assert call(client, alice, "PATCH", f"/exercises/{own}", json=body).status_code == 422
    assert reload(db, own).user_id == user_id(db, "alice@example.com")


def test_update_of_a_missing_exercise_is_404(client: TestClient, alice: str) -> None:
    response = call(client, alice, "PATCH", "/exercises/999999", json={"name": "X"})
    assert response.status_code == 404 and response.json() == NOT_FOUND


# --- deleting --------------------------------------------------------------------------------------

def test_delete_own_exercise(client: TestClient, db: Session, alice: str) -> None:
    own = create(client, alice, "Row").json()["id"]
    response = call(client, alice, "DELETE", f"/exercises/{own}")
    assert response.status_code == 204 and response.content == b""
    assert reload(db, own) is None
    assert call(client, alice, "DELETE", f"/exercises/{own}").status_code == 404  # already gone


def test_shared_exercise_cannot_be_deleted(client: TestClient, db: Session, alice: str) -> None:
    [shared] = add_shared(db, "Back squat")
    response = call(client, alice, "DELETE", f"/exercises/{shared}")
    assert response.status_code == 403 and response.json() == SHARED
    assert reload(db, shared) is not None


def test_other_users_exercise_cannot_be_deleted(client: TestClient, db: Session, alice: str, bob: str) -> None:
    bobs = create(client, bob, "Bob curl").json()["id"]
    response = call(client, alice, "DELETE", f"/exercises/{bobs}")
    assert response.status_code == 404 and response.json() == NOT_FOUND
    assert reload(db, bobs) is not None


def test_exercise_used_in_a_programme_cannot_be_deleted(client: TestClient, db: Session, alice: str) -> None:
    own = create(client, alice, "Row").json()["id"]
    programme = Programme(user_id=user_id(db, "alice@example.com"), name="Plan")
    db.add(programme)
    db.flush()
    day = ProgrammeDay(programme_id=programme.id, day_of_week=0, name="Pull")
    db.add(day)
    db.flush()
    db.add(ProgrammeExercise(programme_day_id=day.id, exercise_id=own, target_sets=3, target_reps=8, position=0))
    db.commit()

    response = call(client, alice, "DELETE", f"/exercises/{own}")
    assert response.status_code == 409 and response.json() == {"detail": "This exercise is used in a programme"}
    assert reload(db, own) is not None
    # The request's rollback left the connection usable: the next request works.
    assert call(client, alice, "GET", f"/exercises/{own}").status_code == 200


def test_deleting_keeps_workout_history_readable(client: TestClient, db: Session, alice: str) -> None:
    own = create(client, alice, "Row").json()["id"]
    session = WorkoutSession(user_id=user_id(db, "alice@example.com"))
    db.add(session)
    db.flush()
    history = WorkoutSessionExercise(workout_session_id=session.id, exercise_id=own, name_snapshot="Row", position=0)
    db.add(history)
    db.commit()

    assert call(client, alice, "DELETE", f"/exercises/{own}").status_code == 204
    db.expire_all()
    assert history.exercise_id is None and history.name_snapshot == "Row"


# --- authentication ----------------------------------------------------------------------------------

def test_signed_out_requests_are_401_and_change_nothing(client: TestClient, db: Session, alice: str) -> None:
    own = create(client, alice, "Row").json()["id"]
    client.cookies.clear()
    for method, path, body in [("GET", "/exercises", None), ("GET", f"/exercises/{own}", None),
                               ("POST", "/exercises", {"name": "X"}), ("PATCH", f"/exercises/{own}", {"name": "X"}),
                               ("DELETE", f"/exercises/{own}", None)]:
        kwargs = {"json": body} if body is not None else {}
        assert client.request(method, path, headers=ORIGIN, **kwargs).status_code == 401
    assert reload(db, own).name == "Row" and count(db, Exercise) == 1


@pytest.mark.parametrize("outcome", ["200", "201", "204", "403", "404", "409", "422"])
def test_an_ageing_session_is_refreshed_whatever_the_response(client: TestClient, db: Session, alice: str, outcome: str) -> None:
    """Sliding expiry extends the session in the database; the browser must get the
    matching cookie even when the request then fails, or it would drop the cookie early."""
    own = create(client, alice, "Row").json()["id"]
    [shared] = add_shared(db, "Back squat")
    method, path, body, status = {
        "200": ("GET", "/exercises", None, 200),
        "201": ("POST", "/exercises", {"name": "Squat"}, 201),
        "204": ("DELETE", f"/exercises/{own}", None, 204),
        "403": ("PATCH", f"/exercises/{shared}", {"name": "Hijacked"}, 403),
        "404": ("GET", "/exercises/999999", None, 404),
        "409": ("POST", "/exercises", {"name": "ROW"}, 409),
        "422": ("POST", "/exercises", {"name": ""}, 422),
    }[outcome]
    db.execute(update(AuthSession).values(expires_at=datetime.now(UTC) + timedelta(days=1)))  # ageing
    db.commit()

    response = call(client, alice, method, path, **({"json": body} if body is not None else {}))
    assert response.status_code == status
    [cookie] = response.headers.get_list("set-cookie")  # exactly one
    assert token_of(response) == alice  # same token, never a new one
    parts = {part.strip().lower() for part in cookie.split(";")}
    max_age = int(SESSION_TTL.total_seconds())
    assert {"httponly", "secure", "samesite=lax", "path=/", f"max-age={max_age}"} <= parts
    assert not any(part.startswith("domain") for part in parts)
    # Database and cookie agree: both now end a full lifetime from now.
    db.expire_all()
    left = db.scalar(select(AuthSession.expires_at)) - datetime.now(UTC)
    assert timedelta(seconds=max_age) - timedelta(minutes=1) < left <= timedelta(seconds=max_age)
    # Fresh again: the next request neither writes nor re-issues.
    assert "set-cookie" not in call(client, alice, "GET", "/exercises").headers


# --- concurrency and search edge cases (review fixes) ---------------------------------------------------

def test_patch_racing_a_concurrent_delete_is_404(
    client: TestClient, db: Session, alice: str, scoped_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    own = create(client, alice, "Row").json()["id"]
    load = exercise_routes._get_owned

    def load_then_lose_the_row(session: Session, user: User, exercise_id: int) -> Exercise:
        exercise = load(session, user, exercise_id)
        with scoped_engine.begin() as conn:  # another request deletes it in between
            conn.execute(delete(Exercise).where(Exercise.id == exercise_id))
        return exercise

    monkeypatch.setattr(exercise_routes, "_get_owned", load_then_lose_the_row)
    response = call(client, alice, "PATCH", f"/exercises/{own}", json={"name": "New"})
    assert response.status_code == 404 and response.json() == NOT_FOUND
    monkeypatch.undo()
    assert reload(db, own) is None
    assert call(client, alice, "GET", "/exercises").status_code == 200  # later requests are fine


def test_search_matches_a_backslash_literally(client: TestClient, alice: str) -> None:
    for name in ("Cable\\rope", "Cable rope", "Cable/rope", "Cable%rope"):
        assert create(client, alice, name).status_code == 201
    assert names(call(client, alice, "GET", "/exercises", params={"q": "\\"})) == ["Cable\\rope"]
    assert names(call(client, alice, "GET", "/exercises", params={"q": "e\\r"})) == ["Cable\\rope"]
