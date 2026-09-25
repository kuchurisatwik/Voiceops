"""Public instant-demo endpoints (instant-demo-call-setup, §1).

This is the platform's first **unauthenticated, resource-creating** surface, so it is
deliberately narrow:

* the tenant is always created server-side - the guest only ever holds an opaque
  ``demo_session_id`` and can never name an ``organization_id`` (mirrors ``deps.py``);
* every create attempt is rate-limited per IP (and per contact email) and audited with
  its outcome and source IP; oversized bodies are cut off by the 1 MiB middleware cap;
* browser calls are minted only for a ready, unexpired session and are scoped to one room.
"""
from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.config import get_settings
from app.db import get_db
from app.livekit_dispatch import (
    DemoCallDispatcher,
    LiveKitDispatchError,
    LiveKitNotConfigured,
    dispatcher_from_settings,
    livekit_configured,
)
from app.models import Call, CallEvent, CallStatus, DemoSession, DemoSessionStatus, Role
from app.ratelimit import client_ip, enforce_demo_call_limit, enforce_demo_create_limit
from app.schemas import (
    DemoCallTokenOut,
    DemoClaimRequest,
    DemoConsoleEnv,
    DemoCreateRequest,
    DemoDocumentOut,
    DemoLastCallOut,
    DemoSessionOut,
    TokenResponse,
)
from app.security import create_access_token
from app.services.demo_service import (
    DemoClaimError,
    DemoValidationError,
    claim_demo,
    documents_for,
    provision_demo,
    purge_session,
    session_status,
    validate_demo_input,
)

logger = logging.getLogger(__name__)

# Mirrors the runtime's caller-facing wording (voiceops_runtime.failures), used when a call is
# marked failed but carries no reason - an older worker, or a crash before the reason was known.
UNAVAILABLE_MESSAGE = "The voice service is temporarily unavailable. Please try again in a few minutes."

router = APIRouter(prefix="/v1/demos", tags=["demo"])


def get_dispatcher() -> DemoCallDispatcher:
    """Seam for tests (monkeypatched with a fake); raises LiveKitNotConfigured otherwise."""
    return dispatcher_from_settings(get_settings())


def _get_session(db: Session, demo_session_id: str) -> DemoSession:
    session = db.get(DemoSession, demo_session_id)
    if session is None:
        # 404 for unknown ids and for anything that is not ours: no existence leak (Req 8.2).
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Demo not found")
    return session


def _utc(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=UTC) if dt is not None and dt.tzinfo is None else dt


def _to_out(db: Session, session: DemoSession, now: datetime) -> DemoSessionOut:
    settings = get_settings()
    docs = documents_for(db, session)
    console_env = None
    if session.organization_id:
        console_env = DemoConsoleEnv(
            VOICEOPS_DEFAULT_ORG=session.organization_id,
            VOICEOPS_DEFAULT_AGENT=session.agent_id,
            VOICEOPS_KB_ID=session.knowledge_base_id,
        )
    return DemoSessionOut(
        demo_session_id=session.id,
        business_name=session.business_name,
        status=session_status(session, now),
        expires_at=_utc(session.expires_at),
        created_at=_utc(session.created_at),
        failure_reason=session.failure_reason,
        documents=[
            DemoDocumentOut(
                category=d.category or "general",
                title=d.title,
                status=d.status,
                chunk_count=d.chunk_count,
                error=d.error,
            )
            for d in docs
        ],
        max_call_seconds=settings.demo_max_call_seconds,
        call_available=livekit_configured(settings),
        console_env=console_env,
    )


@router.post("", response_model=DemoSessionOut, status_code=status.HTTP_201_CREATED)
def create_demo(
    payload: DemoCreateRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> DemoSessionOut:
    """Create a demo agent + knowledge base from the form. Public: no bearer token."""
    settings = get_settings()
    ip = client_ip(request)
    if not settings.demo_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Demo is not enabled")

    try:
        inp = validate_demo_input(payload.model_dump())
    except DemoValidationError as err:
        record_audit(db, action="demo.create", outcome="failure", source_ip=ip, metadata={"reason": err.code})
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=err.message) from err

    try:
        enforce_demo_create_limit(request, inp.contact_email)
    except HTTPException:
        record_audit(db, action="demo.create", outcome="denied", source_ip=ip, metadata={"reason": "rate_limited"})
        raise

    try:
        session = provision_demo(db, inp, source_ip=ip, ttl_hours=settings.demo_ttl_hours)
    except Exception as err:  # noqa: BLE001 - never leak internals to an anonymous caller
        logger.exception("demo provisioning failed")
        record_audit(db, action="demo.create", outcome="failure", source_ip=ip,
                     metadata={"reason": "provisioning_error"})
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="We could not create the demo right now. Please try again in a moment.",
        ) from err

    ready = session.status == DemoSessionStatus.READY.value
    record_audit(
        db,
        action="demo.create",
        outcome="success" if ready else "failure",
        organization_id=session.organization_id,
        resource_type="demo_session",
        resource_id=session.id,
        source_ip=ip,
        metadata={"status": session.status, "categories": list(inp.categories.keys())},
    )
    if not ready:
        response.status_code = status.HTTP_200_OK  # created, but not usable (Req 4.5 / 11.2)
    return _to_out(db, session, datetime.now(UTC))


@router.get("/{demo_session_id}", response_model=DemoSessionOut)
def get_demo(demo_session_id: str, db: Session = Depends(get_db)) -> DemoSessionOut:
    session = _get_session(db, demo_session_id)
    return _to_out(db, session, datetime.now(UTC))


