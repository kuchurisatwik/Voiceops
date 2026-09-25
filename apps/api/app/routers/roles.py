"""Role templates: the ready-made jobs the console offers when configuring an agent."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import Principal, get_principal
from app.role_templates import list_packs, list_templates, next_step_for, suggest_pack

router = APIRouter(prefix="/v1", tags=["roles"])


@router.get("/role-templates")
def role_templates(principal: Principal = Depends(get_principal)) -> list[dict]:
    """The library of goals an agent can be given, with the tool each one calls.

    Read-only and the same for every tenant; the principal is required so the library is not
    public. The console writes a chosen template into the agent's ``workflow`` config.
    """
    return list_templates()


@router.get("/role-packs")
def role_packs(principal: Principal = Depends(get_principal)) -> list[dict]:
    """Business types the console offers as a one-click setup, each naming the jobs it installs and
    what the receptionist offers after an answer (``next_step``: an appointment, or a call back)."""
    return [{**pack, "next_step": next_step_for(pack.get("key"))} for pack in list_packs()]


@router.get("/role-packs/suggested")
def suggested_pack(agent_id: str, principal: Principal = Depends(get_principal),
                   db: Session = Depends(get_db)) -> dict:
    """The pack the runtime would choose for this agent - the same function, the same inputs - so the
    console never recommends one thing while calls behave like another."""
    from app.agent_config import parse_version_config, resolve_live_version
    from app.agent_context import knowledge_categories
    from app.models import Agent, Organization

    agent = db.get(Agent, agent_id)
    if agent is None or agent.organization_id != principal.organization_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="agent_not_found")
    config = parse_version_config(resolve_live_version(db, agent))
    org = db.get(Organization, agent.organization_id)
    categories = knowledge_categories(db, agent.organization_id, config.get("knowledge_base_id") or "")
    return {"pack": suggest_pack(" ".join(categories.values()), name=(org.name if org else "") or "")}
