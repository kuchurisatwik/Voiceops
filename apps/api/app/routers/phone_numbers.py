"""Phone number provisioning and assignment (tenant-scoped, RBAC-gated writes)."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.db import get_db
from app.deps import Principal, get_principal, require_role
from app.models import Agent, PhoneNumber, PhoneNumberStatus
from app.schemas import PhoneNumberCreate, PhoneNumberOut

router = APIRouter(prefix="/v1/phone-numbers", tags=["phone-numbers"])

_MANAGE_ROLES = ("owner", "admin", "agent_manager")


@router.get("", response_model=list[PhoneNumberOut])
def list_numbers(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[PhoneNumber]:
    return (
        db.query(PhoneNumber)
        .filter(PhoneNumber.organization_id == principal.organization_id)
        .all()
    )


@router.post("", response_model=PhoneNumberOut, status_code=status.HTTP_201_CREATED)
def provision_number(
    payload: PhoneNumberCreate,
    principal: Principal = Depends(require_role(*_MANAGE_ROLES)),
    db: Session = Depends(get_db),
) -> PhoneNumber:
    number = PhoneNumber(
        organization_id=principal.organization_id,
        provider=payload.provider,
        number=payload.number,
        status=PhoneNumberStatus.AVAILABLE.value,
    )
    db.add(number)
    db.commit()
    db.refresh(number)
    record_audit(
        db, action="phone_number.provision", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="phone_number", resource_id=number.id,
    )
    return number


@router.post("/{number_id}/assign", response_model=PhoneNumberOut)
def assign_number(
    number_id: str,
    agent_id: str,
    principal: Principal = Depends(require_role(*_MANAGE_ROLES)),
    db: Session = Depends(get_db),
) -> PhoneNumber:
    number = (
        db.query(PhoneNumber)
        .filter(PhoneNumber.id == number_id, PhoneNumber.organization_id == principal.organization_id)
        .first()
    )
    if number is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Phone number not found")
    agent = (
        db.query(Agent)
        .filter(Agent.id == agent_id, Agent.organization_id == principal.organization_id)
        .first()
    )
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    number.agent_id = agent.id
    number.status = PhoneNumberStatus.ASSIGNED.value
    db.commit()
    db.refresh(number)
    record_audit(
        db, action="phone_number.assign", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="phone_number", resource_id=number.id,
        metadata={"agent_id": agent.id},
    )
    return number
