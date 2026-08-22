"""Tool registry endpoints — tenant-scoped, RBAC-gated.

Manage the tenant's tool definitions and run a gateway-validated dry-run
(`/tools/{id}/test`). Real per-turn execution during a call is driven by the
runtime through the Tool Gateway; this router is the management + test surface.
"""
import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.db import get_db
from app.deps import Principal, get_principal, require_role
from app.models import ToolDefinition
from app.schemas import ToolCreate, ToolExecutionOut, ToolOut, ToolTestRequest
from app.tools.gateway import ToolGateway

router = APIRouter(prefix="/v1/tools", tags=["tools"])


def _get_owned_tool(db: Session, principal: Principal, tool_id: str) -> ToolDefinition:
    tool = (
        db.query(ToolDefinition)
        .filter(ToolDefinition.id == tool_id, ToolDefinition.organization_id == principal.organization_id)
        .first()
    )
    if tool is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tool not found")
    return tool


@router.get("", response_model=list[ToolOut])
def list_tools(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[ToolDefinition]:
    return (
        db.query(ToolDefinition)
        .filter(ToolDefinition.organization_id == principal.organization_id)
        .order_by(ToolDefinition.created_at.desc())
        .all()
    )


@router.post("", response_model=ToolOut, status_code=status.HTTP_201_CREATED)
def create_tool(
    payload: ToolCreate,
    principal: Principal = Depends(require_role("owner", "admin", "agent_manager")),
    db: Session = Depends(get_db),
) -> ToolDefinition:
    existing = (
        db.query(ToolDefinition)
        .filter(
            ToolDefinition.organization_id == principal.organization_id,
            ToolDefinition.name == payload.name,
        )
        .first()
    )
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A tool with this name already exists")

    tool = ToolDefinition(
        organization_id=principal.organization_id,  # from token, not client
        name=payload.name,
        kind=payload.kind,
        description=payload.description,
        input_schema_json=json.dumps(payload.input_schema) if payload.input_schema else None,
        output_schema_json=json.dumps(payload.output_schema) if payload.output_schema else None,
        high_risk=payload.high_risk,
        timeout_ms=payload.timeout_ms,
        cost_inr=payload.cost_inr,
        config_json=json.dumps(payload.config) if payload.config else None,
    )
    db.add(tool)
    db.commit()
    db.refresh(tool)
    record_audit(
        db, action="tool.create", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="tool", resource_id=tool.id,
    )
    return tool


@router.post("/{tool_id}/test", response_model=ToolExecutionOut)
def test_tool(
    tool_id: str,
    payload: ToolTestRequest,
    principal: Principal = Depends(require_role("owner", "admin", "agent_manager")),
    db: Session = Depends(get_db),
) -> ToolExecutionOut:
    """Dry-run a tool through the Tool Gateway (full validation + audit)."""
    tool = _get_owned_tool(db, principal, tool_id)
    gateway = ToolGateway(db)
    result = gateway.execute(
        organization_id=principal.organization_id,
        tool_name=tool.name,
        arguments=payload.arguments,
        idempotency_key=payload.idempotency_key,
        confirmed=payload.confirmed,
    )
    return ToolExecutionOut(
        status=result.status,
        output=result.output,
        latency_ms=result.latency_ms,
        cost_estimate=result.cost_estimate,
        error=result.error,
        execution_id=result.execution_id,
        idempotent_replay=result.idempotent_replay,
    )
