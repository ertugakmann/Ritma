import os

import pytest


def pytest_configure(config: pytest.Config) -> None:
    """Make unit tests independent of a developer's .env.

    Fake, non-secret values let Settings load. Integration tests (-m integration)
    are the exception: they must use the real settings from .env.
    """
    if "integration" in (config.getoption("markexpr") or "").replace("not integration", ""):
        return
    os.environ["POSTGRES_USER"] = "test_user"
    os.environ["POSTGRES_PASSWORD"] = "test-password-not-real"
    os.environ["POSTGRES_DB"] = "test_db"
