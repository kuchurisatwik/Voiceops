"""Agent endpoints — all strictly tenant-scoped.

Every query filters by ``principal.organization_id``. Fetching an agent that
belongs to another tenant returns 404 (no existence leak), per the API spec.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.db import get_db
from app.deps import Principal, get_principal, require_role
from app.models import Agent, AgentStatus, AgentVersion, PhoneNumber, PhoneNumberStatus
from app.schemas import (
    AgentCreate,
    AgentDeployRequest,
    AgentDeployResponse,
    AgentOut,
    AgentUpdate,
    AgentVersionOut,
)

router = APIRouter(prefix="/v1/agents", tags=["agents"])


@router.post("", response_model=AgentOut, status_code=status.HTTP_201_CREATED)
def create_agent(
    payload: AgentCreate,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Agent:
    agent = Agent(
        organization_id=principal.organization_id,  # from token, not client
        name=payload.name,
        description=payload.description,
        status=AgentStatus.DRAFT.value,
        created_by=principal.user_id,
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    record_audit(
        db, action="agent.create", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="agent", resource_id=agent.id,
    )
    return agent


@router.get("", response_model=list[AgentOut])
def list_agents(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[Agent]:
    return (
        db.query(Agent)
        .filter(Agent.organization_id == principal.organization_id)
        .order_by(Agent.created_at.desc())
        .all()
    )


def _get_owned_agent(db: Session, principal: Principal, agent_id: str) -> Agent:
    agent = (
        db.query(Agent)
        .filter(Agent.id == agent_id, Agent.organization_id == principal.organization_id)
        .first()
    )
    if agent is None:
        # 404 (not 403) so we never reveal that the resource exists in another tenant.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
    return agent


@router.get("/{agent_id}", response_model=AgentOut)
def get_agent(
    agent_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Agent:
    return _get_owned_agent(db, principal, agent_id)


@router.patch("/{agent_id}", response_model=AgentOut)
def update_agent(
    agent_id: str,
    payload: AgentUpdate,
    principal: Principal = Depends(require_role("owner", "admin", "agent_manager")),
    db: Session = Depends(get_db),
) -> Agent:
    """Edit an agent's name/purpose or pause/resume it (RBAC-gated, audited)."""
    agent = _get_owned_agent(db, principal, agent_id)
    if payload.name is not None:
        agent.name = payload.name
    if payload.description is not None:
        agent.description = payload.description
    if payload.status is not None:
        agent.status = payload.status
    db.commit()
    db.refresh(agent)
    record_audit(
        db, action="agent.update", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="agent", resource_id=agent.id,
        metadata={k: v for k, v in payload.model_dump().items() if v is not None},
    )
    return agent


@router.post("/{agent_id}/versions", response_model=AgentVersionOut, status_code=status.HTTP_201_CREATED)
def create_agent_version(
    agent_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> AgentVersion:
    agent = _get_owned_agent(db, principal, agent_id)
    next_version = (
        db.query(func.coalesce(func.max(AgentVersion.version), 0))
        .filter(AgentVersion.agent_id == agent.id)
        .scalar()
        + 1
    )
    version = AgentVersion(
        agent_id=agent.id,
        organization_id=principal.organization_id,
        version=next_version,
        created_by=principal.user_id,
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    return version


@router.post("/{agent_id}/deploy", response_model=AgentDeployResponse)
def deploy_agent(
    agent_id: str,
    payload: AgentDeployRequest,
    principal: Principal = Depends(require_role("owner", "admin", "agent_manager")),
    db: Session = Depends(get_db),
) -> AgentDeployResponse:
    """Deploy an agent: snapshot an immutable version, bind a phone number, activate.

    The deployed version is immutable; changes create a new version (rollback-safe).
    """
    agent = _get_owned_agent(db, principal, agent_id)
    number = (
        db.query(PhoneNumber)
        .filter(
            PhoneNumber.id == payload.phone_number_id,
            PhoneNumber.organization_id == principal.organization_id,
        )
        .first()
    )
    if number is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Phone number not found")

    next_version = (
        db.query(func.coalesce(func.max(AgentVersion.version), 0))
        .filter(AgentVersion.agent_id == agent.id)
        .scalar()
        + 1
    )
    version = AgentVersion(
        agent_id=agent.id,
        organization_id=principal.organization_id,
        version=next_version,
        created_by=principal.user_id,
    )
    db.add(version)
    db.flush()

    agent.current_version_id = version.id
    agent.status = AgentStatus.ACTIVE.value
    number.agent_id = agent.id
    number.status = PhoneNumberStatus.ASSIGNED.value
    db.commit()

    record_audit(
        db, action="agent.deploy", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="agent", resource_id=agent.id,
        metadata={"version": next_version, "phone_number_id": number.id},
    )
    return AgentDeployResponse(
        agent_id=agent.id, version=next_version, status=agent.status, phone_number_id=number.id
    )
