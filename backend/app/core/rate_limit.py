"""In-memory sliding-window rate limiting for authentication endpoints.

Process-local by design: the counters live in this process's memory, so they reset
on every restart/deploy and are NOT shared between workers or instances. With N
workers an attacker effectively gets N times the limit. That is acceptable for a
single-instance MVP; a shared store would be needed to scale out.

Algorithm (sliding window log): per key, keep the timestamps of the *allowed*
attempts inside the window. An attempt is allowed while fewer than `limit` remain.
Rejected attempts are not recorded, so an attacker cannot extend their own lockout
by hammering. Retry-After is when the oldest recorded attempt leaves the window.

Memory is bounded: at most `max_keys` keys per limit, at most `limit` timestamps per
key. Keys are kept ordered by their newest attempt, so expired keys are dropped from
the front in O(1) each. When the table is full of live keys, new keys are REJECTED
(fail closed), with Retry-After set to when the oldest key expires. A single IP can't
fill the table by itself because it is stopped by the per-IP limit first.
"""
import hashlib
import math
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable

from app.core.config import Settings


class RateLimitExceeded(Exception):
    """Raised when a limit is hit. `retry_after` is whole seconds, at least 1."""

    def __init__(self, retry_after: int) -> None:
        super().__init__("Rate limit exceeded")  # no keys, emails or IPs in the message
        self.retry_after = retry_after


class _Limit:
    """One limit (e.g. 5 per 15 min). Not thread-safe: AuthRateLimiter holds the lock."""

    def __init__(self, attempts: int, window_seconds: float, max_keys: int) -> None:
        self.attempts = attempts
        self.window = window_seconds
        self.max_keys = max_keys
        # key -> timestamps of allowed attempts, ordered by each key's newest timestamp.
        self.entries: OrderedDict[str, deque[float]] = OrderedDict()

    def _drop_expired_keys(self, now: float) -> None:
        while self.entries:
            oldest_key = next(iter(self.entries))
            if self.entries[oldest_key][-1] + self.window > now:
                break  # later keys have newer timestamps, so they are alive too
            del self.entries[oldest_key]

    def retry_after(self, key: str, now: float) -> float:
        """Seconds until an attempt for `key` would be allowed; 0 means allowed now."""
        self._drop_expired_keys(now)
        timestamps = self.entries.get(key)
        if timestamps is None:
            if len(self.entries) >= self.max_keys:  # full of live keys: fail closed
                newest_of_oldest_key = next(iter(self.entries.values()))[-1]
                return newest_of_oldest_key + self.window - now
            return 0
        while timestamps[0] + self.window <= now:  # never empties: the key is alive
            timestamps.popleft()
        if len(timestamps) >= self.attempts:
            return timestamps[0] + self.window - now
        return 0

    def record(self, key: str, now: float) -> None:
        timestamps = self.entries.setdefault(key, deque())
        timestamps.append(now)
        self.entries.move_to_end(key)


def _hash_key(*parts: str) -> str:
    """Fixed-size key that doesn't keep raw emails in memory."""
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()


class AuthRateLimiter:
    """Login and registration limits. Call before doing any expensive work."""

    def __init__(
        self,
        *,
        login_email_attempts: int,
        login_ip_attempts: int,
        login_window_seconds: float,
        register_ip_attempts: int,
        register_window_seconds: float,
        max_keys: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        # Independent counters: login and registration never share state.
        self._login_ip_email = _Limit(login_email_attempts, login_window_seconds, max_keys)
        self._login_ip = _Limit(login_ip_attempts, login_window_seconds, max_keys)
        self._register_ip = _Limit(register_ip_attempts, register_window_seconds, max_keys)

    def check_login(self, ip: str, email: str) -> None:
        """Count a login attempt. Both limits must allow it, otherwise nothing is recorded."""
        email_key = _hash_key(ip, email.strip().lower())
        self._check([(self._login_ip_email, email_key), (self._login_ip, ip)])

    def check_register(self, ip: str) -> None:
        self._check([(self._register_ip, ip)])

    def _check(self, limits: list[tuple[_Limit, str]]) -> None:
        # Only dict/deque work happens under the lock: no I/O, no hashing of passwords.
        with self._lock:
            now = self._clock()
            wait = max(limit.retry_after(key, now) for limit, key in limits)
            if wait <= 0:
                for limit, key in limits:
                    limit.record(key, now)
                return
        raise RateLimitExceeded(max(1, math.ceil(wait)))


def create_auth_rate_limiter(settings: Settings) -> AuthRateLimiter:
    return AuthRateLimiter(
        login_email_attempts=settings.rate_limit_login_email_attempts,
        login_ip_attempts=settings.rate_limit_login_ip_attempts,
        login_window_seconds=settings.rate_limit_login_window_seconds,
        register_ip_attempts=settings.rate_limit_register_ip_attempts,
        register_window_seconds=settings.rate_limit_register_window_seconds,
        max_keys=settings.rate_limit_max_keys,
    )