@router.get("/{demo_session_id}/last-call", response_model=DemoLastCallOut)
def get_demo_last_call(demo_session_id: str, db: Session = Depends(get_db)) -> DemoLastCallOut:
    """How the guest's most recent call ended.

    The browser only ever sees "the room closed", which looks the same whether the agent said
    goodbye or a provider refused us mid-sentence. The page asks this so it can tell the guest
    the service is unavailable instead of thanking them for a call they heard nothing on.
    """
    session = _get_session(db, demo_session_id)
    if not session.organization_id:
        return DemoLastCallOut(status="none")
    call = (
        db.query(Call)
        .filter(Call.organization_id == session.organization_id)
        .order_by(Call.created_at.desc(), Call.id.desc())
        .first()
    )
    if call is None:
        return DemoLastCallOut(status="none")
    if call.status != CallStatus.FAILED.value:
        return DemoLastCallOut(status=call.status or "none")

    failure = {}
    event = (
        db.query(CallEvent)
        .filter(CallEvent.call_id == call.id, CallEvent.event_type == "call.ended")
        .order_by(CallEvent.created_at.asc())
        .first()
    )
    if event is not None:
        try:
            failure = (json.loads(event.payload_json or "{}") or {}).get("failure") or {}
        except ValueError:
            failure = {}
    return DemoLastCallOut(
        status="failed",
        code=failure.get("code") or "voice_service_error",
        # The runtime writes a caller-safe sentence; never fall through to the raw provider text.
        message=failure.get("message") or UNAVAILABLE_MESSAGE,
    )


@router.post("/{demo_session_id}/call-token", response_model=DemoCallTokenOut)
def start_demo_call(demo_session_id: str, request: Request, db: Session = Depends(get_db)) -> DemoCallTokenOut:
    """Mint a room-scoped LiveKit token that dispatches the demo agent when the guest joins."""
    session = _get_session(db, demo_session_id)
    now = datetime.now(UTC)
    current = session_status(session, now)
    if current == DemoSessionStatus.EXPIRED.value:
        raise HTTPException(status_code=status.HTTP_410_GONE,
                            detail="This demo has expired. Create a new one to try again.")
    # A claimed demo is the owner's workspace now; its page stays the place to make test calls.
    if current not in (DemoSessionStatus.READY.value, DemoSessionStatus.CLAIMED.value):
        reason = f"Demo is not ready to call (status: {current})"
        if session.failure_reason:
            reason += f": {session.failure_reason}"
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=reason)

    enforce_demo_call_limit(request)
    try:
        dispatcher = get_dispatcher()
    except LiveKitNotConfigured as err:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Browser calls are not enabled on this server. Use console mode to talk to your demo agent.",
        ) from err
    try:
        grant = dispatcher.start_demo_call(
            organization_id=session.organization_id,
            agent_id=session.agent_id,
            knowledge_base_id=session.knowledge_base_id,
            demo_session_id=session.id,
        )
    except (LiveKitDispatchError, Exception) as err:  # noqa: BLE001 - transient upstream failure
        logger.exception("demo call grant failed for session %s", session.id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="We could not start the call right now. Please try again.",
        ) from err

    record_audit(
        db, action="demo.call_token", outcome="success",
        organization_id=session.organization_id, resource_type="demo_session", resource_id=session.id,
        source_ip=client_ip(request), metadata={"room": grant.room},
    )
    return DemoCallTokenOut(
        ws_url=grant.ws_url,
        token=grant.token,
        room=grant.room,
        expires_in_seconds=grant.expires_in_seconds,
        max_call_seconds=grant.max_call_seconds,
    )


@router.post("/{demo_session_id}/claim", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def claim(
    demo_session_id: str,
    payload: DemoClaimRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Keep the demo: register an owner account on the demo's organization and cancel expiry."""
    session = _get_session(db, demo_session_id)
    now = datetime.now(UTC)
    current = session_status(session, now)
    if current != DemoSessionStatus.READY.value:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"Only a ready demo can be kept (status: {current})")
    try:
        user, org = claim_demo(db, session, email=payload.email, password=payload.password)
    except DemoClaimError as err:
        record_audit(db, action="demo.claim", outcome="failure", source_ip=client_ip(request),
                     resource_type="demo_session", resource_id=session.id, metadata={"reason": err.code})
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=err.message) from err
    record_audit(
        db, action="demo.claim", outcome="success", organization_id=org.id, actor_id=user.id,
        resource_type="demo_session", resource_id=session.id, source_ip=client_ip(request),
    )
    token = create_access_token(user_id=user.id, organization_id=org.id, role=Role.OWNER.value)
    return TokenResponse(access_token=token, organization_id=org.id)


@router.delete("/{demo_session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_demo(demo_session_id: str, request: Request, db: Session = Depends(get_db)) -> None:
    """Guest-requested deletion: purge the demo's agent, knowledge, calls and organization (Req 10.3)."""
    session = _get_session(db, demo_session_id)
    if session.status == DemoSessionStatus.CLAIMED.value:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This demo was kept as a workspace; delete it from Settings.")
    org_id = session.organization_id
    purge_session(db, session, DemoSessionStatus.DELETED.value)
    record_audit(
        db, action="demo.delete", outcome="success", organization_id=org_id,
        resource_type="demo_session", resource_id=session.id, source_ip=client_ip(request),
    )
