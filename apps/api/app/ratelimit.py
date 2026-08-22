"""Brute-force / rate-limit protection (G-4).

The limiter is now defined behind a store interface (``app.stores``) so it can be
backed by Redis in multi-instance production while staying in-process for a single
instance and for tests. Backend selection is driven by ``settings.redis_url``.
Applied to authentication endpoints where brute force is the primary risk.
"""
from fastapi import HTTPException, Request, status

from app.config import get_settings
from app.stores import make_rate_limiter

# Login: at most 5 attempts per (IP + email) per minute. Backend chosen by config.
login_limiter = make_rate_limiter(
    get_settings().redis_url, max_events=5, window_seconds=60.0
)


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
