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
from app.knowledge.retrieve import is_knowledge_query, retrieve
from app.schemas import InternalKnowledgeSearch, InternalToolExecute, RuntimeEvent
from app.services.call_service import apply_event
from app.stores import make_replay_cache
from app.tools.gateway import ToolGateway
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


def _verify_signed(body: bytes, x_signature: str | None, x_timestamp: str | None) -> None:
    try:
        verify_webhook(
            secret=get_settings().internal_event_secret,
            body=body,
            signature=x_signature or "",
            timestamp=x_timestamp or "",
            seen_signature=_seen,
        )
    except WebhookVerificationError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err


@router.post("/tools/execute")
async def execute_tool(
    request: Request,
    x_signature: str | None = Header(default=None),
    x_timestamp: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    """Signed internal endpoint: the runtime asks the Tool Gateway to run a tool.

    The LLM never touches this — the runtime orchestrator does, over the signed
    channel. Authorization/schema/idempotency/audit/cost all happen in the
    gateway; organization_id is trusted only because the body is authenticated.
    """
    body = await request.body()
    _verify_signed(body, x_signature, x_timestamp)
    payload = InternalToolExecute.model_validate_json(body)
    set_tenant_context(db, payload.organization_id)
    result = ToolGateway(db).execute(
        organization_id=payload.organization_id,
        tool_name=payload.tool_name,
        arguments=payload.arguments,
        call_id=payload.call_id,
        idempotency_key=payload.idempotency_key,
        confirmed=payload.confirmed,
    )
    return {
        "status": result.status,
        "output": result.output,
        "latency_ms": result.latency_ms,
        "cost_estimate": result.cost_estimate,
        "error": result.error,
        "execution_id": result.execution_id,
        "idempotent_replay": result.idempotent_replay,
    }


@router.post("/knowledge/search")
async def internal_knowledge_search(
    request: Request,
    x_signature: str | None = Header(default=None),
    x_timestamp: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    """Signed internal endpoint: the runtime retrieves knowledge chunks for a turn.

    Relevance-gated and tenant/KB-scoped (organization_id trusted only because the
    body is authenticated). Returns the minimum top-k grounded chunks (ADR-0004).
    """
    body = await request.body()
    _verify_signed(body, x_signature, x_timestamp)
    payload = InternalKnowledgeSearch.model_validate_json(body)
    set_tenant_context(db, payload.organization_id)
    if not is_knowledge_query(payload.query):
        return {"chunks": []}
    hits = retrieve(
        db, organization_id=payload.organization_id, knowledge_base_id=payload.knowledge_base_id,
        query=payload.query, top_k=payload.top_k, use_cache=False,
    )
    return {"chunks": [{"content": h.content, "score": round(h.score, 4)} for h in hits]}
