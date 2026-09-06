"""Role templates: the ready-made jobs the console offers when configuring an agent."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from app.deps import Principal, get_principal
from app.role_templates import list_packs, list_templates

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
    """Business types the console offers as a one-click setup, each naming the jobs it installs."""
    return list_packs()
