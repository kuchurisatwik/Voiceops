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

from app.config import get_settings
from app.models import Call, CallEvent, CallStatus, Recording, Transcript
from app.storage import build_object_key


def _now() -> datetime:
    return datetime.now(UTC)


def _get_or_create_call(db: Session, event) -> Call:
    call = db.query(Call).filter(Call.id == event.call_id).first()
    if call is None:
        call = Call(
            id=event.call_id,
            organization_id=event.organization_id,
            agent_id=event.agent_id,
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
            event_type=event.event_type,
            payload_json=json.dumps(payload) if payload else None,
            latency_ms=event.latency_ms,
            cost_estimate=event.cost_estimate,
        )
    )

    et = event.event_type
    if et == "call.disclosure_played":
        call.disclosure_played = True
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
        if event.cost_estimate is not None:
            call.cost_estimate = event.cost_estimate

    db.commit()
    return call
