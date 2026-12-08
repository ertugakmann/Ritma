"""Programme activate/archive endpoints without a database: auth, Origin, ownership, row
locking, the lifecycle rules and the one-active-programme conflict mapping."""
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import IntegrityError

from tests.test_programmes_unit import (
    NOT_FOUND,
    ORIGIN,
    USER,
    FakeSession,
    make_client,
    programme,
    request,
    sql,
)

ANOTHER_ACTIVE = {"detail": "Another programme is already active"}


class LifecycleSession(FakeSession):
    """The first scalar() is the owned-programme lookup (returns `found`); later ones are
    the activation pre-check (returns `other_active`). flush() can fail like PostgreSQL."""

    def __init__(self, found=None, *, other_active: int | None = None, flush_error: Exception | None = None) -> None:
        super().__init__(found=found)
        self.other_active, self.flush_error = other_active, flush_error

    def scalar(self, statement):
        self.statements.append(statement)
        return self.found if len(self.statements) == 1 else self.other_active

    def flush(self) -> None:
        super().flush()
        if self.flush_error:
            raise self.flush_error


def db_error(sqlstate: str, constraint: str | None) -> IntegrityError:
    orig = Exception("SECRET-DB-DETAIL")
    orig.sqlstate = sqlstate
    orig.diag = SimpleNamespace(constraint_name=constraint)
    return IntegrityError("UPDATE programmes ...", {}, orig)


def post(session, path: str):
    return request(make_client(session), "POST", path)


ACTIONS = ["activate", "archive"]


# --- authentication, Origin, ids, ownership ------------------------------------------------------------

@pytest.mark.parametrize("action", ACTIONS)
def test_both_endpoints_require_a_session(action: str) -> None:
    response = request(make_client(signed_in=False), "POST", f"/programmes/5/{action}")
    assert response.status_code == 401 and response.json() == {"detail": "Not authenticated"}


@pytest.mark.parametrize("action", ACTIONS)
def test_both_endpoints_need_an_allowed_origin(action: str) -> None:
    session = LifecycleSession(found=programme(status="draft"))
    response = make_client(session).post(f"/programmes/5/{action}", headers={"Origin": "https://evil.example"})
    assert response.status_code == 403
    assert session.statements == [] and session.commits == 0


@pytest.mark.parametrize("programme_id", ["0", "-1", "2147483648", "abc"])
@pytest.mark.parametrize("action", ACTIONS)
def test_invalid_ids_are_422_without_touching_the_database(action: str, programme_id: str) -> None:
    session = LifecycleSession(found=programme())
    assert post(session, f"/programmes/{programme_id}/{action}").status_code == 422
    assert session.statements == []


@pytest.mark.parametrize("action", ACTIONS)
def test_missing_or_foreign_programme_is_the_same_404(action: str) -> None:
    session = LifecycleSession(found=None)
    response = post(session, f"/programmes/5/{action}")
    assert response.status_code == 404 and response.json() == NOT_FOUND
    assert session.calls == [] and session.commits == 0


@pytest.mark.parametrize("action", ACTIONS)
def test_target_is_loaded_for_this_user_with_a_row_lock(action: str) -> None:
    session = LifecycleSession(found=programme(status="draft" if action == "activate" else "active"))
    post(session, f"/programmes/5/{action}")
    text, params = sql(session.statements[0])
    assert "programmes.user_id = %(user_id_1)s" in text and params["user_id_1"] == USER.id
    assert "FOR UPDATE" in text


# --- activate ----------------------------------------------------------------------------------------

def test_draft_is_activated() -> None:
    target = programme(status="draft")
    session = LifecycleSession(found=target)
    response = post(session, "/programmes/5/activate")
    assert response.status_code == 200 and response.json()["status"] == "active"
    assert target.status == "active"
    assert session.calls == ["flush", "refresh", "commit"]


def test_the_other_active_check_is_limited_to_this_user_and_takes_no_lock() -> None:
    session = LifecycleSession(found=programme(status="draft"))
    post(session, "/programmes/5/activate")
    text, params = sql(session.statements[1])
    assert "programmes.user_id = %(user_id_1)s" in text and params["user_id_1"] == USER.id
    assert params["status_1"] == "active"  # only an active programme blocks activation
    assert params["id_1"] == 5  # the target itself is excluded
    assert "FOR UPDATE" not in text  # only the target row is ever locked


