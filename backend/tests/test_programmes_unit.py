"""Programme CRUD endpoints without a database: auth, Origin, validation, ownership filter,
row locking and the delete rule. Real query behaviour is covered by the PostgreSQL tests."""
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.api.deps import get_current_user
from app.db.session import get_db
from app.main import create_app
from app.models import Programme, User

ORIGIN = {"Origin": "https://ritma.app"}
USER = User(id=7, email="person@example.com", password_hash="x", timezone="Europe/London")
CREATED = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)
NOT_FOUND = {"detail": "Programme not found"}


class FakeSession:
    """Records statements. scalar() returns `found`; scalars().all() returns `rows`.
    flush() assigns ids and refresh() fills in the timestamps, as the database would.
    `calls` records the order of flush, refresh and commit."""

    def __init__(self, found: Programme | None = None, rows: list[Programme] | None = None) -> None:
        self.found, self.rows = found, rows or []
        self.statements: list = []
        self.added: list = []
        self.deleted: list = []
        self.calls: list[str] = []
        self.commits = self.rollbacks = 0

    def scalar(self, statement):
        self.statements.append(statement)
        return self.found

    def scalars(self, statement):
        self.statements.append(statement)
        return SimpleNamespace(all=lambda: self.rows)

    def execute(self, statement) -> None:  # the schedule-history upsert
        self.statements.append(statement)

    def add(self, obj) -> None:
        self.added.append(obj)

    def delete(self, obj) -> None:
        self.deleted.append(obj)

    def flush(self) -> None:
        self.calls.append("flush")
        for obj in self.added:
            obj.id = obj.id or 101

    def commit(self) -> None:
        self.calls.append("commit")
        self.commits += 1

    def refresh(self, obj) -> None:
        self.calls.append("refresh")
        obj.created_at = obj.created_at or CREATED
        obj.updated_at = obj.updated_at or CREATED

    def rollback(self) -> None:
        self.rollbacks += 1


def make_client(session: FakeSession | None = None, *, signed_in: bool = True) -> TestClient:
    app = create_app()
    if session is not None:
        app.dependency_overrides[get_db] = lambda: session
    if signed_in:
        app.dependency_overrides[get_current_user] = lambda: USER
    return TestClient(app, raise_server_exceptions=False)


def programme(**overrides) -> Programme:
    fields = {"id": 5, "user_id": USER.id, "name": "PPL", "status": "draft",
              "created_at": CREATED, "updated_at": CREATED}
    return Programme(**{**fields, **overrides})


def sql(statement) -> tuple[str, dict]:
    compiled = statement.compile(dialect=postgresql.dialect())
    return str(compiled), compiled.params


def request(client: TestClient, method: str, path: str, body=None):
    return client.request(method, path, headers=ORIGIN, **({"json": body} if body is not None else {}))


ENDPOINTS = [
    ("GET", "/programmes", None),
    ("GET", "/programmes/5", None),
    ("POST", "/programmes", {"name": "PPL"}),
    ("PATCH", "/programmes/5", {"name": "PPL"}),
    ("DELETE", "/programmes/5", None),
]
ONE = [("GET", None), ("PATCH", {"name": "New"}), ("DELETE", None)]


# --- authentication, Origin and input validation ---------------------------------------------------

@pytest.mark.parametrize(("method", "path", "body"), ENDPOINTS)
def test_every_endpoint_requires_a_session(method: str, path: str, body) -> None:
    response = request(make_client(signed_in=False), method, path, body)
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


def test_authentication_is_checked_before_input_validation() -> None:
    client = make_client(signed_in=False)
    assert request(client, "POST", "/programmes", {"status": "active"}).status_code == 401
    assert request(client, "GET", "/programmes/0").status_code == 401


@pytest.mark.parametrize(("method", "path"), [("POST", "/programmes"), ("PATCH", "/programmes/5"), ("DELETE", "/programmes/5")])
def test_writes_need_an_allowed_origin(method: str, path: str) -> None:
    session = FakeSession(found=programme())
    response = make_client(session).request(method, path, json={"name": "PPL"}, headers={"Origin": "https://evil.example"})
    assert response.status_code == 403
    assert session.statements == [] and session.commits == 0


