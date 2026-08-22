"""Goal + outcome endpoints — per-agent objectives and per-call results.

Tenant-scoped and RBAC-gated. Goal results are written by the runtime via the
signed ``goal.result`` event (see call_service); this router defines goals and
reads their outcomes.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.db import get_db
from app.deps import Principal, get_principal, require_role
from app.models import Agent, Goal, GoalResult
from app.schemas import GoalCreate, GoalOut, GoalResultOut

router = APIRouter(prefix="/v1", tags=["goals"])


@router.post("/goals", response_model=GoalOut, status_code=status.HTTP_201_CREATED)
def create_goal(
    payload: GoalCreate,
    principal: Principal = Depends(require_role("owner", "admin", "agent_manager")),
    db: Session = Depends(get_db),
) -> Goal:
    # The agent must belong to the caller's tenant.
    agent = (
        db.query(Agent)
        .filter(Agent.id == payload.agent_id, Agent.organization_id == principal.organization_id)
        .first()
    )
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    goal = Goal(
        organization_id=principal.organization_id,  # from token, not client
        agent_id=agent.id,
        name=payload.name,
        description=payload.description,
    )
    db.add(goal)
    db.commit()
    db.refresh(goal)
    record_audit(
        db, action="goal.create", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="goal", resource_id=goal.id,
    )
    return goal


@router.get("/goals", response_model=list[GoalOut])
def list_goals(
    agent_id: str | None = Query(default=None),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[Goal]:
    query = db.query(Goal).filter(Goal.organization_id == principal.organization_id)
    if agent_id is not None:
        query = query.filter(Goal.agent_id == agent_id)
    return query.order_by(Goal.created_at.desc()).all()


@router.get("/calls/{call_id}/goals", response_model=list[GoalResultOut])
def list_call_goal_results(
    call_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[GoalResult]:
    return (
        db.query(GoalResult)
        .filter(GoalResult.organization_id == principal.organization_id, GoalResult.call_id == call_id)
        .order_by(GoalResult.created_at.asc())
        .all()
    )
