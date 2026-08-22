"""Billing service (R5): metering, subscription defaults, invoice generation."""
from datetime import UTC, datetime, timedelta

from app.billing import (
    current_period_usage,
    generate_invoice,
    get_or_create_subscription,
    record_call_usage,
    set_plan,
)
from app.models import Call, CallStatus, Invoice, UsageEvent
from app.plans import DEFAULT_PLAN_ID, get_plan, list_plans


def _completed_call(org: str, duration_ms: int, cost: float) -> Call:
    return Call(
        organization_id=org, direction="inbound", status=CallStatus.COMPLETED.value,
        duration_ms=duration_ms, cost_estimate=cost, started_at=datetime.now(UTC),
        ended_at=datetime.now(UTC),
    )


def test_default_subscription_is_starter(db_session):
    sub = get_or_create_subscription(db_session, "org-1")
    assert sub.plan_id == DEFAULT_PLAN_ID
    assert sub.status == "active"
    # Idempotent: calling again returns the same subscription (unique per org).
    assert get_or_create_subscription(db_session, "org-1").id == sub.id


def test_set_plan_switches_and_validates(db_session):
    sub = set_plan(db_session, "org-2", "growth")
    assert sub.plan_id == "growth"
    try:
        set_plan(db_session, "org-2", "does-not-exist")
        raise AssertionError("expected ValueError")
    except ValueError:
        pass


def test_record_call_usage_rounds_up_minutes_and_is_idempotent(db_session):
    call = _completed_call("org-3", duration_ms=90_000, cost=1.5)  # 1.5 min -> 2 billable
    db_session.add(call)
    db_session.flush()

    ev = record_call_usage(db_session, call)
    assert ev is not None and ev.quantity == 2.0 and ev.cost_inr == 1.5

    # Second call does not create a duplicate usage event.
    again = record_call_usage(db_session, call)
    assert again.id == ev.id
    assert db_session.query(UsageEvent).filter(UsageEvent.call_id == call.id).count() == 1


def test_record_call_usage_skips_zero_duration(db_session):
    call = _completed_call("org-4", duration_ms=0, cost=0.0)
    db_session.add(call)
    db_session.flush()
    assert record_call_usage(db_session, call) is None


def test_current_period_usage_sums_unbilled(db_session):
    for ms, cost in [(60_000, 1.0), (120_000, 2.0)]:
        c = _completed_call("org-5", ms, cost)
        db_session.add(c)
        db_session.flush()
        record_call_usage(db_session, c)
    usage = current_period_usage(db_session, "org-5")
    assert usage["unbilled_minutes"] == 3.0  # 1 + 2 billable minutes
    assert usage["unbilled_cost_inr"] == 3.0
    assert usage["unbilled_events"] == 2


def test_generate_invoice_prices_subscription_only_within_bundle(db_session):
    # Starter includes 500 min; a few minutes stay within the bundle (no overage).
    for _ in range(3):
        c = _completed_call("org-6", 60_000, 1.0)
        db_session.add(c)
        db_session.flush()
        record_call_usage(db_session, c)

    start = datetime.now(UTC) - timedelta(hours=1)
    end = datetime.now(UTC) + timedelta(hours=1)
    inv = generate_invoice(db_session, "org-6", start, end)

    plan = get_plan(DEFAULT_PLAN_ID)
    assert inv.used_minutes == 3.0
    assert inv.overage_minutes == 0.0
    assert inv.overage_inr == 0.0
    assert inv.subscription_inr == plan.monthly_inr
    assert inv.total_inr == plan.monthly_inr

    # Usage events are now marked billed and won't be re-invoiced.
    assert current_period_usage(db_session, "org-6")["unbilled_minutes"] == 0.0


def test_generate_invoice_charges_overage_beyond_bundle(db_session):
    set_plan(db_session, "org-7", "starter")
    plan = get_plan("starter")
    # One usage event exceeding the included bundle by 10 minutes.
    c = _completed_call("org-7", duration_ms=(plan.included_minutes + 10) * 60_000, cost=50.0)
    db_session.add(c)
    db_session.flush()
    record_call_usage(db_session, c)

    start = datetime.now(UTC) - timedelta(hours=1)
    end = datetime.now(UTC) + timedelta(hours=1)
    inv = generate_invoice(db_session, "org-7", start, end)

    assert inv.overage_minutes == 10.0
    assert inv.overage_inr == round(10.0 * plan.overage_inr_per_minute, 2)
    assert inv.total_inr == round(plan.monthly_inr + inv.overage_inr, 2)
    assert db_session.query(Invoice).filter(Invoice.organization_id == "org-7").count() == 1


def test_plan_catalog_shape():
    plans = list_plans()
    assert {p.id for p in plans} == {"starter", "growth", "scale"}
    assert all(p.monthly_inr > 0 and p.included_minutes > 0 for p in plans)
