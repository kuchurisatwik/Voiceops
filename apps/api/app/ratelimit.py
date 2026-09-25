"""Brute-force / rate-limit protection (G-4).

The limiter is now defined behind a store interface (``app.stores``) so it can be
backed by Redis in multi-instance production while staying in-process for a single
instance and for tests. Backend selection is driven by ``settings.redis_url``.
Applied to authentication endpoints where brute force is the primary risk.
"""
import ipaddress
from functools import lru_cache

from fastapi import HTTPException, Request, status

from app.config import get_settings
from app.stores import make_rate_limiter

# Login: at most 5 attempts per (IP + email) per minute. Backend chosen by config.
login_limiter = make_rate_limiter(
    get_settings().redis_url, max_events=5, window_seconds=60.0
)

# Peers believed in local development and tests: the machine itself (the benchmarks set the
# header from 127.0.0.1) and Starlette's TestClient. Never in a deployment.
_LOCAL_PEERS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})
Network = ipaddress.IPv4Network | ipaddress.IPv6Network


def _in(address: str, networks: list[Network]) -> bool:
    try:
        ip = ipaddress.ip_address(address.strip())
    except ValueError:
        return False
    return any(ip in net for net in networks)


def resolve_client_ip(peer: str, forwarded: str | None, trusted: list[Network], *, trust_local: bool) -> str:
    """The address of the actual caller.

    X-Forwarded-For is only evidence when the connection came from a proxy we run; anyone else can
    write whatever they like into it (the demo rate limit was bypassed exactly that way). Behind a
    trusted proxy, proxies APPEND the address they saw, so the header is walked from the right and
    the first hop that is not one of ours is the client - a fake address a client prepends is never
    reached.
    """
    def is_ours(address: str) -> bool:
        return _in(address, trusted) or (trust_local and address.strip() in _LOCAL_PEERS)

    if not forwarded or not is_ours(peer):
        return peer
    for hop in reversed([h.strip() for h in forwarded.split(",") if h.strip()]):
        if is_ours(hop):
            continue
        try:
            ipaddress.ip_address(hop)
        except ValueError:
            return peer                     # garbage in the header: trust nothing in it
        return hop
    return peer


@lru_cache
def _trusted_networks(spec: str) -> list[Network]:
    networks: list[Network] = []
    for part in (spec or "").split(","):
        if part.strip():
            networks.append(ipaddress.ip_network(part.strip(), strict=False))
    return networks


def client_ip(request: Request) -> str:
    settings = get_settings()
    peer = request.client.host if request.client else "unknown"
    return resolve_client_ip(peer, request.headers.get("x-forwarded-for"),
                             _trusted_networks(settings.trusted_proxies),
                             trust_local=not settings.is_production_like)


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
_DEMO_BUSY_DETAIL = "The demo is very busy today. Please try again tomorrow."
# Across every caller, per day: the per-address limits cannot see someone rotating addresses.
_DAY_SECONDS = 86400.0
demo_global_create_limiter = make_rate_limiter(
    _demo_settings.redis_url, max_events=_demo_settings.demo_daily_create_cap, window_seconds=_DAY_SECONDS,
)
demo_global_call_limiter = make_rate_limiter(
    _demo_settings.redis_url, max_events=_demo_settings.demo_daily_call_cap, window_seconds=_DAY_SECONDS,
)


def enforce_demo_create_limit(request: Request, contact_email: str | None = None) -> None:
    if not demo_ip_limiter.check(f"demo::{client_ip(request)}"):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=_DEMO_LIMIT_DETAIL)
    if contact_email and not demo_email_limiter.check(f"demo-email::{contact_email.lower()}"):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=_DEMO_LIMIT_DETAIL)
    if not demo_global_create_limiter.check("demo-global-create"):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=_DEMO_BUSY_DETAIL)


def enforce_demo_call_limit(request: Request) -> None:
    if not demo_call_limiter.check(f"demo-call::{client_ip(request)}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many call attempts. Please wait a while and try again.",
        )
    if not demo_global_call_limiter.check("demo-global-call"):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=_DEMO_BUSY_DETAIL)


# Signup: at most 30 new workspaces per client IP per hour (abuse / bulk-creation guard).
signup_limiter = make_rate_limiter(get_settings().redis_url, max_events=30, window_seconds=3600.0)


def enforce_signup_rate_limit(request: Request) -> None:
    if not signup_limiter.check(f"signup::{client_ip(request)}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many workspaces created from your network. Please try again later.",
        )
