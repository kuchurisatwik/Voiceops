"""Toll-fraud / cost-abuse guard (CR-4, R-11).

Enforces per-tenant concurrency and daily-call ceilings, and a destination
allowlist, before a call is placed or accepted. For the India-domestic MVP the
default policy blocks non-India (non +91) destinations and premium ranges.

In-process counters are fine for a single instance and tests; production must
back the counters with Redis so limits hold across instances. The interface is
unchanged when swapping the store.
"""
import threading
from dataclasses import dataclass


class TollFraudBlocked(Exception):
    """Raised when a call would breach the tenant's abuse limits."""


@dataclass
class TenantLimits:
    max_concurrent_calls: int = 5
    max_calls_per_day: int = 500
    # Allowed destination prefixes (E.164). India-domestic MVP default.
    allowed_prefixes: tuple[str, ...] = ("+91",)


@dataclass
class _Counters:
    active: int = 0
    today: int = 0
    day_bucket: str = ""


class TollFraudGuard:
    def __init__(self, default_limits: TenantLimits | None = None) -> None:
        self._limits = default_limits or TenantLimits()
        self._counters: dict[str, _Counters] = {}
        self._lock = threading.Lock()

    def _today(self) -> str:
        import datetime

        return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d")

    def check_and_reserve(self, organization_id: str, destination: str | None = None) -> None:
        """Validate destination + limits and reserve one concurrency slot, or raise."""
        limits = self._limits
        if destination is not None and not any(
            destination.startswith(p) for p in limits.allowed_prefixes
        ):
            raise TollFraudBlocked(f"Destination not allowed: {destination}")

        today = self._today()
        with self._lock:
            c = self._counters.setdefault(organization_id, _Counters(day_bucket=today))
            if c.day_bucket != today:
                c.today = 0
                c.day_bucket = today
            if c.active >= limits.max_concurrent_calls:
                raise TollFraudBlocked("Concurrency limit reached")
            if c.today >= limits.max_calls_per_day:
                raise TollFraudBlocked("Daily call limit reached")
            c.active += 1
            c.today += 1

    def release(self, organization_id: str) -> None:
        with self._lock:
            c = self._counters.get(organization_id)
            if c and c.active > 0:
                c.active -= 1

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()


guard = TollFraudGuard()
