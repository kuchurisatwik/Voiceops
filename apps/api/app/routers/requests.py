"""What callers asked for: orders, tickets, leads and callbacks the ``record`` tool kept.

A job whose action tool is a ``record`` tool writes here instead of calling the tenant's system,
so an agent can do real work on day one. These endpoints are the tenant's inbox for that: list
what came in, open one, mark it done.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.db import get_db
from app.deps import Principal, get_principal, require_role
from app.models import CustomerRequest, RequestStatus

router = APIRouter(prefix="/v1/requests", tags=["requests"])


def _out(row: CustomerRequest) -> dict:
    try:
        details = json.loads(row.details_json or "{}")
    except (TypeError, ValueError):
        details = {}
    return {
        "id": row.id,
        "reference": row.reference,
        "kind": row.kind,
        "summary": row.summary,
        "contact": row.contact,
        "details": details if isinstance(details, dict) else {},
        "status": row.status,
        "call_id": row.call_id,
        "created_at": row.created_at,
    }


@router.get("")
def list_requests(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(new|done)$"),
    kind: str | None = Query(default=None, max_length=40),
    call_id: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[dict]:
    """Newest first, tenant-scoped. Filter by status, kind, or the call it came from."""
    q = db.query(CustomerRequest).filter(CustomerRequest.organization_id == principal.organization_id)
    if status_filter:
        q = q.filter(CustomerRequest.status == status_filter)
    if kind:
        q = q.filter(CustomerRequest.kind == kind)
    if call_id:
        q = q.filter(CustomerRequest.call_id == call_id)
    rows = q.order_by(CustomerRequest.created_at.desc(), CustomerRequest.id.desc()).limit(limit).all()
    return [_out(r) for r in rows]


@router.patch("/{request_id}")
def update_request(
    request_id: str,
    body: dict,
    principal: Principal = Depends(require_role("owner", "admin", "agent_manager", "analyst")),
    db: Session = Depends(get_db),
) -> dict:
    """Mark one request done (or put it back to new). Nothing else about it is editable."""
    row = (
        db.query(CustomerRequest)
        .filter(CustomerRequest.id == request_id,
                CustomerRequest.organization_id == principal.organization_id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Request not found")
    wanted = str(body.get("status") or "").strip()
    if wanted not in (RequestStatus.NEW.value, RequestStatus.DONE.value):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="status must be new or done")
    row.status = wanted
    db.flush()
    record_audit(db, action="request.status", outcome="success", organization_id=principal.organization_id,
                 actor_id=principal.user_id, resource_type="request", resource_id=row.id, metadata={"status": wanted})
    db.commit()
    db.refresh(row)
    return _out(row)
