"""Unit tests for app.core.security (no database)."""
import logging
import re

import pytest
from argon2 import PasswordHasher, Type
from argon2.exceptions import VerificationError

from app.core import security
from app.core.security import (
    hash_password, hash_token, new_token, normalize_password,
    password_needs_rehash, verify_dummy_password, verify_password,
)

PASSWORD = "correct horse battery staple"
WARNING_LOGGER = "app.core.security"


def test_hash_and_verify() -> None:
    hashed = hash_password(PASSWORD)
    assert verify_password(PASSWORD, hashed)
    assert PASSWORD not in hashed


def test_wrong_password_is_false() -> None:
    assert not verify_password("wrong password!!", hash_password(PASSWORD))


def test_same_password_gets_different_hashes() -> None:
    assert hash_password(PASSWORD) != hash_password(PASSWORD)


def test_hash_uses_argon2id_with_rfc9106_low_memory_parameters() -> None:
    assert hash_password(PASSWORD).startswith("$argon2id$v=19$m=65536,t=3,p=4$")


def test_nfkc_normalization_is_consistent() -> None:
    composed, decomposed = "café au lait 123", "café au lait 123"
    assert composed != decomposed
    assert verify_password(decomposed, hash_password(composed))
    # Compatibility forms too: full-width digits normalise to ASCII digits.
    assert verify_password("pass１２３ word long", hash_password("pass123 word long"))


def test_normalize_password_is_nfkc_idempotent_and_does_not_truncate() -> None:
    assert normalize_password("cafe\u0301") == "caf\u00e9"
    assert normalize_password("\uff11\uff12") == "12"
    assert normalize_password("\ufb01") == "fi"  # may change length: validate length after this
    once = normalize_password("e\u0301\ufb01 \uff21")
    assert normalize_password(once) == once
    assert normalize_password("a" * 500) == "a" * 500
    assert normalize_password("") == ""


def test_hash_and_verify_use_the_public_normalization() -> None:
    raw = "e\u0301\uff11 long enough"
    hashed = hash_password(raw)
    assert verify_password(normalize_password(raw), hashed)
    assert verify_password(raw, hash_password(normalize_password(raw)))


def test_long_password_is_not_truncated() -> None:
    long_password = "a" * 128
    hashed = hash_password(long_password)
    assert verify_password(long_password, hashed)
    assert not verify_password("a" * 127, hashed)


@pytest.mark.parametrize("bad_hash", ["", "not-a-hash", "$argon2id$garbage", "$2b$12$abcdefghijklmnopqrstuv", "x" * 500])
def test_malformed_stored_hash_is_false_not_an_error(bad_hash: str) -> None:
    assert verify_password(PASSWORD, bad_hash) is False
    assert password_needs_rehash(bad_hash) is False


def test_non_ascii_stored_hash_is_false_not_an_error() -> None:
    assert verify_password(PASSWORD, "\u00e9") is False


def test_lone_surrogate_password_does_not_verify() -> None:
    assert verify_password("bad\ud800password", hash_password(PASSWORD)) is False


def test_hashing_a_lone_surrogate_password_raises() -> None:
    # Documented behaviour: it can't be encoded; request validation rejects these first.
    with pytest.raises(UnicodeEncodeError):
        hash_password("bad\ud800password")


def test_none_password_is_a_programming_error_not_false() -> None:
    with pytest.raises(TypeError):
        verify_password(None, hash_password(PASSWORD))  # type: ignore[arg-type]


def test_mismatch_returns_false_without_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    hashed = hash_password(PASSWORD)
    with caplog.at_level(logging.DEBUG, logger=WARNING_LOGGER):
        assert verify_password("wrong password!!", hashed) is False
    assert caplog.records == []


