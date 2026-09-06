"""Data retention & deletion (R5, India DPDP).

Two jobs:
  * ``run_retention`` — a scheduled purge that deletes data past its retention
    window: recordings after 90 days (via each recording's ``retention_until``)
    and transcripts after 1 year (by age). Runs idempotently and returns counts.
  * ``delete_customer_data`` — on-request erasure of a customer's durable memory
    (right to erasure), tenant-scoped.

Retention windows are configuration: recordings come from
``settings.recording_retention_days`` (default 90); transcripts default to 365
days. Audit logs are intentionally NOT purged here — they are the append-only
compliance trail.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.models import Memory, Recording, Transcript
from app.services.demo_service import purge_expired_demos

TRANSCRIPT_RETENTION_DAYS = 365


def _now() -> datetime:
    return datetime.now(UTC)


def purge_expired_recordings(db: Session, now: datetime | None = None) -> int:
    """Delete recordings whose retention_until has passed. Returns count removed."""
    now = now or _now()
    expired = (
        db.query(Recording)
        .filter(Recording.retention_until.isnot(None), Recording.retention_until < now)
        .all()
    )
    for rec in expired:
        db.delete(rec)
    return len(expired)


def purge_expired_transcripts(
    db: Session, now: datetime | None = None, max_age_days: int = TRANSCRIPT_RETENTION_DAYS
) -> int:
    """Delete transcripts older than the retention window (by created_at)."""
    now = now or _now()
    cutoff = now - timedelta(days=max_age_days)
    expired = db.query(Transcript).filter(Transcript.created_at < cutoff).all()
    for tr in expired:
        db.delete(tr)
    return len(expired)


def run_retention(db: Session, now: datetime | None = None) -> dict:
    """Run all scheduled purges in one pass; returns per-type counts."""
    now = now or _now()
    recordings = purge_expired_recordings(db, now)
    transcripts = purge_expired_transcripts(db, now)
    db.commit()
    # Self-serve demos past their 24h expiry: agent, knowledge, calls and org are removed.
    demos = purge_expired_demos(db, now)
    return {"recordings_deleted": recordings, "transcripts_deleted": transcripts, "demos_purged": demos}


def delete_customer_data(db: Session, organization_id: str, customer_id: str) -> dict:
    """Erase a customer's durable memories (tenant-scoped right-to-erasure)."""
    memories = (
        db.query(Memory)
        .filter(Memory.organization_id == organization_id, Memory.customer_id == customer_id)
        .all()
    )
    for mem in memories:
        db.delete(mem)
    db.commit()
    return {"memories_deleted": len(memories)}