@pytest.mark.parametrize("programme_id", ["0", "-1", "2147483648", "abc", "1.5"])
@pytest.mark.parametrize(("method", "body"), ONE)
def test_invalid_ids_are_422_without_touching_the_database(programme_id: str, method: str, body) -> None:
    session = FakeSession(found=programme())
    response = request(make_client(session), method, f"/programmes/{programme_id}", body)
    assert response.status_code == 422
    assert session.statements == [] and session.commits == 0


# --- ownership: every lookup is filtered by the session's user ---------------------------------------

@pytest.mark.parametrize(("method", "path", "body"), [e for e in ENDPOINTS if e[0] != "POST"])
def test_every_lookup_is_limited_to_the_current_user(method: str, path: str, body) -> None:
    session = FakeSession(found=programme())
    request(make_client(session), method, path, body)
    assert len(session.statements) == 1
    text, params = sql(session.statements[0])
    assert "programmes.user_id = %(user_id_1)s" in text and params["user_id_1"] == USER.id


@pytest.mark.parametrize(("method", "body"), ONE)
def test_missing_or_foreign_programme_is_the_same_404(method: str, body) -> None:
    session = FakeSession(found=None)  # the owner-filtered query found nothing
    response = request(make_client(session), method, "/programmes/5", body)
    assert response.status_code == 404 and response.json() == NOT_FOUND
    assert session.commits == 0 and session.deleted == []


# --- row locking -------------------------------------------------------------------------------------

@pytest.mark.parametrize(("method", "body", "locked"), [
    ("GET", None, False), ("PATCH", {"name": "New"}, True), ("DELETE", None, True),
])
def test_only_changing_requests_lock_the_row(method: str, body, locked: bool) -> None:
    session = FakeSession(found=programme())
    request(make_client(session), method, "/programmes/5", body)
    assert ("FOR UPDATE" in sql(session.statements[0])[0]) is locked


def test_list_takes_no_lock() -> None:
    session = FakeSession()
    request(make_client(session), "GET", "/programmes")
    assert "FOR UPDATE" not in sql(session.statements[0])[0]


@pytest.mark.parametrize(("method", "body"), [("PATCH", {"name": "New"}), ("DELETE", None)])
def test_programme_deleted_by_a_concurrent_request_is_404(method: str, body) -> None:
    """With the row lock, a concurrent delete that committed first leaves the locked lookup
    empty: the result is the ordinary 404, not an internal error."""
    session = FakeSession(found=None)
    response = request(make_client(session), method, "/programmes/5", body)
    assert response.status_code == 404 and response.json() == NOT_FOUND


@pytest.mark.parametrize(("method", "path", "body", "found"), [
    ("POST", "/programmes", {"name": "PPL"}, None),
    ("PATCH", "/programmes/5", {"name": "New"}, "existing"),
])
def test_database_values_are_read_before_the_commit(method: str, path: str, body: dict, found) -> None:
    """The refresh must run inside the transaction: after the commit a concurrent DELETE
    could remove the row and make the refresh fail with a 500 for a change that committed."""
    session = FakeSession(found=programme() if found else None)
    response = request(make_client(session), method, path, body)
    assert response.status_code in (200, 201)
    assert session.calls == ["flush", "refresh", "commit"]


# --- create ------------------------------------------------------------------------------------------

def test_create_returns_201_with_a_draft_owned_by_the_session_user() -> None:
    session = FakeSession()
    response = request(make_client(session), "POST", "/programmes", {"name": "  Push   Pull Legs "})
    assert response.status_code == 201
    assert response.json() == {"id": 101, "name": "Push Pull Legs", "status": "draft",
                               "created_at": "2026-12-08T09:00:00Z", "updated_at": "2026-12-08T09:00:00Z"}
    [created] = session.added
    assert created.user_id == USER.id and created.status == "draft" and session.commits == 1


