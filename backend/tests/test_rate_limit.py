"""Rate limiter core: deterministic, driven by a fake clock (no sleeps)."""
import threading
import time

import pytest

from app.core.rate_limit import AuthRateLimiter, RateLimitExceeded, _Limit


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def yield_between_check_and_record(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pause after each limit check so other threads run before the attempt is recorded.

    With the lock held that is harmless (same exact result whatever the scheduling).
    Without it every thread would pass the check first and the limit would be exceeded.
    """
    original = _Limit.retry_after

    def retry_after_then_yield(self: _Limit, key: str, now: float) -> float:
        result = original(self, key, now)
        time.sleep(0.001)
        return result

    monkeypatch.setattr(_Limit, "retry_after", retry_after_then_yield)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


def make_limiter(clock: FakeClock, **overrides: object) -> AuthRateLimiter:
    values = dict(
        login_email_attempts=5, login_ip_attempts=20, login_window_seconds=900,
        register_ip_attempts=5, register_window_seconds=3600, max_keys=1000,
    ) | overrides
    return AuthRateLimiter(**values, clock=clock)  # type: ignore[arg-type]


def allowed(call, *args) -> bool:
    try:
        call(*args)
    except RateLimitExceeded:
        return False
    return True


def retry_after(call, *args) -> int:
    with pytest.raises(RateLimitExceeded) as exc:
        call(*args)
    return exc.value.retry_after


# --- login: per IP + email ------------------------------------------------------------

def test_login_allows_five_attempts_then_rejects_the_sixth(clock: FakeClock) -> None:
    limiter = make_limiter(clock)
    assert [allowed(limiter.check_login, "1.1.1.1", "a@example.com") for _ in range(6)] == [True] * 5 + [False]


def test_login_email_limit_is_per_ip_and_per_email(clock: FakeClock) -> None:
    limiter = make_limiter(clock)
    for _ in range(5):
        limiter.check_login("1.1.1.1", "a@example.com")
    assert allowed(limiter.check_login, "1.1.1.1", "b@example.com")  # other email, same IP
    assert allowed(limiter.check_login, "2.2.2.2", "a@example.com")  # same email, other IP
    assert not allowed(limiter.check_login, "1.1.1.1", "a@example.com")


@pytest.mark.parametrize("variant", ["A@Example.com", "  a@example.com  ", "A@EXAMPLE.COM\t"])
def test_email_casing_and_whitespace_resolve_to_the_same_key(clock: FakeClock, variant: str) -> None:
    limiter = make_limiter(clock)
    for _ in range(5):
        limiter.check_login("1.1.1.1", "a@example.com")
    assert not allowed(limiter.check_login, "1.1.1.1", variant)


def test_raw_email_is_not_kept_in_memory(clock: FakeClock) -> None:
    limiter = make_limiter(clock)
    limiter.check_login("1.1.1.1", "secret.person@example.com")
    keys = list(limiter._login_ip_email.entries) + list(limiter._login_ip.entries)
    assert not any("secret.person" in key or "example.com" in key for key in keys)
    assert all(len(key) == 64 for key in limiter._login_ip_email.entries)


# --- login: per IP --------------------------------------------------------------------

def test_login_ip_limit_applies_across_different_emails(clock: FakeClock) -> None:
    limiter = make_limiter(clock, login_ip_attempts=7)
    assert all(allowed(limiter.check_login, "1.1.1.1", f"user{i}@example.com") for i in range(7))
    assert not allowed(limiter.check_login, "1.1.1.1", "fresh@example.com")
    assert allowed(limiter.check_login, "2.2.2.2", "fresh@example.com")  # other IP unaffected


def test_rejection_by_one_limit_records_nothing_in_the_other(clock: FakeClock) -> None:
    limiter = make_limiter(clock, login_ip_attempts=2)
    limiter.check_login("1.1.1.1", "a@example.com")
    limiter.check_login("1.1.1.1", "b@example.com")
    assert not allowed(limiter.check_login, "1.1.1.1", "c@example.com")  # IP limit
    assert len(limiter._login_ip_email.entries) == 2  # c@ was not recorded


def test_rejected_attempts_do_not_extend_the_lockout(clock: FakeClock) -> None:
    limiter = make_limiter(clock)
    for _ in range(5):  # all at t=1000: the lockout ends at t=1900
        limiter.check_login("1.1.1.1", "a@example.com")
    for _ in range(100):  # hammering while locked out, t=1005 ... 1500
        clock.advance(5)
        assert not allowed(limiter.check_login, "1.1.1.1", "a@example.com")
    clock.now = 1900
    assert allowed(limiter.check_login, "1.1.1.1", "a@example.com")


# --- registration ----------------------------------------------------------------------

def test_registration_per_ip_limit(clock: FakeClock) -> None:
    limiter = make_limiter(clock)
    assert [allowed(limiter.check_register, "1.1.1.1") for _ in range(6)] == [True] * 5 + [False]
    assert allowed(limiter.check_register, "2.2.2.2")


def test_login_and_registration_counters_are_independent(clock: FakeClock) -> None:
    limiter = make_limiter(clock, login_ip_attempts=5)
    for _ in range(5):
        limiter.check_login("1.1.1.1", "a@example.com")
    assert not allowed(limiter.check_login, "1.1.1.1", "a@example.com")
    assert allowed(limiter.check_register, "1.1.1.1")  # login exhaustion doesn't block it
    for _ in range(4):
        limiter.check_register("1.1.1.1")
    assert not allowed(limiter.check_register, "1.1.1.1")
    assert not allowed(limiter.check_login, "1.1.1.1", "a@example.com")
    assert allowed(limiter.check_login, "9.9.9.9", "x@example.com")


# --- Retry-After and window expiry ------------------------------------------------------

def test_retry_after_is_time_until_the_oldest_attempt_leaves_the_window(clock: FakeClock) -> None:
    limiter = make_limiter(clock)
    for _ in range(5):
        limiter.check_login("1.1.1.1", "a@example.com")  # all at t=1000
        clock.advance(10)
    # now = 1050; oldest attempt at 1000 expires at 1900
    assert retry_after(limiter.check_login, "1.1.1.1", "a@example.com") == 850
    clock.advance(0.4)
    assert retry_after(limiter.check_login, "1.1.1.1", "a@example.com") == 850  # 849.6 rounds up


def test_retry_after_is_at_least_one_second(clock: FakeClock) -> None:
    limiter = make_limiter(clock)
    for _ in range(5):
        limiter.check_login("1.1.1.1", "a@example.com")
    clock.advance(899.99)
    assert retry_after(limiter.check_login, "1.1.1.1", "a@example.com") == 1


def test_window_slides_instead_of_resetting(clock: FakeClock) -> None:
    limiter = make_limiter(clock)
    for _ in range(5):  # t = 1000, 1100, 1200, 1300, 1400
        limiter.check_login("1.1.1.1", "a@example.com")
        clock.advance(100)
    clock.now = 1000 + 900  # first attempt just expired
    assert allowed(limiter.check_login, "1.1.1.1", "a@example.com")
    assert not allowed(limiter.check_login, "1.1.1.1", "a@example.com")  # 1100 still inside
    clock.now = 1100 + 900
    assert allowed(limiter.check_login, "1.1.1.1", "a@example.com")


def test_attempts_just_inside_the_window_still_count(clock: FakeClock) -> None:
    limiter = make_limiter(clock)
    for _ in range(5):
        limiter.check_login("1.1.1.1", "a@example.com")
    clock.advance(899.9)
    assert not allowed(limiter.check_login, "1.1.1.1", "a@example.com")
    clock.advance(0.1)
    assert allowed(limiter.check_login, "1.1.1.1", "a@example.com")


# --- cleanup and memory bounds ------------------------------------------------------------

def test_expired_keys_are_cleaned_up(clock: FakeClock) -> None:
    limiter = make_limiter(clock)
    for i in range(50):
        limiter.check_login(f"10.0.0.{i}", f"u{i}@example.com")
    assert len(limiter._login_ip.entries) == 50
    clock.advance(900)
    limiter.check_login("9.9.9.9", "new@example.com")
    assert list(limiter._login_ip.entries) == ["9.9.9.9"]
    assert len(limiter._login_ip_email.entries) == 1


def test_timestamps_per_key_never_exceed_the_limit(clock: FakeClock) -> None:
    limiter = make_limiter(clock)
    for _ in range(500):
        allowed(limiter.check_login, "1.1.1.1", "a@example.com")
        clock.advance(0.1)
    assert all(len(ts) <= 5 for ts in limiter._login_ip_email.entries.values())
    assert all(len(ts) <= 20 for ts in limiter._login_ip.entries.values())


def test_capacity_rejects_new_keys_and_never_exceeds_max_keys(clock: FakeClock) -> None:
    limiter = make_limiter(clock, max_keys=3)
    for ip in ("1.1.1.1", "2.2.2.2", "3.3.3.3"):
        limiter.check_register(ip)
        clock.advance(1)
    # Full of live keys: a new key is rejected (fail closed), not silently allowed.
    assert not allowed(limiter.check_register, "4.4.4.4")
    # Known keys keep working while they are under their own limit.
    assert allowed(limiter.check_register, "1.1.1.1")
    for i in range(1000):  # flood of unique keys
        assert not allowed(limiter.check_register, f"20.0.{i // 250}.{i % 250}")
    assert len(limiter._register_ip.entries) == 3


def test_capacity_retry_after_is_when_the_oldest_key_expires(clock: FakeClock) -> None:
    limiter = make_limiter(clock, max_keys=3, register_window_seconds=3600)
    for ip in ("1.1.1.1", "2.2.2.2", "3.3.3.3"):  # t = 1000, 1001, 1002
        limiter.check_register(ip)
        clock.advance(1)
    clock.now = 1010
    assert retry_after(limiter.check_register, "4.4.4.4") == 3590  # oldest key: 1000 + 3600 - 1010
    clock.now = 1000 + 3600  # oldest key expires exactly now
    assert allowed(limiter.check_register, "4.4.4.4")
    assert len(limiter._register_ip.entries) == 3  # one expired, one added


def test_refreshing_a_key_moves_it_behind_older_keys(clock: FakeClock) -> None:
    limiter = make_limiter(clock, max_keys=2, register_window_seconds=100)
    limiter.check_register("A")  # t=1000
    clock.advance(1)
    limiter.check_register("B")  # t=1001
    clock.advance(1)
    limiter.check_register("A")  # t=1002: A is now the newest key
    clock.now = 1101  # B (1001) has expired, A (newest 1002) has not
    assert allowed(limiter.check_register, "C")
    assert set(limiter._register_ip.entries) == {"A", "C"}


def test_capacity_in_one_limit_rejects_the_whole_login_attempt(clock: FakeClock) -> None:
    limiter = make_limiter(clock, max_keys=2)
    limiter.check_login("1.1.1.1", "a@example.com")
    limiter.check_login("2.2.2.2", "b@example.com")
    assert not allowed(limiter.check_login, "3.3.3.3", "c@example.com")
    assert len(limiter._login_ip_email.entries) == 2 and len(limiter._login_ip.entries) == 2


def test_one_ip_cannot_fill_the_email_table(clock: FakeClock) -> None:
    limiter = make_limiter(clock, login_ip_attempts=20, max_keys=1000)
    for i in range(500):
        allowed(limiter.check_login, "1.1.1.1", f"user{i}@example.com")
    assert len(limiter._login_ip_email.entries) == 20  # stopped by the per-IP limit


# --- errors and concurrency --------------------------------------------------------------

def test_exception_message_leaks_nothing(clock: FakeClock) -> None:
    limiter = make_limiter(clock)
    for _ in range(5):
        limiter.check_login("203.0.113.5", "victim@example.com")
    with pytest.raises(RateLimitExceeded) as exc:
        limiter.check_login("203.0.113.5", "victim@example.com")
    assert "203.0.113.5" not in str(exc.value) and "victim" not in str(exc.value)
    assert isinstance(exc.value.retry_after, int) and exc.value.retry_after >= 1


def test_concurrent_attempts_on_one_key_allow_exactly_the_limit(
    clock: FakeClock, yield_between_check_and_record: None
) -> None:
    limiter = make_limiter(clock)
    threads_count = 60
    start = threading.Barrier(threads_count)
    results: list[bool] = []

    def attempt() -> None:
        start.wait(timeout=5)
        results.append(allowed(limiter.check_login, "1.1.1.1", "a@example.com"))

    threads = [threading.Thread(target=attempt) for _ in range(threads_count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert len(results) == threads_count
    assert results.count(True) == 5


def test_concurrent_unique_keys_respect_capacity(
    clock: FakeClock, yield_between_check_and_record: None
) -> None:
    limiter = make_limiter(clock, max_keys=50)
    threads_count = 8
    start = threading.Barrier(threads_count)
    accepted: list[int] = []

    def flood(worker: int) -> None:
        start.wait(timeout=5)
        count = 0
        for i in range(20):
            count += allowed(limiter.check_register, f"{worker}.{i}")
        accepted.append(count)

    threads = [threading.Thread(target=flood, args=(w,)) for w in range(threads_count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert sum(accepted) == 50
    assert len(limiter._register_ip.entries) == 50
