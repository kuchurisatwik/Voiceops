"""Audit log read endpoint - the workspace's own activity trail.

Tenant-scoped to the caller's organization and role-gated per the access-control
matrix (owners and admins in full; agent managers and analysts read; viewers none).
Rows are appended by ``app.audit`` and never modified, so this endpoint is read-only.
"""
import json
import re

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import Principal, require_min_role
from app.models import AuditLog, User
from app.schemas import AuditEntryOut

router = APIRouter(prefix="/v1/audit", tags=["audit"])

_ACTION_PREFIX = re.compile(r"^[a-z][a-z0-9_.]{0,63}$")


@router.get("", response_model=list[AuditEntryOut])
def list_audit(
    principal: Principal = Depends(require_min_role("analyst")),
    db: Session = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=500),
    action: str | None = Query(default=None, max_length=64, description="Action prefix, e.g. member."),
) -> list[AuditEntryOut]:
    if action and not _ACTION_PREFIX.match(action):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid action filter")
    q = (
        db.query(AuditLog, User.email)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .filter(AuditLog.organization_id == principal.organization_id)
    )
    if action:
        q = q.filter(AuditLog.action.startswith(action))
    rows = q.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit).all()
    out = []
    for entry, email in rows:
        metadata = None
        if entry.metadata_json:
            try:
                metadata = json.loads(entry.metadata_json)
            except ValueError:
                metadata = None
        out.append(
            AuditEntryOut(
                id=entry.id,
                actor_id=entry.actor_id,
                actor_email=email,
                action=entry.action,
                resource_type=entry.resource_type,
                resource_id=entry.resource_id,
                outcome=entry.outcome,
                source_ip=entry.source_ip,
                metadata=metadata,
                created_at=entry.created_at,
            )
        )
    return out
