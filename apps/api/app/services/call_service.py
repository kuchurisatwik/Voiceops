"""Turn realtime-runtime events into durable call records.

The realtime runtime keeps only live session state and publishes durable events
(call.started, call.disclosure_played, call.transcript.ready, recording.ready,
call.ended, ...) to the control plane. This service is idempotent per
(call_id, event_type) where it matters, and always tenant-scoped: the caller
sets the tenant context before invoking it.
"""
import json
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.billing import record_call_usage
from app.config import get_settings
from app.cost import ProviderCostCalculator, UsageAccumulator
from app.models import (
    Call,
    CallEvent,
    CallStatus,
    Customer,
    Goal,
    GoalResult,
    Memory,
    Recording,
    Transcript,
)
from app.pricing_repo import load_pricing
from app.storage import build_object_key


def _resolve_customer(db: Session, organization_id: str, phone: str | None) -> str | None:
    """Find or create the calling customer by phone (tenant-scoped), for memory."""
    if not phone:
        return None
    customer = (
        db.query(Customer)
        .filter(Customer.organization_id == organization_id, Customer.phone == phone)
        .first()
    )
    if customer is None:
        customer = Customer(organization_id=organization_id, phone=phone)
        db.add(customer)
        db.flush()
    return customer.id


def _derive_cost_from_usage(db: Session, organization_id: str, usage: dict) -> float:
    """Price measured usage into INR using the tenant's configured rates (ADR-0005).

    Cost is derived server-side from usage rather than trusted from the runtime,
    so it always reflects the currently configured provider rates.
    """
    calc = ProviderCostCalculator(load_pricing(db, organization_id))
    state = UsageAccumulator(
        stt_seconds=usage.get("stt_seconds", 0),
        tts_characters=usage.get("tts_characters", 0),
        llm_input_tokens=usage.get("llm_input_tokens", 0),
        llm_output_tokens=usage.get("llm_output_tokens", 0),
        telephony_minutes=usage.get("telephony_minutes", 0),
        infra_minutes=usage.get("infra_minutes", 0),
        tool_invocations=usage.get("tool_invocations", 0),
    ).price(calc)
    return state.total_estimated_cost


def _now() -> datetime:
    return datetime.now(UTC)


def _get_or_create_call(db: Session, event) -> Call:
    call = db.query(Call).filter(Call.id == event.call_id).first()
    if call is None:
        call = Call(
            id=event.call_id,
            organization_id=event.organization_id,
            agent_id=event.agent_id,
            session_id=event.session_id,
            customer_id=_resolve_customer(db, event.organization_id, event.from_number),
            direction=event.direction,
            status=CallStatus.IN_PROGRESS.value,
            from_number=event.from_number,
            to_number=event.to_number,
            started_at=_now(),
        )
        db.add(call)
        db.flush()
    return call


def apply_event(db: Session, event) -> Call:
    """Apply one runtime event; returns the affected call."""
    call = _get_or_create_call(db, event)
    payload = event.payload or {}

    # Always append the raw event for the audit/timeline (call_events).
    db.add(
        CallEvent(
            organization_id=event.organization_id,
            call_id=call.id,
            session_id=event.session_id or call.session_id,
            event_type=event.event_type,
            payload_json=json.dumps(payload) if payload else None,
            latency_ms=event.latency_ms,
            cost_estimate=event.cost_estimate,
        )
    )

    et = event.event_type
    if et == "call.disclosure_played":
        call.disclosure_played = True
        # Record the disclosure language on the call (ADR-0001).
        if payload.get("language"):
            call.language = payload["language"]
    elif et == "stt.completed":
        # Track the latest detected/selected language for the call.
        if payload.get("language"):
            call.language = payload["language"]
    elif et == "memory.record":
        # Persist a durable customer memory fact (only if we know the customer).
        if call.customer_id and payload.get("content"):
            db.add(
                Memory(
                    organization_id=event.organization_id,
                    customer_id=call.customer_id,
                    agent_id=call.agent_id,
                    kind=payload.get("kind", "fact"),
                    content=str(payload["content"]),
                    metadata_json=json.dumps(payload.get("metadata")) if payload.get("metadata") else None,
                )
            )
    elif et == "goal.result":
        # Record a per-call goal outcome, but only for a goal owned by this tenant.
        goal_id = payload.get("goal_id")
        goal = (
            db.query(Goal)
            .filter(Goal.id == goal_id, Goal.organization_id == event.organization_id)
            .first()
            if goal_id
            else None
        )
        if goal is not None:
            db.add(
                GoalResult(
                    organization_id=event.organization_id,
                    goal_id=goal.id,
                    call_id=call.id,
                    achieved=bool(payload.get("achieved", False)),
                    detail_json=json.dumps(payload.get("detail")) if payload.get("detail") else None,
                )
            )
    elif et == "call.transcript.ready":
        db.add(
            Transcript(
                organization_id=event.organization_id,
                call_id=call.id,
                segments_json=json.dumps(payload.get("segments", [])),
                language=payload.get("language", "en"),
                status="ready",
            )
        )
    elif et == "recording.ready":
        settings = get_settings()
        db.add(
            Recording(
                organization_id=event.organization_id,
                call_id=call.id,
                storage_key=payload.get("storage_key") or build_object_key(event.organization_id, call.id),
                duration_ms=payload.get("duration_ms"),
                retention_until=_now() + timedelta(days=settings.recording_retention_days),
            )
        )
    elif et == "call.ended":
        call.status = payload.get("status", CallStatus.COMPLETED.value)
        call.outcome = payload.get("outcome")
        call.ended_at = _now()
        if call.started_at is not None:
            started = call.started_at
            if started.tzinfo is None:  # SQLite returns naive datetimes
                started = started.replace(tzinfo=UTC)
            call.duration_ms = int((call.ended_at - started).total_seconds() * 1000)
        # Prefer cost derived server-side from measured usage at configured rates
        # (ADR-0005); fall back to a runtime-supplied estimate for compatibility.
        usage = payload.get("usage")
        if usage:
            call.cost_estimate = _derive_cost_from_usage(db, event.organization_id, usage)
        elif event.cost_estimate is not None:
            call.cost_estimate = event.cost_estimate
        # Meter the completed call for billing (R5): a UsageEvent is the single
        # source of truth for invoicing. Idempotent per call.
        db.flush()  # ensure duration_ms/cost_estimate are set before metering
        record_call_usage(db, call)

    db.commit()
    return call
