"""Billing service (R5): usage metering and invoice generation.

Flow:
  1. When a call completes, ``record_call_usage`` writes a ``UsageEvent`` — the
     single source of truth for billing inputs (billable minutes + provider cost).
  2. ``current_period_usage`` aggregates unbilled usage for a tenant.
  3. ``generate_invoice`` rolls a period's usage into an immutable ``Invoice``
     (subscription fee + metered overage) and marks those usage events billed.

Plans are configuration (``app/plans.py``); pricing/rates are configuration too
(ADR-0005). Invoices snapshot the numbers so history never changes under repricing.
"""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import (
    Call,
    CallStatus,
    Invoice,
    Organization,
    Subscription,
    SubscriptionStatus,
    UsageEvent,
)
from app.plans import DEFAULT_PLAN_ID, Plan, get_plan


def _now() -> datetime:
    return datetime.now(UTC)


def get_or_create_subscription(db: Session, organization_id: str) -> Subscription:
    """Return the tenant's subscription, creating a default (Starter) if absent."""
    sub = (
        db.query(Subscription)
        .filter(Subscription.organization_id == organization_id)
        .first()
    )
    if sub is None:
        sub = Subscription(
            organization_id=organization_id,
            plan_id=DEFAULT_PLAN_ID,
            status=SubscriptionStatus.ACTIVE.value,
            current_period_start=_now(),
        )
        db.add(sub)
        db.flush()
    return sub


def set_plan(db: Session, organization_id: str, plan_id: str) -> Subscription:
    """Switch the tenant to a new plan (validated against the catalog)."""
    if get_plan(plan_id) is None:
        raise ValueError(f"Unknown plan: {plan_id!r}")
    sub = get_or_create_subscription(db, organization_id)
    sub.plan_id = plan_id
    sub.status = SubscriptionStatus.ACTIVE.value
    db.flush()
    return sub


def record_call_usage(db: Session, call: Call) -> UsageEvent | None:
    """Meter a completed call into a UsageEvent (idempotent per call).

    Billable minutes are rounded up to the next whole minute (standard telecom
    practice). Calls with no duration are not metered.
    """
    if call.duration_ms is None or call.duration_ms <= 0:
        return None
    # Self-serve demo tenants are never billed (instant-demo-call-setup, Req 9.4).
    org = db.get(Organization, call.organization_id)
    if org is not None and org.is_demo:
        return None
    # Idempotency: never meter the same call twice.
    existing = db.query(UsageEvent).filter(UsageEvent.call_id == call.id).first()
    if existing is not None:
        return existing

    billable_minutes = math.ceil(call.duration_ms / 60000.0)
    event = UsageEvent(
        organization_id=call.organization_id,
        call_id=call.id,
        kind="call_minutes",
        quantity=float(billable_minutes),
        cost_inr=call.cost_estimate or 0.0,
    )
    db.add(event)
    db.flush()
    return event


def current_period_usage(db: Session, organization_id: str) -> dict:
    """Summarise not-yet-invoiced usage for a tenant."""
    q = db.query(
        func.coalesce(func.sum(UsageEvent.quantity), 0.0),
        func.coalesce(func.sum(UsageEvent.cost_inr), 0.0),
        func.count(UsageEvent.id),
    ).filter(
        UsageEvent.organization_id == organization_id,
        UsageEvent.invoice_id.is_(None),
    )
    minutes, cost, count = q.one()
    return {
        "unbilled_minutes": round(float(minutes), 2),
        "unbilled_cost_inr": round(float(cost), 4),
        "unbilled_events": int(count),
    }


def _price_invoice(plan: Plan, used_minutes: float) -> dict:
    """Compute subscription + overage from plan bundle and used minutes."""
    overage_minutes = max(0.0, used_minutes - plan.included_minutes)
    overage_inr = round(overage_minutes * plan.overage_inr_per_minute, 2)
    subscription_inr = round(plan.monthly_inr, 2)
    return {
        "included_minutes": plan.included_minutes,
        "used_minutes": round(used_minutes, 2),
        "overage_minutes": round(overage_minutes, 2),
        "subscription_inr": subscription_inr,
        "overage_inr": overage_inr,
        "total_inr": round(subscription_inr + overage_inr, 2),
    }


def generate_invoice(
    db: Session,
    organization_id: str,
    period_start: datetime,
    period_end: datetime,
) -> Invoice:
    """Roll unbilled usage in [period_start, period_end) into an immutable invoice.

    Marks the included usage events as billed (sets ``invoice_id``) so they are
    never double-billed.
    """
    sub = get_or_create_subscription(db, organization_id)
    plan = get_plan(sub.plan_id) or get_plan(DEFAULT_PLAN_ID)

    events = (
        db.query(UsageEvent)
        .filter(
            UsageEvent.organization_id == organization_id,
            UsageEvent.invoice_id.is_(None),
            UsageEvent.created_at >= period_start,
            UsageEvent.created_at < period_end,
        )
        .all()
    )
    used_minutes = sum(e.quantity for e in events)
    priced = _price_invoice(plan, used_minutes)

    invoice = Invoice(
        organization_id=organization_id,
        plan_id=plan.id,
        period_start=period_start,
        period_end=period_end,
        currency="INR",
        line_items_json=json.dumps(
            [
                {"label": f"{plan.name} plan (monthly)", "amount_inr": priced["subscription_inr"]},
                {
                    "label": f"Overage: {priced['overage_minutes']} min @ INR {plan.overage_inr_per_minute}/min",
                    "amount_inr": priced["overage_inr"],
                },
            ]
        ),
        **priced,
    )
    db.add(invoice)
    db.flush()

    for e in events:
        e.invoice_id = invoice.id
    db.commit()
    return invoice


def billable_calls_query(db: Session, organization_id: str):
    """Completed calls for a tenant (helper for reconciliation/reporting)."""
    return (
        db.query(Call)
        .filter(
            Call.organization_id == organization_id,
            Call.status == CallStatus.COMPLETED.value,
        )
    )