def test_activating_an_active_programme_changes_nothing() -> None:
    target = programme(status="active")
    session = LifecycleSession(found=target)
    response = post(session, "/programmes/5/activate")
    assert response.status_code == 200 and response.json()["status"] == "active"
    assert session.calls == [] and len(session.statements) == 1  # no pre-check, no UPDATE


def test_archived_programme_cannot_be_activated() -> None:
    target = programme(status="archived")
    session = LifecycleSession(found=target)
    response = post(session, "/programmes/5/activate")
    assert response.status_code == 409
    assert response.json() == {"detail": "Archived programmes cannot be activated"}
    assert target.status == "archived" and session.calls == []


def test_activation_is_refused_while_another_programme_is_active() -> None:
    target = programme(status="draft")
    session = LifecycleSession(found=target, other_active=9)
    response = post(session, "/programmes/5/activate")
    assert response.status_code == 409 and response.json() == ANOTHER_ACTIVE
    # No automatic switch: the target stays a draft and nothing was written.
    assert target.status == "draft" and session.calls == [] and session.commits == 0


def test_a_concurrent_activation_caught_by_the_unique_index_is_the_same_409() -> None:
    target = programme(status="draft")
    session = LifecycleSession(found=target, flush_error=db_error("23505", "uq_programmes_one_active_per_user"))
    response = post(session, "/programmes/5/activate")
    assert response.status_code == 409 and response.json() == ANOTHER_ACTIVE
    assert session.rollbacks == 1 and session.commits == 0
    assert "SECRET-DB-DETAIL" not in response.text


@pytest.mark.parametrize(("sqlstate", "constraint"), [
    ("23505", "some_other_unique_index"),  # a different unique index
    ("23514", "uq_programmes_one_active_per_user"),  # right name, wrong kind of error
    ("23514", "ck_programmes_status"),
    ("23505", None),
])
def test_other_integrity_errors_are_not_reported_as_a_lifecycle_conflict(sqlstate: str, constraint) -> None:
    session = LifecycleSession(found=programme(status="draft"), flush_error=db_error(sqlstate, constraint))
    response = post(session, "/programmes/5/activate")
    assert response.status_code == 500 and response.json() == {"detail": "Internal server error"}
    assert session.rollbacks == 1 and session.commits == 0
    assert "SECRET-DB-DETAIL" not in response.text


# --- archive -----------------------------------------------------------------------------------------

def test_active_programme_is_archived() -> None:
    target = programme(status="active")
    session = LifecycleSession(found=target)
    response = post(session, "/programmes/5/archive")
    assert response.status_code == 200 and response.json()["status"] == "archived"
    assert target.status == "archived"
    assert session.calls == ["flush", "refresh", "commit"]


def test_archiving_an_archived_programme_changes_nothing() -> None:
    session = LifecycleSession(found=programme(status="archived"))
    response = post(session, "/programmes/5/archive")
    assert response.status_code == 200 and response.json()["status"] == "archived"
    assert session.calls == []


def test_draft_cannot_be_archived() -> None:
    target = programme(status="draft")
    session = LifecycleSession(found=target)
    response = post(session, "/programmes/5/archive")
    assert response.status_code == 409
    assert response.json() == {"detail": "Only an active programme can be archived"}
    assert target.status == "draft" and session.calls == []


# --- the full lifecycle table --------------------------------------------------------------------------

@pytest.mark.parametrize(("action", "before", "status_code", "after"), [
    ("activate", "draft", 200, "active"),
    ("activate", "active", 200, "active"),
    ("activate", "archived", 409, "archived"),
    ("archive", "active", 200, "archived"),
    ("archive", "archived", 200, "archived"),
    ("archive", "draft", 409, "draft"),
])
def test_lifecycle_is_one_way(action: str, before: str, status_code: int, after: str) -> None:
    target = programme(status=before)
    response = post(LifecycleSession(found=target), f"/programmes/5/{action}")
    assert response.status_code == status_code and target.status == after
