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


# --- Instant demo (public endpoints) -----------------------------------------
# Demo creation: at most N per client IP per hour (default 5), and the same cap per
# contact email when one is supplied. Token minting gets a looser per-IP cap so a
# guest can retry a call without being able to hammer LiveKit.
_DEMO_WINDOW_SECONDS = 3600.0
_demo_settings = get_settings()
demo_ip_limiter = make_rate_limiter(
    _demo_settings.redis_url, max_events=_demo_settings.demo_max_per_ip_per_hour,
    window_seconds=_DEMO_WINDOW_SECONDS,
)
demo_email_limiter = make_rate_limiter(
    _demo_settings.redis_url, max_events=_demo_settings.demo_max_per_ip_per_hour,
    window_seconds=_DEMO_WINDOW_SECONDS,
)
demo_call_limiter = make_rate_limiter(
    _demo_settings.redis_url, max_events=max(10, 4 * _demo_settings.demo_max_per_ip_per_hour),
    window_seconds=_DEMO_WINDOW_SECONDS,
)

_DEMO_LIMIT_DETAIL = "Too many demos created from your network. Please try again in an hour."


def enforce_demo_create_limit(request: Request, contact_email: str | None = None) -> None:
    if not demo_ip_limiter.check(f"demo::{client_ip(request)}"):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=_DEMO_LIMIT_DETAIL)
    if contact_email and not demo_email_limiter.check(f"demo-email::{contact_email.lower()}"):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=_DEMO_LIMIT_DETAIL)


def enforce_demo_call_limit(request: Request) -> None:
    if not demo_call_limiter.check(f"demo-call::{client_ip(request)}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many call attempts. Please wait a while and try again.",
        )


# Signup: at most 30 new workspaces per client IP per hour (abuse / bulk-creation guard).
signup_limiter = make_rate_limiter(get_settings().redis_url, max_events=30, window_seconds=3600.0)


def enforce_signup_rate_limit(request: Request) -> None:
    if not signup_limiter.check(f"signup::{client_ip(request)}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many workspaces created from your network. Please try again later.",
        )
