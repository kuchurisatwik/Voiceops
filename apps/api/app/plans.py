"""Subscription plan catalog (R5).

Plans are configuration, not database rows — the same principle as pricing
(ADR-0005). A plan is a monthly fee that includes a bundle of call minutes; usage
beyond the bundle is billed per minute (overage). Amounts are INR.

To add or reprice a plan, edit this catalog (and, in production, gate it behind a
release). Existing invoices are immutable snapshots, so repricing never rewrites
history.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Plan:
    id: str
    name: str
    monthly_inr: float
    included_minutes: int
    overage_inr_per_minute: float


# The launch catalog for dental/medical clinics (India-first). Overage rates sit
# above the fleet cost target (ADR-0003: INR 3-4/min) to preserve margin.
PLANS: dict[str, Plan] = {
    "starter": Plan("starter", "Starter", monthly_inr=2999.0, included_minutes=500,
                    overage_inr_per_minute=7.0),
    "growth": Plan("growth", "Growth", monthly_inr=7999.0, included_minutes=2000,
                   overage_inr_per_minute=6.0),
    "scale": Plan("scale", "Scale", monthly_inr=19999.0, included_minutes=6000,
                  overage_inr_per_minute=5.0),
}

DEFAULT_PLAN_ID = "starter"


def get_plan(plan_id: str) -> Plan | None:
    return PLANS.get(plan_id)


def list_plans() -> list[Plan]:
    return list(PLANS.values())
