"""Append-only audit logging (CR-5).

The application only inserts audit records — never updates or deletes them. Keep
payloads free of secrets and raw sensitive PII; store references/hashes instead.
"""
import json

from sqlalchemy.orm import Session

from app.models import AuditLog


def record_audit(
    db: Session,
    *,
    action: str,
    outcome: str,
    organization_id: str | None = None,
    actor_id: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    source_ip: str | None = None,
    metadata: dict | None = None,
) -> None:
    """Insert one audit event. ``outcome`` is one of success | failure | denied."""
    entry = AuditLog(
        organization_id=organization_id,
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        source_ip=source_ip,
        metadata_json=json.dumps(metadata) if metadata else None,
    )
    db.add(entry)
    db.commit()