def test_corrupt_but_prefix_valid_hash_is_false_and_warns(caplog: pytest.LogCaptureFixture) -> None:
    corrupt = "$argon2id$v=19$m=65536,t=3,p=4$AAAAAAAAAA$AAAAAAAAAA"  # salt too short
    with pytest.raises(VerificationError):  # confirms this really takes the non-mismatch path
        security._hasher.verify(corrupt, PASSWORD)
    with caplog.at_level(logging.WARNING, logger=WARNING_LOGGER):
        assert verify_password(PASSWORD, corrupt) is False
    assert [r.levelno for r in caplog.records] == [logging.WARNING]
    assert "VerificationError" in caplog.text
    assert corrupt not in caplog.text and PASSWORD not in caplog.text


def test_non_mismatch_verification_error_warns_with_type_name_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    secret_hash = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdHNhbHRzYWx0$c2VjcmV0aGFzaA"

    class FailingHasher:
        def verify(self, password_hash: str, password: str) -> bool:
            raise VerificationError(f"Memory allocation error {password} {password_hash}")

    monkeypatch.setattr(security, "_hasher", FailingHasher())
    with caplog.at_level(logging.WARNING, logger=WARNING_LOGGER):
        assert verify_password(PASSWORD, secret_hash) is False
    assert len(caplog.records) == 1
    assert caplog.records[0].getMessage() == "Password verification failed unexpectedly (VerificationError)"
    assert caplog.records[0].exc_info is None  # no traceback carrying the message
    assert PASSWORD not in caplog.text and secret_hash not in caplog.text
    assert "Memory allocation" not in caplog.text


def test_rehash_detection() -> None:
    assert not password_needs_rehash(hash_password(PASSWORD))
    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1, type=Type.ID).hash(PASSWORD)
    assert verify_password(PASSWORD, weak)  # old hashes still verify...
    assert password_needs_rehash(weak)  # ...and are flagged for upgrade


def test_old_parameters_still_verify_and_need_rehash() -> None:
    old = PasswordHasher(time_cost=2, memory_cost=32 * 1024, parallelism=2, type=Type.ID).hash(PASSWORD)
    assert verify_password(PASSWORD, old) is True
    assert password_needs_rehash(old) is True


def test_argon2i_hash_still_verifies_and_needs_rehash() -> None:
    argon2i = PasswordHasher(type=Type.I).hash(PASSWORD)
    assert argon2i.startswith("$argon2i$")
    assert verify_password(PASSWORD, argon2i) is True
    assert password_needs_rehash(argon2i) is True


def test_token_is_long_unique_and_urlsafe() -> None:
    tokens = {new_token() for _ in range(100)}
    assert len(tokens) == 100
    for token in tokens:
        assert len(token) == 43  # 32 random bytes, base64url without padding
        assert re.fullmatch(r"[A-Za-z0-9_-]+", token)


