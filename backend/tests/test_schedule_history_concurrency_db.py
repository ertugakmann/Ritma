"""Is schedule_history's id order the order the changes were made? Real concurrent requests against
PostgreSQL (`pytest -m integration`).

History rows are ordered by id, and a sequence hands out ids at insert time, not commit time, so the
order is only trustworthy if two writers for one user can never insert at once. They can't, for two
reasons these tests pin down:
- the same programme: every writer first takes that programme's row lock (SELECT ... FOR UPDATE)
  and keeps it until it commits, so the second writer inserts only after the first has committed;
- different programmes: only one can be active (partial unique index), and activating a second
  one is refused (409) while the first is still active, or waits on that index until the other
  transaction ends, so there is never a second writer in flight.
Each test holds the first transaction open at its commit and watches the second.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.models import Programme, ScheduleHistory
from tests.test_programme_schedule_db import (  # noqa: F401  (fixtures used by name)
    TIMEOUT, Gate, alice, call, create_programme, exercises, gated_app, in_thread, put_schedule, user_id,
    wait_for_lock_wait,
)

pytestmark = pytest.mark.integration

ANOTHER_ACTIVE = {"detail": "Another programme is already active"}


def days(*weekdays: int) -> list[dict]:
    return [{"day_of_week": w, "name": f"D{w}", "exercises": []} for w in weekdays]


def programme(client: TestClient, token: str, name: str, *weekdays: int, activate: bool = False) -> int:
    pid = create_programme(client, token, name)
    assert put_schedule(client, token, pid, days(*weekdays)).status_code == 200
    if activate:
        assert call(client, token, "POST", f"/programmes/{pid}/activate").status_code == 200
    return pid


def rows(engine: Engine, owner: int) -> list[tuple[int, list[int]]]:
    """(id, weekdays), in id order, for every history row of the user."""
    with Session(engine) as fresh:
        return [(r.id, r.weekdays) for r in fresh.scalars(
            select(ScheduleHistory).where(ScheduleHistory.user_id == owner).order_by(ScheduleHistory.id))]


def status_of(engine: Engine, pid: int) -> str:
    with Session(engine) as fresh:
        return fresh.get(Programme, pid).status


def test_two_writers_on_one_programme_take_turns_and_ids_follow_commit_order(
    client: TestClient, db: Session, alice: str, gated_app, scoped_engine: Engine
) -> None:
    owner = user_id(db, "alice@example.com")
    pid = programme(client, alice, "A", 0, 3, activate=True)
    gate = Gate(at="commit")  # the schedule save has inserted its history row but not committed
    save_app = gated_app(gate)
    save = archive = None
    try:
        def save_schedule():
            with TestClient(save_app, raise_server_exceptions=False) as c:
                return put_schedule(c, alice, pid, days(0, 5))

        save, saved = in_thread(save_schedule)
        assert gate.reached.wait(TIMEOUT), "the save never reached its commit"

        def archive_programme():
            with TestClient(client.app, raise_server_exceptions=False) as c:
                return call(c, alice, "POST", f"/programmes/{pid}/archive")

        archive, archived = in_thread(archive_programme)
        assert wait_for_lock_wait(scoped_engine, "SELECT %programmes%FOR UPDATE%") == 1, "the archive did not wait"
        assert len(rows(scoped_engine, owner)) == 1, "the waiting archive must not have written anything yet"
    finally:
        gate.release.set()
        for thread in (save, archive):
            if thread is not None:
                thread.join(TIMEOUT)
    assert saved["value"].status_code == 200 and archived["value"].status_code == 200
    assert [weekdays for _, weekdays in rows(scoped_engine, owner)] == [[0, 3], [0, 5], []]  # commit order
    ids = [i for i, _ in rows(scoped_engine, owner)]
    assert ids == sorted(ids) and status_of(scoped_engine, pid) == "archived"


def test_a_second_programme_cannot_be_activated_while_the_first_is_being_archived(
    client: TestClient, db: Session, alice: str, gated_app, scoped_engine: Engine
) -> None:
    owner = user_id(db, "alice@example.com")
    first = programme(client, alice, "A", 0, 3, activate=True)
    second = programme(client, alice, "B", 1, 4)
    gate = Gate(at="commit")  # the archive has written its history row but not committed
    archive_app = gated_app(gate)
    archive = None
    try:
        def archive_first():
            with TestClient(archive_app, raise_server_exceptions=False) as c:
                return call(c, alice, "POST", f"/programmes/{first}/archive")

        archive, archived = in_thread(archive_first)
        assert gate.reached.wait(TIMEOUT), "the archive never reached its commit"
        refused = call(client, alice, "POST", f"/programmes/{second}/activate")  # not waiting: refused outright
        assert (refused.status_code, refused.json()) == (409, ANOTHER_ACTIVE)
        assert status_of(scoped_engine, second) == "draft"
    finally:
        gate.release.set()
        if archive is not None:
            archive.join(TIMEOUT)
    assert archived["value"].status_code == 200
    assert [weekdays for _, weekdays in rows(scoped_engine, owner)] == [[0, 3], []]  # the refused activation wrote nothing
    assert call(client, alice, "POST", f"/programmes/{second}/activate").status_code == 200  # fine once it has committed
    history = rows(scoped_engine, owner)
    assert [weekdays for _, weekdays in history] == [[0, 3], [], [1, 4]]
    assert [i for i, _ in history] == sorted(i for i, _ in history)


def test_two_simultaneous_activations_leave_one_history_row(
    client: TestClient, db: Session, alice: str, gated_app, scoped_engine: Engine
) -> None:
    owner = user_id(db, "alice@example.com")
    one, other = programme(client, alice, "B", 1, 4), programme(client, alice, "C", 2, 5)
    gate = Gate(at="commit")  # the first activation has made B active but not committed
    first_app = gated_app(gate)
    first = second = None
    try:
        def activate_one():
            with TestClient(first_app, raise_server_exceptions=False) as c:
                return call(c, alice, "POST", f"/programmes/{one}/activate")

        first, activated = in_thread(activate_one)
        assert gate.reached.wait(TIMEOUT), "the first activation never reached its commit"

        def activate_other():
            with TestClient(client.app, raise_server_exceptions=False) as c:
                return call(c, alice, "POST", f"/programmes/{other}/activate")

        second, contested = in_thread(activate_other)  # passes the pre-check, then waits on the unique index
        assert wait_for_lock_wait(scoped_engine, "UPDATE %programmes%") == 1, "the second activation did not wait"
        assert rows(scoped_engine, owner) == []  # neither has written history yet
    finally:
        gate.release.set()
        for thread in (first, second):
            if thread is not None:
                thread.join(TIMEOUT)
    assert activated["value"].status_code == 200
    assert (contested["value"].status_code, contested["value"].json()) == (409, ANOTHER_ACTIVE)
    assert [weekdays for _, weekdays in rows(scoped_engine, owner)] == [[1, 4]]  # only the winner's schedule
    assert (status_of(scoped_engine, one), status_of(scoped_engine, other)) == ("active", "draft")
