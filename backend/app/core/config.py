from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

# <repo>/.env — shared with docker-compose so the database settings have one source.
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    """Application settings, read from environment variables (and the root .env)."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    # Host machine running FastAPI -> "localhost" + the port Docker publishes.
    # A future backend container -> host "postgres" (the Compose service) + 5432.
    postgres_host: str = "localhost"
    postgres_port: int = 5433
    postgres_user: str
    postgres_password: SecretStr
    postgres_db: str

    @property
    def database_url(self) -> URL:
        """SQLAlchemy URL. Keep it as a URL object: str() hides the password."""
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # required fields come from the environment
