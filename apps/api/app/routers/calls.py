"""Call monitoring endpoints — tenant-scoped, with recording access gated by RBAC.

All reads filter by principal.organization_id and return 404 (not 403) for
cross-tenant IDs. RLS is the database-level backstop.
"""
import json

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.config import get_settings
from app.db import get_db
from app.deps import Principal, get_principal, require_role
from app.models import Call, CallEvent, CallStatus, Memory, Recording, Transcript
from app.schemas import CallEventOut, CallOut, MemoryOut, RecordingUrlOut, TranscriptOut
from app.storage import LocalSignedUrlProvider

router = APIRouter(prefix="/v1/calls", tags=["calls"])

# Roles permitted to access recordings (least privilege: not viewer/analyst).
_RECORDING_ROLES = ("owner", "admin", "agent_manager")


def _get_owned_call(db: Session, principal: Principal, call_id: str) -> Call:
    call = (
        db.query(Call)
        .filter(Call.id == call_id, Call.organization_id == principal.organization_id)
        .first()
    )
    if call is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Call not found")
    return call


@router.get("", response_model=list[CallOut])
def list_calls(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
    limit: int = Query(default=50, le=200, ge=1),
) -> list[Call]:
    return (
        db.query(Call)
        .filter(Call.organization_id == principal.organization_id)
        .order_by(Call.created_at.desc())
        .limit(limit)
        .all()
    )


@router.get("/{call_id}", response_model=CallOut)
def get_call(
    call_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> CallOut:
    call = _get_owned_call(db, principal, call_id)
    out = CallOut.model_validate(call)
    code, reason = _failure_of(db, call)
    out.failure_code, out.failure_reason = code, reason
    return out


def _failure_of(db: Session, call: Call) -> tuple[str | None, str | None]:
    """Why this call failed, from the runtime's own account of it; (None, None) when it did not."""
    if (call.status or "") != CallStatus.FAILED.value:
        return None, None
    event = (
        db.query(CallEvent)
        .filter(CallEvent.call_id == call.id, CallEvent.event_type == "call.ended")
        .order_by(CallEvent.created_at.asc())
        .first()
    )
    if event is None:
        return None, None
    try:
        failure = (json.loads(event.payload_json or "{}") or {}).get("failure") or {}
    except ValueError:
        return None, None
    return failure.get("code"), failure.get("detail") or failure.get("message")


@router.get("/{call_id}/transcript", response_model=TranscriptOut)
def get_transcript(
    call_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Transcript:
    _get_owned_call(db, principal, call_id)  # ownership check
    transcript = db.query(Transcript).filter(Transcript.call_id == call_id).first()
    if transcript is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transcript not available")
    return transcript


@router.get("/{call_id}/events", response_model=list[CallEventOut])
def list_call_events(
    call_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
    limit: int = Query(default=500, le=2000, ge=1),
) -> list[CallEvent]:
    """The fine-grained lifecycle timeline for a call (stt.*, llm.*, tts.*, ...).

    Tenant-scoped: ownership is checked first, then events are read for the call
    in chronological order.
    """
    _get_owned_call(db, principal, call_id)  # ownership check (also RLS-protected)
    return (
        db.query(CallEvent)
        .filter(CallEvent.call_id == call_id)
        .order_by(CallEvent.created_at.asc(), CallEvent.id.asc())
        .limit(limit)
        .all()
    )


@router.get("/{call_id}/turns")
def call_turn_timing(
    call_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    """Turn-by-turn response timing for a call plus the runtime configuration it ran with."""
    from app.latency_metrics import call_turns
    _get_owned_call(db, principal, call_id)
    return call_turns(db, principal.organization_id, call_id)


@router.get("/{call_id}/cost")
def call_cost_breakdown(
    call_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    """Where a call's cost estimate comes from: component costs, billed quantities and the rates."""
    import json as _json

    from app.services.call_service import cost_breakdown

    call = _get_owned_call(db, principal, call_id)
    ended = (
        db.query(CallEvent)
        .filter(CallEvent.call_id == call_id, CallEvent.event_type == "call.ended")
        .order_by(CallEvent.created_at.asc(), CallEvent.id.asc())
        .first()
    )
    usage = {}
    if ended is not None:
        try:
            usage = (_json.loads(ended.payload_json or "{}") or {}).get("usage") or {}
        except (TypeError, ValueError):
            usage = {}
    if not usage:
        return {"call_id": call_id, "total_inr": call.cost_estimate, "per_minute_inr": None,
                "components": {}, "quantities": {}, "rates": {}, "note": "No usage was reported for this call."}
    return {"call_id": call_id, **cost_breakdown(db, principal.organization_id, usage, call_id)}


@router.get("/{call_id}/memories", response_model=list[MemoryOut])
def list_call_memories(
    call_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[Memory]:
    """Durable memories for the caller on this call (tenant-scoped)."""
    call = _get_owned_call(db, principal, call_id)
    if call.customer_id is None:
        return []
    return (
        db.query(Memory)
        .filter(
            Memory.organization_id == principal.organization_id,
            Memory.customer_id == call.customer_id,
        )
        .order_by(Memory.created_at.desc())
        .all()
    )


@router.get("/{call_id}/recording", response_model=RecordingUrlOut)
def get_recording_url(
    call_id: str,
    principal: Principal = Depends(require_role(*_RECORDING_ROLES)),
    db: Session = Depends(get_db),
) -> RecordingUrlOut:
    """Mint a short-TTL signed URL for the recording, after RBAC + ownership.

    Every issuance is audited (who accessed which recording)."""
    _get_owned_call(db, principal, call_id)  # ownership check (also RLS-protected)
    recording = db.query(Recording).filter(Recording.call_id == call_id).first()
    if recording is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recording not available")

    settings = get_settings()
    provider = LocalSignedUrlProvider(settings.recording_url_secret, settings.public_base_url)
    ttl = 300
    url = provider.signed_download_url(recording.storage_key, ttl_seconds=ttl)

    record_audit(
        db, action="recording.access", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="recording", resource_id=recording.id,
    )
    return RecordingUrlOut(recording_id=recording.id, url=url, expires_in_seconds=ttl)


@router.post("/{call_id}/terminate", response_model=CallOut)
def terminate_call(
    call_id: str,
    principal: Principal = Depends(require_role("owner", "admin", "agent_manager")),
    db: Session = Depends(get_db),
) -> Call:
    call = _get_owned_call(db, principal, call_id)
    call.status = "completed"
    call.outcome = call.outcome or "terminated_by_operator"
    db.commit()
    record_audit(
        db, action="call.terminate", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="call", resource_id=call.id,
    )
    return call
