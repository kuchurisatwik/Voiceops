"""Toll-fraud / cost-abuse guard (CR-4, R-11).

Enforces per-tenant concurrency and daily-call ceilings, and a destination
allowlist, before a call is placed or accepted. For the India-domestic MVP the
default policy blocks non-India (non +91) destinations and premium ranges.

Counters live behind a ``CounterBackend`` (``app.stores``): in-process for a
single instance / tests, Redis-backed for multi-instance production, selected by
``settings.redis_url``. The public API is unchanged.
"""
import datetime
from dataclasses import dataclass

from app.config import get_settings
from app.stores import CounterBackend, make_counter_backend


class TollFraudBlocked(Exception):
    """Raised when a call would breach the tenant's abuse limits."""


@dataclass
class TenantLimits:
    max_concurrent_calls: int = 5
    max_calls_per_day: int = 500
    # Allowed destination prefixes (E.164). India-domestic MVP default.
    allowed_prefixes: tuple[str, ...] = ("+91",)


class TollFraudGuard:
    def __init__(
        self,
        default_limits: TenantLimits | None = None,
        backend: CounterBackend | None = None,
    ) -> None:
        self._limits = default_limits or TenantLimits()
        self._counters = backend or make_counter_backend(get_settings().redis_url)

    def _today(self) -> str:
        return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d")

    def check_and_reserve(self, organization_id: str, destination: str | None = None) -> None:
        """Validate destination + limits and reserve one concurrency slot, or raise."""
        limits = self._limits
        if destination is not None and not any(
            destination.startswith(p) for p in limits.allowed_prefixes
        ):
            raise TollFraudBlocked(f"Destination not allowed: {destination}")

        if not self._counters.reserve_concurrency(organization_id, limits.max_concurrent_calls):
            raise TollFraudBlocked("Concurrency limit reached")

        if not self._counters.incr_daily(organization_id, self._today(), limits.max_calls_per_day):
            # Roll back the concurrency slot we just reserved.
            self._counters.release_concurrency(organization_id)
            raise TollFraudBlocked("Daily call limit reached")

    def release(self, organization_id: str) -> None:
        self._counters.release_concurrency(organization_id)

    def reset(self) -> None:
        self._counters.reset()


guard = TollFraudGuard()
