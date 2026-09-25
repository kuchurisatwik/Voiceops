"""Internal ingress for durable call events published by the realtime runtime.

Security: the request body is HMAC-signed by the runtime using a shared secret
(verified via app.webhooks). Only after verification is the payload trusted —
including its organization_id, which is then used to set the RLS tenant context.
This is the one place organization_id may come from the payload, and only
because the payload is cryptographically authenticated.

Signed bodies may carry extra fields the control plane does not model (the runtime
adds a ``nonce`` so identical payloads still produce distinct signatures); the
request models ignore unknown fields, so those never cause a 422.

Blocking work (the Tool Gateway, knowledge retrieval, customer lookup) runs in a
worker thread via ``asyncio.to_thread`` so a slow handler or embedding model never
stalls the event loop that serves every other call.
"""
import asyncio

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.agent_config import (
    filter_enabled_tool_names,
    parse_version_config,
    resolve_live_version,
)
from app.agent_context import derived_workflow_context, with_derived_context
from app.config import get_settings
from app.db import get_db, set_tenant_context
from app.knowledge.retrieve import is_knowledge_query, retrieve
from app.models import Agent, Organization, PhoneNumber, PhoneNumberStatus
from app.schemas import (
    InternalAgentConfig,
    InternalCustomerLookup,
    InternalKnowledgeSearch,
    InternalNumberLookup,
    InternalToolExecute,
    RuntimeEvent,
)
from app.services.call_service import apply_event, lookup_customer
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
    call = await asyncio.to_thread(apply_event, db, event)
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
    channel. Authorization/schema/idempotency/timeout/audit/cost all happen in the
    gateway; organization_id is trusted only because the body is authenticated.
    The gateway (DB work + the handler) runs off the event loop.
    """
    body = await request.body()
    _verify_signed(body, x_signature, x_timestamp)
    payload = InternalToolExecute.model_validate_json(body)
    set_tenant_context(db, payload.organization_id)
    gateway = ToolGateway(db)
    result = await asyncio.to_thread(
        gateway.execute,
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
    Repeated questions are served from the retrieval cache, which is keyed by
    organization + knowledge base + top_k + normalised query (never across tenants)
    and invalidated whenever a document in the knowledge base changes.
    """
    body = await request.body()
    _verify_signed(body, x_signature, x_timestamp)
    payload = InternalKnowledgeSearch.model_validate_json(body)
    set_tenant_context(db, payload.organization_id)
    if not is_knowledge_query(payload.query):
        return {"chunks": []}
    hits = await asyncio.to_thread(
        retrieve,
        db, organization_id=payload.organization_id, knowledge_base_id=payload.knowledge_base_id,
        query=payload.query, top_k=payload.top_k, use_cache=True, whole_rules=True,
    )
    return {"chunks": [{"content": h.content, "score": round(h.score, 4)} for h in hits]}


@router.post("/phone-numbers/lookup")
async def internal_number_lookup(
    request: Request,
    x_signature: str | None = Header(default=None),
    x_timestamp: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    """Which tenant and agent answer calls to this number.

    An inbound call arrives knowing only the number that was dialled, so this is looked up across
    tenants — the signed internal channel is the boundary here, not a tenant scope. Only a number
    that is in service and has an agent behind it resolves; a released number, an unassigned one,
    or a number two tenants both hold (which the model allows) returns nothing, so the worker
    falls back to its configured default rather than guessing whose caller this is.
    """
    body = await request.body()
    _verify_signed(body, x_signature, x_timestamp)
    payload = InternalNumberLookup.model_validate_json(body)
    digits = "".join(ch for ch in payload.number if ch.isdigit())[-10:]
    if not digits:
        return {"found": False}

    def _resolve() -> dict:
        rows = [
            row for row in db.query(PhoneNumber).filter(PhoneNumber.agent_id.isnot(None)).all()
            if "".join(ch for ch in (row.number or "") if ch.isdigit())[-10:] == digits
            and row.status != PhoneNumberStatus.RELEASED.value
        ]
        if len(rows) != 1:
            return {"found": False, "reason": "ambiguous" if rows else "not_found"}
        number = rows[0]
        agent = (
            db.query(Agent)
            .filter(Agent.id == number.agent_id, Agent.organization_id == number.organization_id)
            .first()
        )
        if agent is None:
            return {"found": False, "reason": "agent_missing"}
        config = parse_version_config(resolve_live_version(db, agent))
        return {
            "found": True,
            "organization_id": number.organization_id,
            "agent_id": agent.id,
            "agent_status": agent.status,
            "knowledge_base_id": config.get("knowledge_base_id") or "",
        }

    return await asyncio.to_thread(_resolve)


@router.post("/customers/lookup")
async def internal_customer_lookup(
    request: Request,
    x_signature: str | None = Header(default=None),
    x_timestamp: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    """Signed internal endpoint: recognise a caller by phone before the first turn.

    Request ``{"organization_id", "phone"}`` → ``{"customer_id", "name", "facts": [...]}``
    where ``facts`` are the caller's most recent durable memories (newest first, at
    most five). An unknown caller yields ``{"customer_id": null, "name": null,
    "facts": []}``. Tenant-scoped: another tenant's customer is "unknown".
    """
    body = await request.body()
    _verify_signed(body, x_signature, x_timestamp)
    payload = InternalCustomerLookup.model_validate_json(body)
    set_tenant_context(db, payload.organization_id)
    return await asyncio.to_thread(lookup_customer, db, payload.organization_id, payload.phone)


@router.post("/agents/runtime-config")
async def internal_agent_runtime_config(
    request: Request,
    x_signature: str | None = Header(default=None),
    x_timestamp: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    """Signed internal endpoint: the runtime fetches an agent's live config.

    Returns the resolved prompt/voice/model settings, the agent's tool + knowledge
    selection and its workflow (organization_id trusted only because the body is
    authenticated). ``tool_names`` is filtered to tools that are currently enabled
    for the org, so a disabled/deleted tool never reaches the runtime. ``workflow``
    is always present (null when unset). A missing agent or version yields an empty
    config rather than a 500.
    """
    body = await request.body()
    _verify_signed(body, x_signature, x_timestamp)
    payload = InternalAgentConfig.model_validate_json(body)
    set_tenant_context(db, payload.organization_id)

    agent = (
        db.query(Agent)
        .filter(Agent.id == payload.agent_id, Agent.organization_id == payload.organization_id)
        .first()
    )
    if agent is None:
        return {
            "agent_id": payload.agent_id,
            "prompt": None,
            "voice_settings": {},
            "model_settings": {},
            "tool_names": [],
            "knowledge_base_id": None,
            "workflow": None,
        }

    config = parse_version_config(resolve_live_version(db, agent))
    org = db.get(Organization, agent.organization_id)
    business_name = (org.name if org is not None else "") or ""
    # An agent built in the console never had a service catalogue or a business profile derived for
    # it - only agents built from the demo form did - so the same question behaved differently
    # depending on how the agent was made. Derive here, where every agent passes, and let anything
    # stored explicitly win.
    workflow = with_derived_context(
        config["workflow"],
        derived_workflow_context(db, agent.organization_id, config["knowledge_base_id"], business_name),
    )
    return {
        "agent_id": agent.id,
        # The business the receptionist speaks for: the opening line and the model's profile use it.
        "business_name": business_name,
        "prompt": config["prompt"],
        "voice_settings": config["voice_settings"],
        "model_settings": config["model_settings"],
        "tool_names": filter_enabled_tool_names(
            db, payload.organization_id, config["tool_names"]
        ),
        "knowledge_base_id": config["knowledge_base_id"],
        "workflow": workflow,
    }