@pytest.mark.parametrize("body", [
    {}, {"name": ""}, {"name": "   "}, {"name": "a" * 101}, {"name": None}, {"name": 5},
    {"name": "PPL", "status": "active"}, {"name": "PPL", "user_id": 99}, {"name": "PPL", "id": 1},
])
def test_invalid_create_is_422_and_stores_nothing(body: dict) -> None:
    session = FakeSession()
    response = request(make_client(session), "POST", "/programmes", body)
    assert response.status_code == 422
    assert session.added == [] and session.commits == 0
    assert "99" not in response.text  # 422 bodies never echo the input


# --- list and detail ---------------------------------------------------------------------------------

def test_list_returns_the_rows_newest_first() -> None:
    rows = [programme(id=9, name="Newest"), programme(id=4, name="Older", status="archived")]
    session = FakeSession(rows=rows)
    response = request(make_client(session), "GET", "/programmes")
    assert response.status_code == 200
    assert [(p["id"], p["name"], p["status"]) for p in response.json()] == [(9, "Newest", "draft"), (4, "Older", "archived")]
    text = sql(session.statements[0])[0]
    order = text[text.index("ORDER BY"):]
    assert order.index("programmes.created_at DESC") < order.index("programmes.id DESC")


def test_list_can_be_empty() -> None:
    response = request(make_client(FakeSession()), "GET", "/programmes")
    assert response.status_code == 200 and response.json() == []


def test_detail_returns_exactly_the_public_fields() -> None:
    # Since Phase 4.3 the detail includes the weekly schedule (empty here); see
    # test_programme_detail_unit.py for the full schedule.
    response = request(make_client(FakeSession(found=programme(status="active"))), "GET", "/programmes/5")
    assert response.status_code == 200
    assert response.json() == {"id": 5, "name": "PPL", "status": "active",
                               "created_at": "2026-12-08T09:00:00Z", "updated_at": "2026-12-08T09:00:00Z",
                               "days": []}


# --- update ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("status", ["draft", "active", "archived"])
def test_rename_is_allowed_in_every_status_and_keeps_the_status(status: str) -> None:
    target = programme(status=status)
    session = FakeSession(found=target)
    response = request(make_client(session), "PATCH", "/programmes/5", {"name": "  Upper   Lower "})
    assert response.status_code == 200
    assert response.json()["name"] == "Upper Lower" and response.json()["status"] == status
    assert target.name == "Upper Lower" and target.status == status and session.commits == 1


def test_empty_patch_is_a_no_op() -> None:
    target = programme(name="Keep me")
    session = FakeSession(found=target)
    response = request(make_client(session), "PATCH", "/programmes/5", {})
    assert response.status_code == 200 and response.json()["name"] == "Keep me"
    assert target.name == "Keep me" and target.status == "draft"


@pytest.mark.parametrize("body", [
    {"name": None}, {"name": ""}, {"name": "   "}, {"name": "a" * 101}, {"name": 5},
    {"status": "active"}, {"status": "archived"}, {"name": "X", "status": "active"},
    {"user_id": 99}, {"id": 1}, {"days": []},
])
def test_invalid_patch_is_422_and_changes_nothing(body: dict) -> None:
    target = programme(name="Keep me", status="draft")
    session = FakeSession(found=target)
    response = request(make_client(session), "PATCH", "/programmes/5", body)
    assert response.status_code == 422
    assert (target.name, target.status, target.user_id) == ("Keep me", "draft", USER.id)
    assert session.commits == 0


# --- delete ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("status", ["draft", "archived"])
def test_draft_and_archived_programmes_are_deleted(status: str) -> None:
    target = programme(status=status)
    session = FakeSession(found=target)
    response = request(make_client(session), "DELETE", "/programmes/5")
    assert response.status_code == 204 and response.content == b""
    assert session.deleted == [target] and session.commits == 1


def test_active_programme_cannot_be_deleted() -> None:
    target = programme(status="active")
    session = FakeSession(found=target)
    response = request(make_client(session), "DELETE", "/programmes/5")
    assert response.status_code == 409
    assert response.json() == {"detail": "Archive the programme before deleting it"}
    # Nothing changed: no delete, no commit, the programme untouched.
    assert session.deleted == [] and session.commits == 0 and target.status == "active"
