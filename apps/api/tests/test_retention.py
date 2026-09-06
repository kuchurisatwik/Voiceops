"""Data retention & deletion (R5): scheduled purge + right-to-erasure."""
import uuid
from datetime import UTC, datetime, timedelta

from app.models import Memory, Recording, Transcript
from app.retention import (
    delete_customer_data,
    purge_expired_recordings,
    purge_expired_transcripts,
    run_retention,
)
from tests.conftest import auth_header, signup


def test_purge_expired_recordings_only_removes_past_retention(db_session):
    now = datetime.now(UTC)
    keep = Recording(organization_id="o1", call_id="c1", storage_key="k1",
                     retention_until=now + timedelta(days=10))
    drop = Recording(organization_id="o1", call_id="c2", storage_key="k2",
                     retention_until=now - timedelta(days=1))
    never = Recording(organization_id="o1", call_id="c3", storage_key="k3", retention_until=None)
    db_session.add_all([keep, drop, never])
    db_session.flush()

    removed = purge_expired_recordings(db_session, now)
    db_session.commit()
    assert removed == 1
    keys = {r.storage_key for r in db_session.query(Recording).all()}
    assert keys == {"k1", "k3"}  # expired one gone; unset retention untouched


def test_purge_expired_transcripts_by_age(db_session):
    now = datetime.now(UTC)
    old = Transcript(organization_id="o1", call_id="c1", status="ready",
                     created_at=now - timedelta(days=400))
    fresh = Transcript(organization_id="o1", call_id="c2", status="ready",
                       created_at=now - timedelta(days=10))
    db_session.add_all([old, fresh])
    db_session.flush()

    removed = purge_expired_transcripts(db_session, now)
    db_session.commit()
    assert removed == 1
    assert db_session.query(Transcript).count() == 1


def test_run_retention_reports_counts(db_session):
    now = datetime.now(UTC)
    db_session.add(Recording(organization_id="o1", call_id="c1", storage_key="k",
                             retention_until=now - timedelta(days=1)))
    db_session.add(Transcript(organization_id="o1", call_id="c2", status="ready",
                              created_at=now - timedelta(days=400)))
    db_session.flush()
    result = run_retention(db_session, now)
    assert result == {"recordings_deleted": 1, "transcripts_deleted": 1, "demos_purged": 0}


def test_delete_customer_data_is_tenant_scoped(db_session):
    cust = str(uuid.uuid4())
    db_session.add(Memory(organization_id="orgA", customer_id=cust, kind="fact", content="x"))
    db_session.add(Memory(organization_id="orgA", customer_id=cust, kind="pref", content="y"))
    db_session.add(Memory(organization_id="orgB", customer_id=cust, kind="fact", content="z"))
    db_session.flush()

    result = delete_customer_data(db_session, "orgA", cust)
    assert result == {"memories_deleted": 2}
    # orgB's memory for the same customer id is untouched.
    assert db_session.query(Memory).filter(Memory.organization_id == "orgB").count() == 1


# --- API surface ------------------------------------------------------------

def test_retention_endpoint_requires_elevated_role(client):
    import uuid as _uuid

    from app.models import OrganizationMember, Role, User
    from app.security import create_access_token, hash_password

    a = signup(client, "ret-rbac@clinic.example.com", "Ret RBAC")
    org = a["organization_id"]
    session = client.app.state.session_factory()
    try:
        u = User(email=f"an-{_uuid.uuid4().hex}@x.example.com", password_hash=hash_password("pw12345678"))
        session.add(u)
        session.flush()
        session.add(OrganizationMember(organization_id=org, user_id=u.id, role=Role.ANALYST.value))
        session.commit()
        analyst = create_access_token(user_id=u.id, organization_id=org, role=Role.ANALYST.value)
    finally:
        session.close()

    assert client.post("/v1/compliance/retention/run", headers=auth_header(analyst)).status_code == 403


def test_owner_can_run_retention_and_delete_customer(client):
    a = signup(client, "ret-owner@clinic.example.com", "Ret Owner")
    hdr = auth_header(a["access_token"])

    run = client.post("/v1/compliance/retention/run", headers=hdr)
    assert run.status_code == 200
    assert set(run.json().keys()) == {"recordings_deleted", "transcripts_deleted", "demos_purged"}

    dele = client.delete(f"/v1/compliance/customers/{uuid.uuid4()}/data", headers=hdr)
    assert dele.status_code == 200
    assert dele.json()["memories_deleted"] == 0
