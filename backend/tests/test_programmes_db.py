"""Programme API against real PostgreSQL (throwaway schema): `pytest -m integration`.

Users are registered through the API; programmes are created through it too, except where a
test needs rows the API cannot make (equal timestamps, days, workout history).
"""
import threading
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.orm import Session

from app.core.sessions import SESSION_COOKIE_NAME
from app.models import (
    Exercise, Programme, ProgrammeDay, ProgrammeExercise, User,
    WorkoutSession, WorkoutSessionExercise, WorkoutSet,
)
from tests.auth_helpers import ORIGIN, count, register, token_of

pytestmark = pytest.mark.integration

NOT_FOUND = {"detail": "Programme not found"}
ANOTHER_ACTIVE = {"detail": "Another programme is already active"}


def call(client: TestClient, token: str, method: str, path: str, **kwargs):
    client.cookies.clear()  # send only the session the test names
    return client.request(method, path, headers={**ORIGIN, "Cookie": f"{SESSION_COOKIE_NAME}={token}"}, **kwargs)


def create(client: TestClient, token: str, name: str) -> dict:
    response = call(client, token, "POST", "/programmes", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def act(client: TestClient, token: str, programme_id: int, action: str):
    return call(client, token, "POST", f"/programmes/{programme_id}/{action}")


def user_id(db: Session, email: str) -> int:
    return db.scalar(select(User.id).where(User.email == email))


def stored(db: Session, programme_id: int) -> Programme | None:
    db.expire_all()
    return db.get(Programme, programme_id)


def statuses(db: Session, owner: int) -> dict[str, str]:
    db.expire_all()
    return dict(db.execute(select(Programme.name, Programme.status).where(Programme.user_id == owner)).all())


def active_count(db: Session, owner: int) -> int:
    db.expire_all()
    return db.scalar(select(func.count()).where(Programme.user_id == owner, Programme.status == "active"))


@pytest.fixture
def alice(client: TestClient) -> str:
    return token_of(register(client, "alice@example.com"))


@pytest.fixture
def bob(client: TestClient) -> str:
    return token_of(register(client, "bob@example.com"))


# --- create, timestamps, list ------------------------------------------------------------------------

def test_create_stores_a_draft_owned_by_the_session_user(client: TestClient, db: Session, alice: str) -> None:
    before = datetime.now(UTC)
    body = create(client, alice, "  Push   Pull Legs ")
    assert body["name"] == "Push Pull Legs" and body["status"] == "draft"
    row = stored(db, body["id"])
    assert (row.user_id, row.name, row.status) == (user_id(db, "alice@example.com"), "Push Pull Legs", "draft")
    # Timestamps come from the database and are returned as stored.
    assert row.created_at == row.updated_at
    assert before - timedelta(minutes=1) < row.created_at < datetime.now(UTC) + timedelta(minutes=1)
    assert datetime.fromisoformat(body["created_at"]) == row.created_at
    assert datetime.fromisoformat(body["updated_at"]) == row.updated_at


def test_list_shows_only_the_users_programmes_newest_first(client: TestClient, db: Session, alice: str, bob: str) -> None:
    first = create(client, alice, "First")["id"]
    create(client, bob, "Bob's plan")
    second = create(client, alice, "Second")["id"]
    listed = call(client, alice, "GET", "/programmes").json()
    assert [p["id"] for p in listed] == [second, first]
    assert {p["name"] for p in listed} == {"First", "Second"}
    assert [p["name"] for p in call(client, bob, "GET", "/programmes").json()] == ["Bob's plan"]


def test_equal_creation_times_are_ordered_by_id_descending(client: TestClient, db: Session, alice: str) -> None:
    owner = user_id(db, "alice@example.com")
    tied = [Programme(user_id=owner, name="Tie A"), Programme(user_id=owner, name="Tie B")]
    db.add_all(tied)
    db.commit()  # one transaction: now() and so created_at are identical
    assert tied[0].created_at == tied[1].created_at
    newest = create(client, alice, "Newest")["id"]
    listed = call(client, alice, "GET", "/programmes").json()
    assert [p["id"] for p in listed] == [newest, max(t.id for t in tied), min(t.id for t in tied)]


def test_list_is_empty_for_a_new_user(client: TestClient, alice: str) -> None:
    response = call(client, alice, "GET", "/programmes")
    assert response.status_code == 200 and response.json() == []


# --- ownership isolation -------------------------------------------------------------------------------

@pytest.mark.parametrize(("method", "suffix", "body"), [
    ("GET", "", None),
    ("PATCH", "", {"name": "Hijacked"}),
    ("POST", "/activate", None),
    ("POST", "/archive", None),
    ("DELETE", "", None),
])
def test_another_users_programme_is_indistinguishable_from_a_missing_one(
    client: TestClient, db: Session, alice: str, bob: str, method: str, suffix: str, body
) -> None:
    target = create(client, alice, "Alice's plan")
    kwargs = {"json": body} if body is not None else {}
    foreign = call(client, bob, method, f"/programmes/{target['id']}{suffix}", **kwargs)
    missing = call(client, bob, method, f"/programmes/{target['id'] + 100000}{suffix}", **kwargs)
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json() == NOT_FOUND
    assert "Alice" not in foreign.text
    row = stored(db, target["id"])
    assert (row.name, row.status, row.updated_at) == ("Alice's plan", "draft", datetime.fromisoformat(target["updated_at"]))


def test_rename_and_delete_affect_only_the_owners_programme(client: TestClient, db: Session, alice: str, bob: str) -> None:
    mine = create(client, alice, "Mine")["id"]
    theirs = create(client, bob, "Theirs")["id"]
    assert call(client, alice, "PATCH", f"/programmes/{mine}", json={"name": "Renamed"}).status_code == 200
    assert (stored(db, mine).name, stored(db, theirs).name) == ("Renamed", "Theirs")
    assert call(client, alice, "DELETE", f"/programmes/{mine}").status_code == 204
    assert stored(db, mine) is None and stored(db, theirs) is not None


# --- PATCH and updated_at --------------------------------------------------------------------------------

def test_rename_moves_updated_at_and_a_no_op_does_not(client: TestClient, db: Session, alice: str) -> None:
    body = create(client, alice, "Plan")
    created = datetime.fromisoformat(body["updated_at"])
    renamed = call(client, alice, "PATCH", f"/programmes/{body['id']}", json={"name": "  New   name "})
    assert renamed.status_code == 200 and renamed.json()["name"] == "New name"
    moved = datetime.fromisoformat(renamed.json()["updated_at"])
    assert moved > created and stored(db, body["id"]).updated_at == moved
    for no_op in ({}, {"name": "New name"}):  # nothing to change: no UPDATE, no new timestamp
        response = call(client, alice, "PATCH", f"/programmes/{body['id']}", json=no_op)
        assert response.status_code == 200 and datetime.fromisoformat(response.json()["updated_at"]) == moved
    assert stored(db, body["id"]).updated_at == moved


@pytest.mark.parametrize("body", [{"name": None}, {"name": "   "}, {"status": "active"}, {"user_id": 1}])
def test_invalid_patch_changes_nothing(client: TestClient, db: Session, alice: str, body: dict) -> None:
    target = create(client, alice, "Keep")
    assert call(client, alice, "PATCH", f"/programmes/{target['id']}", json=body).status_code == 422
    row = stored(db, target["id"])
    assert (row.name, row.status) == ("Keep", "draft")


# --- lifecycle ------------------------------------------------------------------------------------------

def test_full_lifecycle_against_the_real_constraints(client: TestClient, db: Session, alice: str) -> None:
    owner = user_id(db, "alice@example.com")
    programme = create(client, alice, "Block")
    pid, created = programme["id"], datetime.fromisoformat(programme["updated_at"])

    activated = act(client, alice, pid, "activate")
    assert activated.status_code == 200 and activated.json()["status"] == "active"
    activated_at = datetime.fromisoformat(activated.json()["updated_at"])
    assert activated_at > created

    again = act(client, alice, pid, "activate")  # already active: 200, nothing written
    assert again.status_code == 200 and datetime.fromisoformat(again.json()["updated_at"]) == activated_at

    blocked = call(client, alice, "DELETE", f"/programmes/{pid}")
    assert blocked.status_code == 409 and blocked.json() == {"detail": "Archive the programme before deleting it"}
    assert stored(db, pid).status == "active"  # unchanged, and the next request is served normally

    archived = act(client, alice, pid, "archive")
    assert archived.status_code == 200 and archived.json()["status"] == "archived"
    archived_at = datetime.fromisoformat(archived.json()["updated_at"])
    assert archived_at > activated_at

    again = act(client, alice, pid, "archive")  # already archived: 200, nothing written
    assert again.status_code == 200 and datetime.fromisoformat(again.json()["updated_at"]) == archived_at

    reactivate = act(client, alice, pid, "activate")
    assert reactivate.status_code == 409 and reactivate.json() == {"detail": "Archived programmes cannot be activated"}
    assert stored(db, pid).status == "archived" and active_count(db, owner) == 0

    assert call(client, alice, "DELETE", f"/programmes/{pid}").status_code == 204
    assert stored(db, pid) is None


def test_second_activation_is_refused_and_nothing_switches(client: TestClient, db: Session, alice: str) -> None:
    owner = user_id(db, "alice@example.com")
    first = create(client, alice, "First")["id"]
    second = create(client, alice, "Second")["id"]
    assert act(client, alice, first, "activate").status_code == 200

    refused = act(client, alice, second, "activate")
    assert refused.status_code == 409 and refused.json() == ANOTHER_ACTIVE
    assert statuses(db, owner) == {"First": "active", "Second": "draft"}
    assert active_count(db, owner) == 1

    # The request after the 409 works, and the intended two-step switch succeeds.
    assert act(client, alice, first, "archive").status_code == 200
    assert act(client, alice, second, "activate").status_code == 200
    assert statuses(db, owner) == {"First": "archived", "Second": "active"}


def test_drafts_and_archived_programmes_do_not_block_activation(client: TestClient, db: Session, alice: str) -> None:
    owner = user_id(db, "alice@example.com")
    old = create(client, alice, "Old")["id"]
    act(client, alice, old, "activate")
    act(client, alice, old, "archive")
    create(client, alice, "Other draft")
    target = create(client, alice, "Target")["id"]
    assert act(client, alice, target, "activate").status_code == 200
    assert statuses(db, owner) == {"Old": "archived", "Other draft": "draft", "Target": "active"}


def test_another_users_active_programme_does_not_block_activation(client: TestClient, db: Session, alice: str, bob: str) -> None:
    bobs = create(client, bob, "Bob active")["id"]
    assert act(client, bob, bobs, "activate").status_code == 200
    mine = create(client, alice, "Alice")["id"]
    assert act(client, alice, mine, "activate").status_code == 200
    assert active_count(db, user_id(db, "alice@example.com")) == 1
    assert active_count(db, user_id(db, "bob@example.com")) == 1


def test_draft_cannot_be_archived(client: TestClient, db: Session, alice: str) -> None:
    pid = create(client, alice, "Draft")["id"]
    response = act(client, alice, pid, "archive")
    assert response.status_code == 409 and response.json() == {"detail": "Only an active programme can be archived"}
    assert stored(db, pid).status == "draft"
    assert call(client, alice, "DELETE", f"/programmes/{pid}").status_code == 204  # the intended path for drafts


def test_the_database_itself_refuses_a_second_active_programme(client: TestClient, db: Session, alice: str) -> None:
    """The partial unique index is the final guard, independent of the API's checks."""
    from sqlalchemy.exc import IntegrityError

    owner = user_id(db, "alice@example.com")
    first, second = create(client, alice, "First")["id"], create(client, alice, "Second")["id"]
    act(client, alice, first, "activate")
    with pytest.raises(IntegrityError) as exc:  # a Core UPDATE runs immediately
        db.execute(update(Programme).where(Programme.id == second).values(status="active"))
    db.rollback()
    assert exc.value.orig.sqlstate == "23505"
    assert exc.value.orig.diag.constraint_name == "uq_programmes_one_active_per_user"
    assert active_count(db, owner) == 1


# --- concurrency -----------------------------------------------------------------------------------------

def test_simultaneous_activation_of_two_drafts_activates_exactly_one(app, db: Session, alice: str) -> None:
    owner = user_id(db, "alice@example.com")
    with TestClient(app, raise_server_exceptions=False) as setup:
        ids = [create(setup, alice, "Race A")["id"], create(setup, alice, "Race B")["id"]]
    barrier = threading.Barrier(2)
    results: dict[int, tuple[int, dict]] = {}
    errors: list[BaseException] = []

    def activate(programme_id: int) -> None:
        try:
            with TestClient(app, raise_server_exceptions=False) as client:  # own app session/connection
                barrier.wait(timeout=5)
                response = act(client, alice, programme_id, "activate")
                results[programme_id] = (response.status_code, response.json())
        except BaseException as error:  # reported below instead of vanishing with the thread
            errors.append(error)

    threads = [threading.Thread(target=activate, args=(pid,), daemon=True) for pid in ids]
    try:
        for thread in threads:
            thread.start()
    finally:
        for thread in threads:
            thread.join(timeout=30)
    assert not any(thread.is_alive() for thread in threads), "a request did not finish"
    assert errors == []
    assert sorted(status for status, _ in results.values()) == [200, 409]
    assert [body for status, body in results.values() if status == 409] == [ANOTHER_ACTIVE]
    assert active_count(db, owner) == 1


def test_activation_racing_an_uncommitted_activation_is_decided_by_the_unique_index(
    app, scoped_engine: Engine, db: Session, alice: str
) -> None:
    """Deterministic version of the race: another transaction holds "First" as active but has
    not committed. The API's pre-check cannot see it, so the request reaches the UPDATE and
    waits on the unique index. Only once PostgreSQL reports that wait do we commit; the
    request must then fail on the index and map it to the same 409."""
    owner = user_id(db, "alice@example.com")
    with TestClient(app, raise_server_exceptions=False) as setup:
        first, second = create(setup, alice, "First")["id"], create(setup, alice, "Second")["id"]

    holder = scoped_engine.connect()
    observer = scoped_engine.connect()
    holder_tx = holder.begin()
    result: dict[str, object] = {}

    def activate_second() -> None:
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                response = act(client, alice, second, "activate")
                result["response"] = (response.status_code, response.json())
        except BaseException as error:
            result["error"] = error

    thread = threading.Thread(target=activate_second, daemon=True)
    try:
        holder.execute(update(Programme).where(Programme.id == first).values(status="active"))  # not committed
        thread.start()
        # Wait (bounded) until PostgreSQL shows the API's UPDATE blocked on a lock.
        deadline = time.monotonic() + 15
        waiting = 0
        while time.monotonic() < deadline and thread.is_alive():
            waiting = observer.execute(text(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                "AND wait_event_type = 'Lock' AND query LIKE 'UPDATE %programmes SET status%'"
            )).scalar()
            observer.rollback()  # fresh snapshot for the next look
            if waiting:
                break
            time.sleep(0.02)  # paces the polling only; the outcome never depends on timing
        assert waiting == 1, "the activation never reached the unique-index wait"
        holder_tx.commit()  # "First" becomes active: the waiting UPDATE must now fail
    finally:
        if holder_tx.is_active:
            holder_tx.rollback()  # never leave the API request blocked
        thread.join(timeout=30)
        holder.close()
        observer.close()
    assert not thread.is_alive() and "error" not in result
    assert result["response"] == (409, ANOTHER_ACTIVE)
    assert statuses(db, owner) == {"First": "active", "Second": "draft"}
    # The failed request left nothing behind: the next one on "Second" is served normally.
    with TestClient(app, raise_server_exceptions=False) as after:
        assert call(after, alice, "GET", f"/programmes/{second}").json()["status"] == "draft"


# --- deletion keeps workout history ---------------------------------------------------------------------

def test_deleting_a_programme_keeps_workout_history(client: TestClient, db: Session, alice: str) -> None:
    owner = user_id(db, "alice@example.com")
    exercise = Exercise(name="Barbell row")  # a shared exercise
    db.add(exercise)
    db.flush()
    pid = create(client, alice, "Pull block")["id"]
    day = ProgrammeDay(programme_id=pid, day_of_week=1, name="Pull")
    db.add(day)
    db.flush()
    planned = ProgrammeExercise(programme_day_id=day.id, exercise_id=exercise.id, target_sets=4, target_reps=8, position=0)
    started = datetime.now(UTC) - timedelta(hours=2)
    session = WorkoutSession(user_id=owner, programme_id=pid, programme_day_id=day.id, status="completed",
                             started_at=started, completed_at=started + timedelta(hours=1))
    db.add_all([planned, session])
    db.flush()
    performed = WorkoutSessionExercise(workout_session_id=session.id, exercise_id=exercise.id, name_snapshot="Barbell row", position=0)
    db.add(performed)
    db.flush()
    logged = WorkoutSet(workout_session_exercise_id=performed.id, set_number=1, reps=8, weight=Decimal("60.00"))
    db.add(logged)
    db.commit()
    ids = {"day": day.id, "planned": planned.id, "session": session.id, "performed": performed.id,
           "set": logged.id, "exercise": exercise.id}

    # Used, then retired: delete is allowed for an archived programme.
    assert act(client, alice, pid, "activate").status_code == 200
    assert call(client, alice, "DELETE", f"/programmes/{pid}").status_code == 409
    assert act(client, alice, pid, "archive").status_code == 200
    response = call(client, alice, "DELETE", f"/programmes/{pid}")
    assert response.status_code == 204 and response.content == b""

    db.expire_all()
    # The plan is gone, with its day and planned exercise.
    assert db.get(Programme, pid) is None
    assert db.get(ProgrammeDay, ids["day"]) is None
    assert db.get(ProgrammeExercise, ids["planned"]) is None
    # The history stays, with its links to the plan cleared.
    kept = db.get(WorkoutSession, ids["session"])
    assert kept is not None and kept.status == "completed"
    assert kept.programme_id is None and kept.programme_day_id is None
    performed_row = db.get(WorkoutSessionExercise, ids["performed"])
    assert performed_row.exercise_id == ids["exercise"] and performed_row.name_snapshot == "Barbell row"
    set_row = db.get(WorkoutSet, ids["set"])
    assert (set_row.reps, set_row.weight) == (8, Decimal("60.00"))
    # The exercise itself is untouched.
    assert db.get(Exercise, ids["exercise"]).name == "Barbell row"
    assert count(db, WorkoutSession) == 1 and count(db, WorkoutSet) == 1
