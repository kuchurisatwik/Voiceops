"""Internal ingress for durable call events published by the realtime runtime.

Security: the request body is HMAC-signed by the runtime using a shared secret
(verified via app.webhooks). Only after verification is the payload trusted —
including its organization_id, which is then used to set the RLS tenant context.
This is the one place organization_id may come from the payload, and only
because the payload is cryptographically authenticated.
"""
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db, set_tenant_context
from app.schemas import RuntimeEvent
from app.services.call_service import apply_event
from app.stores import make_replay_cache
from app.webhooks import WebhookVerificationError, verify_webhook

router = APIRouter(prefix="/internal", tags=["internal"])

# Replay cache for event signatures. Backed by Redis in production (multi-instance)
# and in-process for a single instance / tests, selected by settings.redis_url.
_replay_cache = make_replay_cache(get_settings().redis_url)


def _seen(sig: str) -> bool:
    return _replay_cache.seen(sig)


@router.post("/events", status_code=status.HTTP_202_ACCEPTED)
async def ingest_event(
    request: Request,
    x_signature: str | None = Header(default=None),
    x_timestamp: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    body = await request.body()
    settings = get_settings()
    try:
        verify_webhook(
            secret=settings.internal_event_secret,
            body=body,
            signature=x_signature or "",
            timestamp=x_timestamp or "",
            seen_signature=_seen,
        )
    except WebhookVerificationError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err

    event = RuntimeEvent.model_validate_json(body)
    # Authenticated payload → trust its org and bind the RLS tenant context.
    set_tenant_context(db, event.organization_id)
    call = apply_event(db, event)
    return {"status": "accepted", "call_id": call.id, "call_status": call.status}
