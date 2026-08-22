"""Shared-state store backends (R0).

Covers the in-process backends (the default) and the Redis backends via a small
fake client, so both code paths are exercised without a running Redis.
"""
import time

from app.stores import (
    InMemoryCounterBackend,
    InMemoryReplayCache,
    InMemorySlidingWindowLimiter,
    RedisCounterBackend,
    RedisRateLimiter,
    RedisReplayCache,
)


class FakeRedis:
    """Minimal in-memory stand-in for the redis client methods we use."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True

    def incr(self, key):
        self.store[key] = str(int(self.store.get(key, "0")) + 1)
        return int(self.store[key])

    def decr(self, key):
        self.store[key] = str(int(self.store.get(key, "0")) - 1)
        return int(self.store[key])

    def get(self, key):
        return self.store.get(key)

    def expire(self, key, seconds):
        return True

    def delete(self, key):
        self.store.pop(key, None)


# --- Replay cache -----------------------------------------------------------

def test_in_memory_replay_detects_repeat():
    cache = InMemoryReplayCache()
    assert cache.seen("sig-1") is False   # first time
    assert cache.seen("sig-1") is True    # replay
    assert cache.seen("sig-2") is False


def test_in_memory_replay_expires():
    cache = InMemoryReplayCache()
    assert cache.seen("sig", ttl_seconds=0) is False
    time.sleep(0.001)
    # Entry with ttl 0 is already expired → treated as unseen again.
    assert cache.seen("sig", ttl_seconds=0) is False


def test_redis_replay_detects_repeat():
    cache = RedisReplayCache(FakeRedis())
    assert cache.seen("sig-1") is False
    assert cache.seen("sig-1") is True


# --- Rate limiter -----------------------------------------------------------

def test_in_memory_rate_limiter_blocks_over_limit():
    limiter = InMemorySlidingWindowLimiter(max_events=2, window_seconds=60)
    assert limiter.check("k") is True
    assert limiter.check("k") is True
    assert limiter.check("k") is False   # third within window blocked
    limiter.reset("k")
    assert limiter.check("k") is True


def test_redis_rate_limiter_blocks_over_limit():
    limiter = RedisRateLimiter(FakeRedis(), max_events=2, window_seconds=60)
    assert limiter.check("k") is True
    assert limiter.check("k") is True
    assert limiter.check("k") is False


# --- Toll-fraud counters ----------------------------------------------------

def test_in_memory_counter_concurrency_and_release():
    c = InMemoryCounterBackend()
    assert c.reserve_concurrency("org", 2) is True
    assert c.reserve_concurrency("org", 2) is True
    assert c.reserve_concurrency("org", 2) is False   # at limit
    c.release_concurrency("org")
    assert c.reserve_concurrency("org", 2) is True     # slot freed


def test_in_memory_counter_daily_limit():
    c = InMemoryCounterBackend()
    assert c.incr_daily("org", "2026-01-01", 2) is True
    assert c.incr_daily("org", "2026-01-01", 2) is True
    assert c.incr_daily("org", "2026-01-01", 2) is False


def test_redis_counter_concurrency_never_negative():
    c = RedisCounterBackend(FakeRedis())
    assert c.reserve_concurrency("org", 1) is True
    assert c.reserve_concurrency("org", 1) is False
    c.release_concurrency("org")
    c.release_concurrency("org")  # extra release must not go negative
    assert c.reserve_concurrency("org", 1) is True


def test_redis_counter_daily_limit():
    c = RedisCounterBackend(FakeRedis())
    assert c.incr_daily("org", "2026-01-01", 1) is True
    assert c.incr_daily("org", "2026-01-01", 1) is False
