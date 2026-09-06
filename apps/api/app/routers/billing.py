"""Billing endpoints (R5): plans, subscription, usage, invoices.

Reads are available to any member; plan changes and invoice generation require an
elevated role (owner/admin). All tenant-scoped via the principal's organization.
"""
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app import billing
from app.audit import record_audit
from app.db import get_db
from app.deps import Principal, require_role
from app.models import Invoice
from app.plans import list_plans
from app.schemas import (
    InvoiceGenerateRequest,
    InvoiceOut,
    PlanOut,
    SubscriptionOut,
    SubscriptionUpdate,
    UsageSummaryOut,
)

router = APIRouter(prefix="/v1/billing", tags=["billing"])

# Access-control matrix: billing is owner-only; admins may look but not change.
_READ = ("owner", "admin")
_MANAGE = ("owner",)


@router.get("/plans", response_model=list[PlanOut])
def get_plans(_: Principal = Depends(require_role(*_READ))) -> list[PlanOut]:
    """The plan catalog (configuration, ADR-0005-style)."""
    return [PlanOut(**p.__dict__) for p in list_plans()]


@router.get("/subscription", response_model=SubscriptionOut)
def get_subscription(
    principal: Principal = Depends(require_role(*_READ)),
    db: Session = Depends(get_db),
):
    sub = billing.get_or_create_subscription(db, principal.organization_id)
    db.commit()
    return sub


@router.post("/subscription", response_model=SubscriptionOut)
def update_subscription(
    payload: SubscriptionUpdate,
    principal: Principal = Depends(require_role(*_MANAGE)),
    db: Session = Depends(get_db),
):
    """Change the tenant's plan (owner/admin). Unknown plans are rejected."""
    try:
        sub = billing.set_plan(db, principal.organization_id, payload.plan_id)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err)) from err
    db.commit()
    record_audit(
        db, action="subscription.update", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="subscription", resource_id=sub.id,
        metadata={"plan_id": payload.plan_id},
    )
    return sub


@router.get("/usage", response_model=UsageSummaryOut)
def get_usage(
    principal: Principal = Depends(require_role(*_READ)),
    db: Session = Depends(get_db),
) -> UsageSummaryOut:
    return UsageSummaryOut(**billing.current_period_usage(db, principal.organization_id))


@router.get("/invoices", response_model=list[InvoiceOut])
def list_invoices(
    principal: Principal = Depends(require_role(*_READ)),
    db: Session = Depends(get_db),
) -> list[Invoice]:
    return (
        db.query(Invoice)
        .filter(Invoice.organization_id == principal.organization_id)
        .order_by(Invoice.created_at.desc())
        .all()
    )


@router.post("/invoices/generate", response_model=InvoiceOut)
def generate_invoice(
    payload: InvoiceGenerateRequest,
    principal: Principal = Depends(require_role(*_MANAGE)),
    db: Session = Depends(get_db),
) -> Invoice:
    """Roll the period's unbilled usage into an immutable invoice (owner/admin).

    Defaults to the trailing 30 days when no explicit period is supplied.
    """
    end = payload.period_end or datetime.now(UTC)
    start = payload.period_start or (end - timedelta(days=30))
    invoice = billing.generate_invoice(db, principal.organization_id, start, end)
    record_audit(
        db, action="invoice.generate", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="invoice", resource_id=invoice.id,
        metadata={"total_inr": invoice.total_inr},
    )
    return invoice
