"""Turn realtime-runtime events into durable call records.

The realtime runtime keeps only live session state and publishes durable events
(call.started, call.disclosure_played, call.transcript.ready, recording.ready,
call.ended, ...) to the control plane. This service is idempotent per
(call_id, event_type) where it matters, and always tenant-scoped: the caller
sets the tenant context before invoking it.
"""
import json
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.billing import record_call_usage
from app.config import get_settings
from app.cost import ProviderCostCalculator, UsageAccumulator
from app.models import (
    Agent,
    Call,
    CallEvent,
    CallStatus,
    Customer,
    Goal,
    GoalResult,
    Memory,
    Recording,
    ToolExecution,
    Transcript,
)
from app.pricing_repo import load_pricing
from app.storage import build_object_key

logger = logging.getLogger(__name__)

# Tool executions that count as billable invocations (a denied call never ran).
_BILLABLE_TOOL_STATUSES = ("succeeded", "failed")
# How many durable facts a caller lookup returns (newest first).
_LOOKUP_FACTS = 5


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


def lookup_customer(db: Session, organization_id: str, phone: str, *, max_facts: int = _LOOKUP_FACTS) -> dict:
    """Who is calling and what we remember about them, for the runtime's opening turn.

    Returns ``{"customer_id", "name", "facts"}`` — ``facts`` being the content of the
    caller's most recent durable memories, newest first. Unknown callers (or another
    tenant's number) yield nulls and an empty list.
    """
    empty = {"customer_id": None, "name": None, "facts": []}
    phone = (phone or "").strip()
    if not phone:
        return empty
    customer = (
        db.query(Customer)
        .filter(Customer.organization_id == organization_id, Customer.phone == phone)
        .first()
    )
    if customer is None:
        return empty
    memories = (
        db.query(Memory)
        .filter(Memory.organization_id == organization_id, Memory.customer_id == customer.id)
        .order_by(Memory.created_at.desc(), Memory.id.desc())
        .limit(max_facts)
        .all()
    )
    return {"customer_id": customer.id, "name": customer.name, "facts": [m.content for m in memories]}


def _count_tool_invocations(db: Session, organization_id: str, call_id: str) -> int:
    """Tool invocations that actually ran for this call, from the gateway's audit log."""
    return int(
        db.query(func.count(ToolExecution.id))
        .filter(
            ToolExecution.organization_id == organization_id,
            ToolExecution.call_id == call_id,
            ToolExecution.status.in_(_BILLABLE_TOOL_STATUSES),
        )
        .scalar()
        or 0
    )


CHARS_PER_TOKEN = 4.0  # estimate used when the model provider reports no token usage


def billable_usage(usage: dict, tool_invocations: int | None = None) -> UsageAccumulator:
    """What the providers actually bill for, from the runtime's measured usage.

    * Streaming STT is billed on the audio streamed for the whole call (``stt_connected_seconds``),
      not only the seconds inside transcribed segments; the larger of the two is used.
    * Token counts arrive only when a model stream completes; interrupted or discarded replies report
      none, so prompt/reply characters (``llm_prompt_chars`` / ``llm_completion_chars``) are converted
      at four characters per token when the count is missing.
    """
    stt_seconds = max(float(usage.get("stt_seconds") or 0), float(usage.get("stt_connected_seconds") or 0))
    in_tokens = int(usage.get("llm_input_tokens") or 0)
    out_tokens = int(usage.get("llm_output_tokens") or 0)
    est_in = int(round(float(usage.get("llm_prompt_chars") or 0) / CHARS_PER_TOKEN))
    est_out = int(round(float(usage.get("llm_completion_chars") or 0) / CHARS_PER_TOKEN))
    return UsageAccumulator(
        stt_seconds=stt_seconds,
        tts_characters=int(usage.get("tts_characters") or 0),
        llm_input_tokens=max(in_tokens, est_in),
        llm_output_tokens=max(out_tokens, est_out),
        telephony_minutes=float(usage.get("telephony_minutes") or 0),
        infra_minutes=float(usage.get("infra_minutes") or 0),
        tool_invocations=int(tool_invocations if tool_invocations is not None else usage.get("tool_invocations") or 0),
    )