def test_hash_token_is_stable_sha256_hex_and_not_the_token() -> None:
    token = new_token()
    digest = hash_token(token)
    assert digest == hash_token(token)
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert digest != token
    assert hash_token(new_token()) != digest
    # Known SHA-256 vector, so the algorithm can't silently change.
    assert hash_token("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_hash_token_fits_auth_session_column() -> None:
    from app.models import AuthSession

    assert AuthSession.__table__.c.token_hash.type.length >= len(hash_token(new_token()))


def test_dummy_hash_is_lazy_cached_and_uses_real_parameters() -> None:
    security._dummy_password_hash.cache_clear()
    first = security._dummy_password_hash()
    assert security._dummy_password_hash() is first  # built once, reused
    assert first.startswith("$argon2id$v=19$m=65536,t=3,p=4$")
    assert not password_needs_rehash(first)


def test_dummy_verification_passes_the_cached_dummy_hash_to_the_verifier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class RecordingHasher:
        def __init__(self) -> None:
            self.hashed: list[str] = []
            self.verified: list[tuple[str, str]] = []

        def hash(self, password: str) -> str:
            self.hashed.append(password)
            return "stub-dummy-hash"

        def verify(self, password_hash: str, password: str) -> bool:
            self.verified.append((password_hash, password))
            return False

    stub = RecordingHasher()
    security._dummy_password_hash.cache_clear()
    monkeypatch.setattr(security, "_hasher", stub)
    try:
        assert verify_dummy_password("attacker-guess") is None
        assert verify_dummy_password("attacker-guess-2") is None
    finally:
        security._dummy_password_hash.cache_clear()  # don't leave the stub hash cached

    assert len(stub.hashed) == 1  # generated once...
    assert [h for h, _ in stub.verified] == ["stub-dummy-hash"] * 2  # ...and used every time
    assert [p for _, p in stub.verified] == ["attacker-guess", "attacker-guess-2"]


def test_nothing_sensitive_is_logged_or_printed(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    token = new_token()
    with caplog.at_level(logging.DEBUG):
        hashed = hash_password(PASSWORD)
        verify_password(PASSWORD, hashed)
        verify_password("wrong password!!", hashed)
        verify_password(PASSWORD, "garbage")
        verify_password(PASSWORD, "$argon2id$v=19$m=65536,t=3,p=4$AAAAAAAAAA$AAAAAAAAAA")
        verify_dummy_password(PASSWORD)
        hash_token(token)
    output = capsys.readouterr()
    for sensitive in (PASSWORD, "wrong password!!", hashed, token, hash_token(token), security._dummy_password_hash()):
        assert sensitive not in caplog.text
        assert sensitive not in output.out and sensitive not in output.err


# --- bounded Argon2 concurrency ---------------------------------------------------

import threading  # noqa: E402
import time  # noqa: E402

from app.core.security import PasswordHashingBusyError, warm_up_dummy_hash  # noqa: E402


class BlockingHasher:
    """Stub Argon2 that blocks until released, so concurrency is observable."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.entered = threading.Semaphore(0)
        self.lock = threading.Lock()
        self.running = 0
        self.peak = 0

    def _work(self) -> None:
        with self.lock:
            self.running += 1
            self.peak = max(self.peak, self.running)
        self.entered.release()
        self.release.wait(timeout=10)
        with self.lock:
            self.running -= 1

    def hash(self, password: str) -> str:
        self._work()
        return "stub-hash"

    def verify(self, password_hash: str, password: str) -> bool:
        self._work()
        return True


@pytest.fixture
def limited(monkeypatch: pytest.MonkeyPatch):
    def configure(slots: int, timeout: float) -> BlockingHasher:
        stub = BlockingHasher()
        monkeypatch.setattr(security, "_hasher", stub)
        shared = (threading.BoundedSemaphore(slots), timeout)  # one semaphore for every call
        monkeypatch.setattr(security, "_limits", lambda: shared)
        return stub

    return configure


def run_in_threads(target, count: int) -> list[threading.Thread]:
    threads = [threading.Thread(target=target, daemon=True) for _ in range(count)]
    for thread in threads:
        thread.start()
    return threads


def test_concurrency_never_exceeds_the_limit(limited) -> None:
    stub = limited(slots=2, timeout=10)
    threads = run_in_threads(lambda: hash_password(PASSWORD), 5)
    for _ in range(2):
        assert stub.entered.acquire(timeout=5)
    time.sleep(0.2)  # a broken limiter would let more threads in by now
    assert stub.running == 2
    stub.release.set()
    for thread in threads:
        thread.join(timeout=5)
    assert stub.peak == 2


@pytest.mark.parametrize("operation", [
    lambda: hash_password(PASSWORD),
    lambda: verify_password(PASSWORD, "stored-hash"),
], ids=["hash", "verify"])
def test_both_operations_time_out_with_a_dedicated_error_not_false(limited, operation) -> None:
    stub = limited(slots=1, timeout=0.05)
    holder = run_in_threads(lambda: hash_password(PASSWORD), 1)[0]  # takes the only slot
    assert stub.entered.acquire(timeout=5)
    with pytest.raises(PasswordHashingBusyError):
        operation()
    stub.release.set()
    holder.join(timeout=5)


def test_hash_and_verify_share_one_limit(limited) -> None:
    stub = limited(slots=1, timeout=0.05)
    holder = run_in_threads(lambda: verify_password(PASSWORD, "stored-hash"), 1)[0]
    assert stub.entered.acquire(timeout=5)
    with pytest.raises(PasswordHashingBusyError):
        hash_password(PASSWORD)  # blocked by a verification
    stub.release.set()
    holder.join(timeout=5)


@pytest.mark.parametrize("operation", [
    lambda: hash_password(PASSWORD),
    lambda: verify_password(PASSWORD, "stored-hash"),
], ids=["hash", "verify"])
def test_slot_is_released_after_an_unexpected_error(monkeypatch, operation) -> None:
    class Exploding:
        def hash(self, password: str) -> str:
            raise RuntimeError("boom")

        def verify(self, password_hash: str, password: str) -> bool:
            raise RuntimeError("boom")

    monkeypatch.setattr(security, "_hasher", Exploding())
    shared = (threading.BoundedSemaphore(1), 0.05)
    monkeypatch.setattr(security, "_limits", lambda: shared)
    for _ in range(3):  # a leaked slot would make the 2nd call raise PasswordHashingBusyError
        with pytest.raises(RuntimeError):
            operation()


def test_busy_error_message_has_no_sensitive_data(limited) -> None:
    stub = limited(slots=1, timeout=0.01)
    holder = run_in_threads(lambda: hash_password("x"), 1)[0]
    assert stub.entered.acquire(timeout=5)
    with pytest.raises(PasswordHashingBusyError) as exc:
        verify_password(PASSWORD, "stored-hash-value")
    assert PASSWORD not in str(exc.value) and "stored-hash-value" not in str(exc.value)
    stub.release.set()
    holder.join(timeout=5)


def test_limits_come_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setenv("ARGON2_MAX_CONCURRENCY", "3")
    monkeypatch.setenv("ARGON2_ACQUIRE_TIMEOUT_SECONDS", "1.5")
    get_settings.cache_clear()
    monkeypatch.setattr(security, "_limits_state", None)  # restored after the test
    try:
        semaphore, timeout = security._limits()
        assert timeout == 1.5
        assert [semaphore.acquire(blocking=False) for _ in range(4)] == [True, True, True, False]
    finally:
        get_settings.cache_clear()


def test_warm_up_builds_the_dummy_hash_once() -> None:
    security._dummy_password_hash.cache_clear()
    assert warm_up_dummy_hash() is None
    assert security._dummy_password_hash.cache_info().currsize == 1


def test_concurrent_first_calls_to_limits_share_one_semaphore(monkeypatch: pytest.MonkeyPatch) -> None:
    """With lru_cache each racing first caller built its own semaphore (found in review).

    The settings stub holds every thread that reaches it until all N have arrived (or a
    1 s fallback). A racy implementation lets all N in, so it fails every time; the locked
    one lets exactly one in, so it passes whatever the timing.
    """
    threads_count = 6
    arrived = threading.Event()
    counter_lock = threading.Lock()
    settings_calls = 0
    real_settings = security.get_settings()

    def slow_settings():
        nonlocal settings_calls
        with counter_lock:
            settings_calls += 1
            if settings_calls == threads_count:
                arrived.set()
        arrived.wait(timeout=1)
        return real_settings

    monkeypatch.setattr(security, "get_settings", slow_settings)
    monkeypatch.setattr(security, "_limits_state", None)

    start = threading.Barrier(threads_count)
    results: list[tuple] = []

    def first_call() -> None:
        start.wait(timeout=5)
        results.append(security._limits())

    for thread in run_in_threads(first_call, threads_count):
        thread.join(timeout=10)

    assert len(results) == threads_count
    assert len({id(semaphore) for semaphore, _ in results}) == 1
    assert settings_calls == 1  # settings were read once, by the winner
    assert security._limits() is results[0]
