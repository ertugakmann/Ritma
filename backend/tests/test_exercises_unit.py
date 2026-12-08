"""Exercise endpoints without a database: auth, Origin, validation, ownership filters and
error mapping. Real query behaviour is covered by tests/test_exercises_db.py."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.api.deps import get_current_user
from app.db.session import get_db
from app.main import create_app
from app.models import Exercise, User

ORIGIN = {"Origin": "https://ritma.app"}
USER = User(id=7, email="person@example.com", password_hash="x", timezone="Europe/London")
VISIBILITY = "exercises.user_id IS NULL OR exercises.user_id = "


class FakeSession:
    """Records statements. scalar() returns `found`; scalars().all() returns `rows`."""

    def __init__(self, found: Exercise | None = None, rows: list[Exercise] | None = None,
                 flush_error: Exception | None = None) -> None:
        self.found, self.rows, self.flush_error = found, rows or [], flush_error
        self.statements: list = []
        self.added: list = []
        self.deleted: list = []
        self.commits = self.rollbacks = 0

    def scalar(self, statement):
        self.statements.append(statement)
        return self.found

    def scalars(self, statement):
        self.statements.append(statement)
        return SimpleNamespace(all=lambda: self.rows)

    def add(self, obj) -> None:
        self.added.append(obj)

    def delete(self, obj) -> None:
        self.deleted.append(obj)

    def flush(self) -> None:
        if self.flush_error:
            raise self.flush_error
        for obj in self.added:
            obj.id = obj.id or 101

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1


class FakePgError(Exception):
    def __init__(self, sqlstate: str, constraint: str | None) -> None:
        super().__init__("duplicate key value violates unique constraint ... (SECRET-DETAIL)")
        self.sqlstate = sqlstate
        self.diag = SimpleNamespace(constraint_name=constraint)


def integrity_error(sqlstate: str, constraint: str | None) -> IntegrityError:
    return IntegrityError("INSERT ...", {}, FakePgError(sqlstate, constraint))


def make_client(session: FakeSession | None = None, *, signed_in: bool = True) -> TestClient:
    app = create_app()
    if session is not None:
        app.dependency_overrides[get_db] = lambda: session
    if signed_in:
        app.dependency_overrides[get_current_user] = lambda: USER
    return TestClient(app, raise_server_exceptions=False)


def sql(statement) -> tuple[str, dict]:
    compiled = statement.compile(dialect=postgresql.dialect())
    return str(compiled), compiled.params


def personal(**overrides) -> Exercise:
    return Exercise(**{"id": 5, "user_id": USER.id, "name": "Row", "muscle_group": None, "equipment": None, **overrides})


ENDPOINTS = [
    ("get", "/exercises", None),
    ("get", "/exercises/1", None),
    ("post", "/exercises", {"name": "Squat"}),
    ("patch", "/exercises/1", {"name": "Squat"}),
    ("delete", "/exercises/1", None),
]


# --- authentication and Origin ------------------------------------------------------------------

@pytest.mark.parametrize(("method", "path", "body"), ENDPOINTS)
def test_every_endpoint_requires_a_session(method: str, path: str, body) -> None:
    client = make_client(signed_in=False)
    kwargs = {"json": body} if body is not None else {}
    response = client.request(method.upper(), path, headers=ORIGIN, **kwargs)
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


@pytest.mark.parametrize(("method", "path", "body"), [
    ("post", "/exercises", {"user_id": 1}),  # invalid body
    ("get", "/exercises/0", None),  # invalid id
    ("get", "/exercises?q=%00", None),  # invalid search
])
def test_authentication_is_checked_before_input_validation(method: str, path: str, body) -> None:
    kwargs = {"json": body} if body is not None else {}
    response = make_client(signed_in=False).request(method.upper(), path, headers=ORIGIN, **kwargs)
    assert response.status_code == 401


@pytest.mark.parametrize(("method", "path"), [("post", "/exercises"), ("patch", "/exercises/1"), ("delete", "/exercises/1")])
@pytest.mark.parametrize("headers", [{}, {"Origin": "https://evil.example"}])
def test_writes_need_an_allowed_origin(method: str, path: str, headers: dict) -> None:
    session = FakeSession(found=personal())
    response = make_client(session).request(method.upper(), path, headers=headers, json={"name": "Squat"})
    assert response.status_code == 403
    assert response.json() == {"detail": "Origin not allowed"}
    assert session.statements == [] and session.commits == 0


# --- input validation (nothing reaches the database) --------------------------------------------

@pytest.mark.parametrize("exercise_id", ["0", "-1", "2147483648", "99999999999999999999", "abc", "1.5"])
@pytest.mark.parametrize("method", ["get", "patch", "delete"])
def test_invalid_ids_are_422_without_touching_the_database(exercise_id: str, method: str) -> None:
    session = FakeSession()
    response = make_client(session).request(method.upper(), f"/exercises/{exercise_id}", headers=ORIGIN, json={"name": "X"})
    assert response.status_code == 422
    assert session.statements == []


def test_largest_valid_id_reaches_the_query() -> None:
    session = FakeSession()
    assert make_client(session).get("/exercises/2147483647").status_code == 404
    assert len(session.statements) == 1


@pytest.mark.parametrize("query", [
    "q=" + "a" * 501,  # over the raw cap
    "q=" + "a" * 101,  # over the name length
    "q=squat%00",  # NUL
    "q=squat%07",  # other control character
])
def test_invalid_search_is_422_without_touching_the_database(query: str) -> None:
    session = FakeSession()
    response = make_client(session).get(f"/exercises?{query}")
    assert response.status_code == 422
    assert "squat" not in response.text  # the 422 never echoes the input
    assert session.statements == []


def test_create_rejects_client_supplied_ownership_and_does_not_echo_input() -> None:
    session = FakeSession()
    response = make_client(session).post("/exercises", headers=ORIGIN,
                                         json={"name": "Squat", "user_id": 999, "secret": "ECHO-ME"})
    assert response.status_code == 422
    assert {tuple(e["loc"]) for e in response.json()["detail"]} == {("body", "user_id"), ("body", "secret")}
    assert "ECHO-ME" not in response.text and "999" not in response.text
    assert session.added == [] and session.commits == 0


# --- ownership is enforced in the SQL ------------------------------------------------------------

@pytest.mark.parametrize(("method", "path", "body"), [
    ("get", "/exercises", None),
    ("get", "/exercises/5", None),
    ("patch", "/exercises/5", {"name": "New"}),
    ("delete", "/exercises/5", None),
])
def test_every_query_is_limited_to_shared_and_own_exercises(method: str, path: str, body) -> None:
    session = FakeSession()
    kwargs = {"json": body} if body is not None else {}
    make_client(session).request(method.upper(), path, headers=ORIGIN, **kwargs)
    assert len(session.statements) == 1
    text, params = sql(session.statements[0])
    assert VISIBILITY in text
    assert USER.id in params.values()


def test_list_search_is_case_insensitive_and_escapes_wildcards() -> None:
    session = FakeSession()
    make_client(session).get("/exercises", params={"q": "  50%_OFF "})
    text, params = sql(session.statements[0])
    assert VISIBILITY in text and "exercises.name ILIKE" in text and "ESCAPE '/'" in text
    assert "50/%/_OFF" in params.values()
    assert "ORDER BY lower(exercises.name), exercises.id" in text


def test_list_without_search_has_no_name_filter() -> None:
    session = FakeSession(rows=[Exercise(id=1, user_id=None, name="Squat"), personal()])
    response = make_client(session).get("/exercises", params={"q": "   "})
    assert response.status_code == 200
    assert response.json() == [
        {"id": 1, "name": "Squat", "muscle_group": None, "equipment": None, "is_shared": True},
        {"id": 5, "name": "Row", "muscle_group": None, "equipment": None, "is_shared": False},
    ]
    assert "LIKE" not in sql(session.statements[0])[0]


# --- not found, shared, owned -------------------------------------------------------------------

@pytest.mark.parametrize(("method", "body"), [("get", None), ("patch", {"name": "New"}), ("delete", None)])
def test_missing_or_foreign_exercise_is_404(method: str, body) -> None:
    session = FakeSession(found=None)  # the filtered query found nothing
    kwargs = {"json": body} if body is not None else {}
    response = make_client(session).request(method.upper(), "/exercises/5", headers=ORIGIN, **kwargs)
    assert response.status_code == 404
    assert response.json() == {"detail": "Exercise not found"}
    assert session.commits == 0 and session.deleted == []


def test_shared_exercise_can_be_read() -> None:
    session = FakeSession(found=Exercise(id=1, user_id=None, name="Squat"))
    response = make_client(session).get("/exercises/1")
    assert response.status_code == 200 and response.json()["is_shared"] is True


@pytest.mark.parametrize(("method", "body"), [("patch", {"name": "Mine now"}), ("delete", None)])
def test_shared_exercise_cannot_be_changed(method: str, body) -> None:
    shared = Exercise(id=1, user_id=None, name="Squat")
    session = FakeSession(found=shared)
    kwargs = {"json": body} if body is not None else {}
    response = make_client(session).request(method.upper(), "/exercises/1", headers=ORIGIN, **kwargs)
    assert response.status_code == 403
    assert response.json() == {"detail": "Shared exercises cannot be changed"}
    assert shared.name == "Squat" and shared.user_id is None
    assert session.commits == 0 and session.deleted == []


def test_create_takes_the_owner_from_the_session() -> None:
    session = FakeSession()
    response = make_client(session).post("/exercises", headers=ORIGIN,
                                         json={"name": " Goblet  squat ", "equipment": "Kettlebell"})
    assert response.status_code == 201
    assert response.json() == {"id": 101, "name": "Goblet squat", "muscle_group": None,
                               "equipment": "Kettlebell", "is_shared": False}
    assert session.added[0].user_id == USER.id and session.commits == 1


def test_update_changes_only_the_fields_sent() -> None:
    exercise = personal(muscle_group="Back", equipment="Cable")
    session = FakeSession(found=exercise)
    response = make_client(session).patch("/exercises/5", headers=ORIGIN, json={"equipment": None})
    assert response.status_code == 200
    assert (exercise.name, exercise.muscle_group, exercise.equipment) == ("Row", "Back", None)
    assert exercise.user_id == USER.id and session.commits == 1


def test_owned_exercise_is_deleted_with_an_empty_204() -> None:
    exercise = personal()
    session = FakeSession(found=exercise)
    response = make_client(session).delete("/exercises/5", headers=ORIGIN)
    assert response.status_code == 204 and response.content == b""
    assert session.deleted == [exercise] and session.commits == 1


def test_patch_of_an_exercise_deleted_meanwhile_is_404() -> None:
    """A concurrent DELETE between loading and flushing: the UPDATE matches no row."""
    session = FakeSession(found=personal(), flush_error=StaleDataError("UPDATE ... 0 were matched"))
    response = make_client(session).patch("/exercises/5", headers=ORIGIN, json={"name": "New"})
    assert response.status_code == 404
    assert response.json() == {"detail": "Exercise not found"}  # same as a missing one
    assert session.rollbacks == 1 and session.commits == 0


# --- database errors -------------------------------------------------------------------------------

@pytest.mark.parametrize(("method", "path"), [("post", "/exercises"), ("patch", "/exercises/5")])
def test_duplicate_name_is_409(method: str, path: str) -> None:
    session = FakeSession(found=personal(), flush_error=integrity_error("23505", "uq_exercises_user_name"))
    response = make_client(session).request(method.upper(), path, headers=ORIGIN, json={"name": "Squat"})
    assert response.status_code == 409
    assert response.json() == {"detail": "An exercise with this name already exists"}
    assert session.rollbacks == 1 and session.commits == 0


def test_delete_of_an_exercise_used_in_a_programme_is_409() -> None:
    session = FakeSession(found=personal(), flush_error=integrity_error("23503", "programme_exercises_exercise_id_fkey"))
    response = make_client(session).delete("/exercises/5", headers=ORIGIN)
    assert response.status_code == 409
    assert response.json() == {"detail": "This exercise is used in a programme"}
    assert session.rollbacks == 1 and session.commits == 0


@pytest.mark.parametrize(("method", "path", "error"), [
    ("post", "/exercises", integrity_error("23514", "some_check")),
    ("post", "/exercises", integrity_error("23505", "uq_exercises_shared_name")),
    ("delete", "/exercises/5", integrity_error("23505", "something_else")),
])
def test_other_integrity_errors_are_a_generic_500(method: str, path: str, error: IntegrityError) -> None:
    session = FakeSession(found=personal(), flush_error=error)
    response = make_client(session).request(method.upper(), path, headers=ORIGIN, json={"name": "Squat"})
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "SECRET-DETAIL" not in response.text and session.commits == 0
