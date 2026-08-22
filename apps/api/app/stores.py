"""Shared-state stores behind interfaces (R0).

The rate limiter, webhook replay cache, and toll-fraud counters must hold across
instances in production, so they are defined as interfaces with two backends:

- **In-process** — default; correct for a single instance and for tests. No
  external dependency.
- **Redis** — for multi-instance deployments. The ``redis`` client is imported
  lazily so tests and local dev never need the package installed.

A factory (``make_replay_cache`` / ``make_rate_limiter`` / ``make_counter_backend``)
selects the backend from configuration. When no Redis URL is configured, the
in-process backend is used and behaviour is identical to today.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Protocol

# --- Replay cache -----------------------------------------------------------

class ReplayCache(Protocol):
    """Records a one-time token (e.g. a webhook signature) and reports replays."""

    def seen(self, key: str, ttl_seconds: int = 300) -> bool:
        """Return True if ``key`` was already seen within the window; record it otherwise."""
        ...


class InMemoryReplayCache:
    def __init__(self) -> None:
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def seen(self, key: str, ttl_seconds: int = 300) -> bool:
        now = time.monotonic()
        with self._lock:
            # Purge expired entries so the cache does not grow unbounded.
            if self._seen:
                for k in [k for k, exp in self._seen.items() if exp <= now]:
                    self._seen.pop(k, None)
            if key in self._seen:
                return True
            self._seen[key] = now + ttl_seconds
            return False


class RedisReplayCache:
    def __init__(self, client, namespace: str = "replay") -> None:
        self._client = client
        self._ns = namespace

    def seen(self, key: str, ttl_seconds: int = 300) -> bool:
        # SET key value NX EX ttl → returns truthy only if the key was created,
        # so an existing key (already seen) yields a replay.
        created = self._client.set(f"{self._ns}:{key}", "1", nx=True, ex=ttl_seconds)
        return not created


# --- Rate limiter -----------------------------------------------------------

class RateLimiter(Protocol):
    def check(self, key: str) -> bool:
        """Return True if the event is allowed, False if the limit is exceeded."""
        ...

    def reset(self, key: str | None = None) -> None: ...


class InMemorySlidingWindowLimiter:
    """Sliding-window limiter (single instance / tests)."""

    def __init__(self, *, max_events: int, window_seconds: float) -> None:
        self.max_events = max_events
        self.window_seconds = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._events[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_events:
                return False
            bucket.append(now)
            return True

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._events.clear()
            else:
                self._events.pop(key, None)


class RedisRateLimiter:
    """Fixed-window limiter backed by Redis (multi-instance).

    Uses INCR + EXPIRE on a per-window key. Sufficient for brute-force protection
    on auth endpoints; the small window makes fixed vs sliding differences moot.
    """

    def __init__(self, client, *, max_events: int, window_seconds: float, namespace: str = "ratelimit") -> None:
        self._client = client
        self.max_events = max_events
        self.window_seconds = int(window_seconds)
        self._ns = namespace

    def _window_key(self, key: str, now: float) -> str:
        bucket = int(now // self.window_seconds)
        return f"{self._ns}:{key}:{bucket}"

    def check(self, key: str) -> bool:
        k = self._window_key(key, time.time())
        count = self._client.incr(k)
        if count == 1:
            self._client.expire(k, self.window_seconds)
        return count <= self.max_events

    def reset(self, key: str | None = None) -> None:
        # Best-effort; keys expire on their own. Only used by tests with in-memory.
        if key is not None:
            self._client.delete(f"{self._ns}:{key}")


# --- Toll-fraud counters ----------------------------------------------------

class CounterBackend(Protocol):
    def reserve_concurrency(self, org: str, limit: int) -> bool: ...
    def release_concurrency(self, org: str) -> None: ...
    def incr_daily(self, org: str, day: str, limit: int) -> bool: ...
    def reset(self) -> None: ...


class InMemoryCounterBackend:
    def __init__(self) -> None:
        self._active: dict[str, int] = defaultdict(int)
        self._daily: dict[str, int] = defaultdict(int)
        self._lock = threading.Lock()

    def reserve_concurrency(self, org: str, limit: int) -> bool:
        with self._lock:
            if self._active[org] >= limit:
                return False
            self._active[org] += 1
            return True

    def release_concurrency(self, org: str) -> None:
        with self._lock:
            if self._active[org] > 0:
                self._active[org] -= 1

    def incr_daily(self, org: str, day: str, limit: int) -> bool:
        with self._lock:
            key = f"{org}:{day}"
            if self._daily[key] >= limit:
                return False
            self._daily[key] += 1
            return True

    def reset(self) -> None:
        with self._lock:
            self._active.clear()
            self._daily.clear()


class RedisCounterBackend:
    def __init__(self, client, namespace: str = "tollfraud") -> None:
        self._client = client
        self._ns = namespace

    def reserve_concurrency(self, org: str, limit: int) -> bool:
        k = f"{self._ns}:active:{org}"
        count = self._client.incr(k)
        if count > limit:
            self._client.decr(k)
            return False
        return True

    def release_concurrency(self, org: str) -> None:
        k = f"{self._ns}:active:{org}"
        # Do not go below zero.
        if int(self._client.get(k) or 0) > 0:
            self._client.decr(k)

    def incr_daily(self, org: str, day: str, limit: int) -> bool:
        k = f"{self._ns}:daily:{org}:{day}"
        count = self._client.incr(k)
        if count == 1:
            self._client.expire(k, 60 * 60 * 26)  # ~1 day + slack
        return count <= limit

    def reset(self) -> None:  # pragma: no cover - production keys expire on their own
        pass


# --- Factory ----------------------------------------------------------------

_redis_client = None


def _get_redis_client(redis_url: str):
    """Lazily construct a shared Redis client (import only when configured)."""
    global _redis_client
    if _redis_client is None:
        import redis  # imported lazily; not needed for in-process/tests

        _redis_client = redis.Redis.from_url(redis_url, decode_responses=True)
    return _redis_client


def make_replay_cache(redis_url: str | None) -> ReplayCache:
    if redis_url:
        return RedisReplayCache(_get_redis_client(redis_url))
    return InMemoryReplayCache()


def make_rate_limiter(redis_url: str | None, *, max_events: int, window_seconds: float) -> RateLimiter:
    if redis_url:
        return RedisRateLimiter(
            _get_redis_client(redis_url), max_events=max_events, window_seconds=window_seconds
        )
    return InMemorySlidingWindowLimiter(max_events=max_events, window_seconds=window_seconds)


def make_counter_backend(redis_url: str | None) -> CounterBackend:
    if redis_url:
        return RedisCounterBackend(_get_redis_client(redis_url))
    return InMemoryCounterBackend()
