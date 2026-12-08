"""HTTP side of rate limiting: dependencies, 429 response, client IP from a real request."""
import ipaddress

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from app.api.rate_limit import ClientIp, RateLimiter, limit_registration
from app.core.rate_limit import AuthRateLimiter, RateLimitExceeded
from app.main import create_app
from tests.test_rate_limit import FakeClock

ORIGIN = {"Origin": "https://ritma.app"}


def build(clock: FakeClock, *, trusted: list[str] | None = None, peer: str = "203.0.113.9", **limits: object):
    app = create_app()
    app.state.rate_limiter = AuthRateLimiter(
        **({"login_email_attempts": 2, "login_ip_attempts": 3, "login_window_seconds": 900,
            "register_ip_attempts": 2, "register_window_seconds": 3600, "max_keys": 100} | limits),
        clock=clock,
    )  # type: ignore[arg-type]
    app.state.trusted_proxies = [ipaddress.ip_network(n) for n in trusted or []]

    @app.post("/_login")
    def login(limiter: RateLimiter, ip: ClientIp, email: str = "a@example.com") -> dict[str, str]:
        limiter.check_login(ip, email)
        return {"ip": ip}

    @app.post("/_register", dependencies=[Depends(limit_registration)])
    def register() -> dict[str, str]:
        return {"ok": "yes"}

    return TestClient(app, client=(peer, 50000))


def post_login(client: TestClient, email: str = "a@example.com", **headers: str):
    return client.post("/_login", params={"email": email}, headers={**ORIGIN, **headers})


def test_exceeding_the_limit_returns_429_with_retry_after() -> None:
    client = build(FakeClock())
    assert [post_login(client).status_code for _ in range(3)] == [200, 200, 429]
    response = post_login(client)
    assert response.status_code == 429
    assert response.headers["retry-after"] == "900"
    assert response.json() == {
        "detail": "Too many requests. Please try again later.", "retry_after_seconds": 900,
    }


def test_retry_after_counts_down_and_the_limit_lifts() -> None:
    clock = FakeClock()
    client = build(clock)
    for _ in range(3):
        post_login(client)
    clock.advance(300)
    assert post_login(client).headers["retry-after"] == "600"
    clock.advance(600)
    assert post_login(client).status_code == 200


def test_429_does_not_reveal_email_ip_or_keys() -> None:
    client = build(FakeClock(), peer="203.0.113.9")
    for _ in range(3):
        post_login(client, email="victim@example.com")
    response = post_login(client, email="victim@example.com")
    assert response.status_code == 429
    text = response.text + str(dict(response.headers))
    for secret in ("victim", "example.com", "203.0.113.9", "203.0.113"):
        assert secret not in text


def test_429_carries_cors_headers_for_the_allowed_origin() -> None:
    client = build(FakeClock())
    for _ in range(3):
        post_login(client)
    response = post_login(client)
    assert response.status_code == 429
    assert response.headers["access-control-allow-origin"] == "https://ritma.app"
    assert response.headers["access-control-allow-credentials"] == "true"


def test_registration_dependency_limits_per_ip_and_is_independent_of_login() -> None:
    client = build(FakeClock())
    for _ in range(3):
        post_login(client)
    assert post_login(client).status_code == 429
    codes = [client.post("/_register", headers=ORIGIN).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert client.post("/_register", headers=ORIGIN).headers["retry-after"] == "3600"


def test_forwarded_header_is_ignored_without_trusted_proxies() -> None:
    client = build(FakeClock())  # rotating X-Forwarded-For must not buy fresh quota
    results = [post_login(client, **{"X-Forwarded-For": f"198.51.100.{i}"}).status_code for i in range(4)]
    assert results == [200, 200, 429, 429]


def test_forwarded_header_is_ignored_from_an_untrusted_peer() -> None:
    client = build(FakeClock(), trusted=["10.0.0.0/8"], peer="203.0.113.9")
    results = [post_login(client, **{"X-Forwarded-For": f"198.51.100.{i}"}).status_code for i in range(4)]
    assert results == [200, 200, 429, 429]


def test_trusted_proxy_separates_clients_by_forwarded_address() -> None:
    client = build(FakeClock(), trusted=["10.0.0.0/8"], peer="10.0.0.1")
    for _ in range(2):
        assert post_login(client, **{"X-Forwarded-For": "198.51.100.7"}).status_code == 200
    # client 198.51.100.7 hit the per-email limit; another client behind the same proxy is fine
    assert post_login(client, **{"X-Forwarded-For": "198.51.100.7"}).status_code == 429
    other = post_login(client, **{"X-Forwarded-For": "198.51.100.8"})
    assert other.status_code == 200 and other.json() == {"ip": "198.51.100.8"}


def test_trusted_proxy_cannot_be_spoofed_by_a_client_prefix() -> None:
    client = build(FakeClock(), trusted=["10.0.0.0/8"], peer="10.0.0.1")
    for _ in range(2):
        post_login(client, **{"X-Forwarded-For": "198.51.100.7"})
    spoofed = post_login(client, **{"X-Forwarded-For": "8.8.8.8, 198.51.100.7"})
    assert spoofed.status_code == 429  # still identified as 198.51.100.7


def test_create_app_builds_a_limiter_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setenv("RATE_LIMIT_LOGIN_EMAIL_ATTEMPTS", "1")
    monkeypatch.setenv("TRUSTED_PROXIES", "10.0.0.0/8")
    get_settings.cache_clear()
    try:
        app = create_app()
        assert app.state.trusted_proxies == [ipaddress.ip_network("10.0.0.0/8")]
        app.state.rate_limiter.check_login("1.1.1.1", "a@example.com")
        with pytest.raises(RateLimitExceeded):
            app.state.rate_limiter.check_login("1.1.1.1", "a@example.com")
    finally:
        get_settings.cache_clear()
