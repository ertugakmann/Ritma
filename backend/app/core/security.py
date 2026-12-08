"""Password hashing and opaque session-token helpers.

Nothing here logs, and nothing here returns a plaintext password or raw token
except `new_token()`, whose result the caller sends only in a cookie.
"""
import hashlib
import logging
import secrets
import threading
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# RFC 9106 "low-memory" profile: Argon2id, 64 MiB, 3 passes, 4 lanes.
_hasher = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=4, type=Type.ID)


class PasswordHashingBusyError(Exception):
    """No Argon2 slot became free in time. The API layer turns this into HTTP 503."""


_limits_lock = threading.Lock()
_limits_state: tuple[threading.BoundedSemaphore, float] | None = None


def _limits() -> tuple[threading.BoundedSemaphore, float]:
    """The one shared semaphore and the wait timeout, created on first use.

    Double-checked locking: lru_cache would let concurrent first callers each build
    their own semaphore, which would silently break the limit.
    """
    global _limits_state
    if _limits_state is None:
        with _limits_lock:
            if _limits_state is None:
                settings = get_settings()
                _limits_state = (
                    threading.BoundedSemaphore(settings.argon2_max_concurrency),
                    settings.argon2_acquire_timeout_seconds,
                )
    return _limits_state


@contextmanager
def _argon2_slot() -> Iterator[None]:
    """Each Argon2 call uses 64 MiB, so only a few may run at once."""
    semaphore, timeout = _limits()
    if not semaphore.acquire(timeout=timeout):
        raise PasswordHashingBusyError("Too many password operations in progress")
    try:
        yield
    finally:
        semaphore.release()


def normalize_password(password: str) -> str:
    """NFKC so visually identical passwords hash the same. Idempotent, never truncates.

    NFKC can change the length (e.g. "e" + combining accent becomes one character),
    so apply password-length policy to the normalized value.
    """
    return unicodedata.normalize("NFKC", password)


def hash_password(password: str) -> str:
    """Hash a password with Argon2id.

    Raises UnicodeEncodeError for a password containing a lone surrogate (it
    cannot be encoded as UTF-8). Request validation rejects those before this point.
    """
    normalized = normalize_password(password)
    with _argon2_slot():
        return _hasher.hash(normalized)


def verify_password(password: str, password_hash: str) -> bool:
    """True only for a match. A wrong password or a malformed stored hash is False.

    Raises PasswordHashingBusyError (never False) if no Argon2 slot frees up in time.
    """
    normalized = normalize_password(password)
    try:
        with _argon2_slot():  # PasswordHashingBusyError is deliberately not caught here
            return _hasher.verify(password_hash, normalized)
    except VerifyMismatchError:
        return False  # an ordinary wrong password: expected, not worth logging
    except VerificationError as exc:
        # Corrupt stored hash or a library failure (e.g. out of memory). Still
        # a failed login, but visible. Log the type only: messages could carry hash data.
        logger.warning("Password verification failed unexpectedly (%s)", type(exc).__name__)
        return False
    except (InvalidHashError, UnicodeEncodeError):
        # Stored hash is not an Argon2 hash / not ASCII. Other errors (e.g. a
        # None password -> TypeError) are programming errors and propagate.
        return False


def password_needs_rehash(password_hash: str) -> bool:
    """True if a valid hash uses weaker parameters than the current ones.

    Call it only after a successful verify_password(). A malformed hash returns
    False: it can never verify, so it never reaches a rehash.
    """
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return False


@lru_cache
def _dummy_password_hash() -> str:
    # Hash of a random password nobody ever sees. Built once, normally by
    # warm_up_dummy_hash() at app startup (never at import), then reused. The
    # cache is only a fallback if something calls this before the warm-up.
    return hash_password(secrets.token_urlsafe(32))


def warm_up_dummy_hash() -> None:
    """Build the dummy hash now (app startup) so the first unknown-email login isn't slower."""
    _dummy_password_hash()


def verify_dummy_password(password: str) -> None:
    """Spend the same time as a real check when the account doesn't exist (login).

    Always fails by design; the result is discarded.
    """
    verify_password(password, _dummy_password_hash())


def new_token() -> str:
    """Opaque session token: 256 bits from the OS CSPRNG."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """SHA-256 hex digest (64 chars): what AuthSession.token_hash stores.

    Fast hashing is fine here because the token is already 256 bits of randomness.
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
