"""Brute-force / rate-limit protection (G-4).

A simple in-process sliding-window limiter. It is sufficient for a single API
instance and for tests; for multi-instance production it must be backed by Redis
(same interface, swap the store). Applied to authentication endpoints where
brute force is the primary risk.
"""
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status


class SlidingWindowLimiter:
    def __init__(self, *, max_events: int, window_seconds: float) -> None:
        self.max_events = max_events
        self.window_seconds = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> bool:
        """Return True if the event is allowed, False if the limit is exceeded."""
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


# Login: at most 5 attempts per (IP + email) per minute.
login_limiter = SlidingWindowLimiter(max_events=5, window_seconds=60.0)


def client_ip(request: Request) -> str:
    # X-Forwarded-For is set by the load balancer in production; fall back to peer.
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def enforce_login_rate_limit(request: Request, email: str) -> None:
    key = f"{client_ip(request)}::{email.lower()}"
    if not login_limiter.check(key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Please wait and try again.",
        )
