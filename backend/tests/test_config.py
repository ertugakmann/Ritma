from pydantic import ValidationError
import pytest

from app.core.config import Settings


def make_settings(**overrides: object) -> Settings:
    values = {
        "postgres_user": "u",
        "postgres_password": "p@ss/word:1",
        "postgres_db": "d",
        **overrides,
    }
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


def test_database_url_escapes_special_characters() -> None:
    url = make_settings(postgres_host="localhost", postgres_port=5433).database_url
    assert url.drivername == "postgresql+psycopg"
    assert (url.host, url.port, url.database) == ("localhost", 5433, "d")
    assert url.password == "p@ss/word:1"


def test_secrets_are_hidden_in_repr_and_str_url() -> None:
    settings = make_settings()
    assert "p@ss/word:1" not in repr(settings)
    assert "p@ss/word:1" not in str(settings.database_url)


def test_required_database_settings_are_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB"):
        monkeypatch.delenv(name)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]