def cost_breakdown(db: Session, organization_id: str, usage: dict, call_id: str | None = None) -> dict:
    """Per-component INR cost for a call's measured usage, with the rates and quantities used."""
    tool_invocations = int(usage.get("tool_invocations") or 0)
    if tool_invocations <= 0 and call_id:
        tool_invocations = _count_tool_invocations(db, organization_id, call_id)
    pricing = load_pricing(db, organization_id)
    acc = billable_usage(usage, tool_invocations)
    state = acc.price(ProviderCostCalculator(pricing))
    minutes = acc.telephony_minutes or acc.infra_minutes
    return {
        "total_inr": state.total_estimated_cost,
        "per_minute_inr": state.cost_per_minute(minutes) if minutes else None,
        "components": state.as_dict(),
        "quantities": {
            "stt_seconds": round(acc.stt_seconds, 1), "tts_characters": acc.tts_characters,
            "llm_input_tokens": acc.llm_input_tokens, "llm_output_tokens": acc.llm_output_tokens,
            "telephony_minutes": round(acc.telephony_minutes, 3), "infra_minutes": round(acc.infra_minutes, 3),
            "tool_invocations": acc.tool_invocations,
        },
        "rates": pricing.to_dict(),
    }


def _derive_cost_from_usage(db: Session, organization_id: str, usage: dict, call_id: str | None = None) -> float:
    """Price measured usage into INR using the tenant's configured rates (ADR-0005).

    Cost is derived server-side from usage rather than trusted from the runtime,
    so it always reflects the currently configured provider rates. Tool invocations
    are metered from the gateway's own ``tool_executions`` log when the runtime did
    not count them, so the per-invocation rate is never silently skipped.
    """
    return cost_breakdown(db, organization_id, usage, call_id)["total_inr"]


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


def _resolve_goal(db: Session, event, call: Call, payload: dict) -> Goal | None:
    """The tenant's goal a ``goal.result`` refers to, by id or by name.

    ``goal_id`` must belong to this tenant. ``goal_name`` is resolved by
    (organization, agent, name) — the agent from the event, else the payload, else
    the call — and created on first use, but only for an agent this tenant owns.
    """
    goal_id = payload.get("goal_id")
    if goal_id:
        return (
            db.query(Goal)
            .filter(Goal.id == goal_id, Goal.organization_id == event.organization_id)
            .first()
        )
    name = str(payload.get("goal_name") or "").strip()[:100]
    agent_id = event.agent_id or payload.get("agent_id") or call.agent_id
    if not name or not agent_id:
        return None
    goal = (
        db.query(Goal)
        .filter(
            Goal.organization_id == event.organization_id,
            Goal.agent_id == agent_id,
            Goal.name == name,
        )
        .first()
    )
    if goal is not None:
        return goal
    agent = (
        db.query(Agent)
        .filter(Agent.id == agent_id, Agent.organization_id == event.organization_id)
        .first()
    )
    if agent is None:
        logger.warning("goal.result for unknown agent %s in org %s ignored", agent_id, event.organization_id)
        return None
    goal = Goal(
        organization_id=event.organization_id,
        agent_id=agent.id,
        name=name,
        description=payload.get("goal_description"),
    )
    db.add(goal)
    db.flush()
    return goal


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
        goal = _resolve_goal(db, event, call, payload)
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
        if call.ended_at is not None:
            # A repeated call.ended (e.g. a LiveKit room name reused for a later call)
            # must not re-close the call: the first ended_at / duration / cost / usage
            # record stand. The event row itself was appended above for the timeline.
            logger.info("duplicate call.ended for call %s ignored", call.id)
        else:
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
                call.cost_estimate = _derive_cost_from_usage(db, event.organization_id, usage, call.id)
            elif event.cost_estimate is not None:
                call.cost_estimate = event.cost_estimate
            # Meter the completed call for billing (R5): a UsageEvent is the single
            # source of truth for invoicing. Idempotent per call.
            db.flush()  # ensure duration_ms/cost_estimate are set before metering
            record_call_usage(db, call)

    db.commit()
    return call
