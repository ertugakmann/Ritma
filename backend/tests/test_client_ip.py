"""Client IP resolution: forwarded headers are only believed from trusted proxies."""
import ipaddress

import pytest
from pydantic import ValidationError

from app.core.client_ip import UNKNOWN_CLIENT, resolve_client_ip
from app.core.config import Settings

PROXY_NET = [ipaddress.ip_network("10.0.0.0/8")]
PROXY = "10.0.0.1"


def test_without_trusted_proxies_the_header_is_ignored() -> None:
    assert resolve_client_ip("203.0.113.9", "1.2.3.4", []) == "203.0.113.9"
    assert resolve_client_ip("10.0.0.1", "1.2.3.4", []) == "10.0.0.1"


def test_header_from_an_untrusted_peer_is_ignored() -> None:
    assert resolve_client_ip("203.0.113.9", "1.2.3.4", PROXY_NET) == "203.0.113.9"


def test_trusted_proxy_header_gives_the_client() -> None:
    assert resolve_client_ip(PROXY, "198.51.100.7", PROXY_NET) == "198.51.100.7"


def test_client_supplied_prefix_cannot_spoof_the_address() -> None:
    # The client sent "9.9.9.9"; our proxy appended the real peer it saw.
    assert resolve_client_ip(PROXY, "9.9.9.9, 198.51.100.7", PROXY_NET) == "198.51.100.7"
    assert resolve_client_ip(PROXY, "1.1.1.1, 9.9.9.9, 198.51.100.7", PROXY_NET) == "198.51.100.7"


def test_chain_of_trusted_proxies_is_skipped_from_the_right() -> None:
    assert resolve_client_ip(PROXY, "198.51.100.7, 10.0.0.5, 10.0.0.2", PROXY_NET) == "198.51.100.7"


def test_multiple_header_lines_joined_as_one_chain() -> None:
    assert resolve_client_ip(PROXY, "9.9.9.9, 198.51.100.7", PROXY_NET) == "198.51.100.7"


@pytest.mark.parametrize("header", [None, "", "   "])
def test_missing_header_falls_back_to_the_peer(header: str | None) -> None:
    assert resolve_client_ip(PROXY, header, PROXY_NET) == PROXY


@pytest.mark.parametrize("header", ["garbage", "1.2.3.4, not-an-ip", "198.51.100.7, ", "1.2.3.4:8080", "unknown"])
def test_malformed_header_falls_back_to_the_peer_not_a_guess(header: str) -> None:
    assert resolve_client_ip(PROXY, header, PROXY_NET) == PROXY


def test_all_hops_trusted_falls_back_to_the_peer() -> None:
    assert resolve_client_ip(PROXY, "10.0.0.7, 10.0.0.8", PROXY_NET) == PROXY


@pytest.mark.parametrize("peer", [None, "", "testclient", "not-an-ip"])
def test_unusable_peer_is_unknown(peer: str | None) -> None:
    assert resolve_client_ip(peer, "1.2.3.4", PROXY_NET) == UNKNOWN_CLIENT


def test_ipv4_mapped_ipv6_is_the_same_client() -> None:
    assert resolve_client_ip("::ffff:203.0.113.9", None, []) == "203.0.113.9"
    assert resolve_client_ip("::ffff:10.0.0.1", "198.51.100.7", PROXY_NET) == "198.51.100.7"


def test_ipv6_clients_are_grouped_by_their_64_bit_prefix() -> None:
    a = resolve_client_ip("2001:db8:1:2:aaaa::1", None, [])
    b = resolve_client_ip("2001:db8:1:2:bbbb::2", None, [])
    c = resolve_client_ip("2001:db8:1:3::1", None, [])
    assert a == b == "2001:db8:1:2::/64"
    assert c != a


def test_ipv6_proxy_and_forwarded_client() -> None:
    nets = [ipaddress.ip_network("fd00::/8")]
    assert resolve_client_ip("fd00::1", "2001:db8:1:2::9", nets) == "2001:db8:1:2::/64"
    assert resolve_client_ip("fd00::1", "203.0.113.4", nets) == "203.0.113.4"  # mixed families


# --- settings ----------------------------------------------------------------------------

def make_settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, postgres_user="u", postgres_password="p", postgres_db="d", **overrides)  # type: ignore[call-arg]


def test_defaults_trust_no_proxy_and_use_conservative_limits() -> None:
    settings = make_settings()
    assert settings.trusted_proxy_networks == []
    assert (settings.rate_limit_login_email_attempts, settings.rate_limit_login_ip_attempts) == (5, 20)
    assert settings.rate_limit_login_window_seconds == 900
    assert (settings.rate_limit_register_ip_attempts, settings.rate_limit_register_window_seconds) == (5, 3600)
    assert settings.rate_limit_max_keys == 10_000


def test_trusted_proxies_parse_ips_and_cidrs() -> None:
    settings = make_settings(trusted_proxies="10.0.0.1, 192.168.0.0/16 ,fd00::/8")
    assert [str(n) for n in settings.trusted_proxy_networks] == ["10.0.0.1/32", "192.168.0.0/16", "fd00::/8"]


@pytest.mark.parametrize("value", ["*", "0.0.0.0/0", "::/0", "not-an-ip", "10.0.0.1, bogus", "10.0.0.0/33"])
def test_invalid_or_trust_everything_proxy_settings_are_rejected(value: str) -> None:
    with pytest.raises(ValidationError):
        make_settings(trusted_proxies=value)


@pytest.mark.parametrize("name", [
    "rate_limit_login_email_attempts", "rate_limit_login_ip_attempts",
    "rate_limit_register_ip_attempts", "rate_limit_max_keys",
])
def test_rate_limit_counts_must_be_positive(name: str) -> None:
    with pytest.raises(ValidationError):
        make_settings(**{name: 0})


@pytest.mark.parametrize("name", ["rate_limit_login_window_seconds", "rate_limit_register_window_seconds"])
def test_rate_limit_windows_must_be_positive(name: str) -> None:
    with pytest.raises(ValidationError):
        make_settings(**{name: 0})
