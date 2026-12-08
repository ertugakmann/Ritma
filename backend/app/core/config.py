import ipaddress
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

# <repo>/.env — shared with docker-compose so the database settings have one source.
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


# scheme://host[:port], lowercase, exactly as a browser sends it in the Origin header:
# no userinfo, path, query, trailing slash, empty port or wildcard.
_ORIGIN_RE = re.compile(r"https?://([a-z0-9-]+(\.[a-z0-9-]+)*|\[[0-9a-f:]+\])(:[0-9]{1,5})?")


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

    # "production" (the default, so a missing variable is the safe case) issues Secure
    # cookies and requires https origins. Set "development" explicitly for http://localhost.
    environment: Literal["development", "production"] = "production"

    # Browser origins allowed to call the API with credentials (CORS) and to send
    # state-changing requests (Origin check). Comma-separated, exact, no wildcard.
    # The default is production; set e.g. http://localhost:3000 for local development.
    frontend_origins: str = "https://ritma.app"

    # Argon2 uses 64 MiB per operation: at most this many run at once, and a caller
    # waits at most the timeout for a slot before getting an error (HTTP 503 later).
    argon2_max_concurrency: int = Field(default=2, ge=1)
    argon2_acquire_timeout_seconds: float = Field(default=5.0, gt=0)

    # Authentication rate limits (in memory, per process). Defaults suit a small MVP.
    rate_limit_login_email_attempts: int = Field(default=5, ge=1)  # per IP + email
    rate_limit_login_ip_attempts: int = Field(default=20, ge=1)  # per IP, any email
    rate_limit_login_window_seconds: float = Field(default=15 * 60, gt=0)
    rate_limit_register_ip_attempts: int = Field(default=5, ge=1)  # per IP
    rate_limit_register_window_seconds: float = Field(default=60 * 60, gt=0)
    rate_limit_max_keys: int = Field(default=10_000, ge=1)  # tracked keys per limit

    # Reverse proxies whose X-Forwarded-For we believe: comma-separated IPs or CIDRs.
    # Empty (default) = trust no header; the TCP peer is the client. Behind a proxy
    # (e.g. Render) leave it empty and every user shares the proxy's address, so set it
    # to the proxy addresses you have verified for your deployment.
    trusted_proxies: str = ""

    @field_validator("trusted_proxies")
    @classmethod
    def _check_trusted_proxies(cls, value: str) -> str:
        for item in filter(None, (part.strip() for part in value.split(","))):
            try:
                network = ipaddress.ip_network(item, strict=False)
            except ValueError:
                raise ValueError(f"TRUSTED_PROXIES entry is not an IP address or CIDR: {item!r}") from None
            if network.prefixlen == 0:
                raise ValueError("TRUSTED_PROXIES must not trust every address (/0)")
        return value

    @property
    def trusted_proxy_networks(self) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
        items = filter(None, (part.strip() for part in self.trusted_proxies.split(",")))
        return [ipaddress.ip_network(item, strict=False) for item in items]

    @field_validator("frontend_origins")
    @classmethod
    def _check_origins(cls, value: str) -> str:
        for origin in value.split(","):
            if not _ORIGIN_RE.fullmatch(origin.strip()):
                raise ValueError(
                    "FRONTEND_ORIGINS must be comma-separated origins like https://ritma.app "
                    "(scheme and host only: no path, no trailing slash, no wildcard)"
                )
        return value

    @model_validator(mode="after")
    def _production_needs_https(self) -> "Settings":
        if self.environment == "production" and any(
            not origin.startswith("https://") for origin in self.allowed_origins
        ):
            raise ValueError(
                "ENVIRONMENT=production requires https FRONTEND_ORIGINS "
                "(set ENVIRONMENT=development for local http development)"
            )
        return self

    @property
    def session_cookie_secure(self) -> bool:
        """Secure is off only when the environment is explicitly development."""
        return self.environment != "development"

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.frontend_origins.split(",")]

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
