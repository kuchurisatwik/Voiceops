"""Compliance endpoints (R5, India DPDP): retention run + right-to-erasure.

Privileged, tenant-scoped, and audited. The retention run is also runnable
headless via ``scripts/run_retention.py`` on a schedule; this endpoint lets an
owner trigger it and lets support honour a deletion request.
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import retention
from app.audit import record_audit
from app.db import get_db
from app.deps import Principal, require_role
from app.schemas import CustomerDeletionOut, RetentionRunOut

router = APIRouter(prefix="/v1/compliance", tags=["compliance"])


@router.post("/retention/run", response_model=RetentionRunOut)
def run_retention(
    principal: Principal = Depends(require_role("owner", "admin")),
    db: Session = Depends(get_db),
) -> RetentionRunOut:
    """Purge data past its retention window (recordings 90d, transcripts 1yr)."""
    result = retention.run_retention(db)
    record_audit(
        db, action="retention.run", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        metadata=result,
    )
    return RetentionRunOut(**result)


@router.delete("/customers/{customer_id}/data", response_model=CustomerDeletionOut)
def delete_customer_data(
    customer_id: str,
    principal: Principal = Depends(require_role("owner", "admin")),
    db: Session = Depends(get_db),
) -> CustomerDeletionOut:
    """Erase a customer's durable memories (right to erasure), tenant-scoped."""
    result = retention.delete_customer_data(db, principal.organization_id, customer_id)
    record_audit(
        db, action="customer.data.delete", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="customer", resource_id=customer_id, metadata=result,
    )
    return CustomerDeletionOut(customer_id=customer_id, **result)
