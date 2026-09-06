"""Phase 1: signed event ingress, call persistence, isolation, recording RBAC."""
import json
import time
import uuid

import pytest

from app.config import get_settings
from app.models import OrganizationMember, Role, User
from app.security import create_access_token, hash_password
from app.tollfraud import TollFraudBlocked, TollFraudGuard
from app.webhooks import compute_signature
from tests.conftest import auth_header, signup


def _post_event(client, event: dict):
    body = json.dumps(event).encode()
    ts = str(int(time.time()))
    sig = compute_signature(get_settings().internal_event_secret, ts, body)
    return client.post(
        "/internal/events",
        content=body,
        headers={"Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts},
    )


def _make_viewer_token(client, organization_id: str) -> str:
    """Insert a viewer user in the given org and mint a token for RBAC tests."""
    session = client.app.state.session_factory()
    try:
        user = User(email=f"viewer-{uuid.uuid4().hex}@x.example.com", password_hash=hash_password("pw12345678"))
        session.add(user)
        session.flush()
        session.add(OrganizationMember(organization_id=organization_id, user_id=user.id, role=Role.VIEWER.value))
        session.commit()
        return create_access_token(user_id=user.id, organization_id=organization_id, role=Role.VIEWER.value)
    finally:
        session.close()


def _call_event(org, call_id, event_type, **payload):
    return {
        "organization_id": org,
        "call_id": call_id,
        "agent_id": None,
        "from_number": "+919000000001",
        "to_number": "+911140000000",
        "direction": "inbound",
        "event_type": event_type,
        "payload": payload,
    }


def test_event_ingress_rejects_bad_signature(client):
    body = json.dumps(_call_event("org", "c1", "call.started")).encode()
    resp = client.post(
        "/internal/events",
        content=body,
        headers={"X-Signature": "deadbeef", "X-Timestamp": str(int(time.time()))},
    )
    assert resp.status_code == 400


def test_full_call_lifecycle_persists(client):
    a = signup(client, "clinic-p1@clinic.example.com", "Clinic P1")
    org = a["organization_id"]
    call_id = str(uuid.uuid4())

    assert _post_event(client, _call_event(org, call_id, "call.started")).status_code == 202
    assert _post_event(client, _call_event(org, call_id, "call.disclosure_played")).status_code == 202
    _post_event(client, _call_event(org, call_id, "call.transcript.ready",
                                    language="en", segments=[{"speaker": "agent", "text": "hi"}]))
    _post_event(client, _call_event(org, call_id, "recording.ready", duration_ms=12000))
    _post_event(client, _call_event(org, call_id, "call.ended", status="completed", outcome="handled"))

    # Call is visible to its tenant and fully populated.
    calls = client.get("/v1/calls", headers=auth_header(a["access_token"])).json()
    assert len(calls) == 1
    assert calls[0]["status"] == "completed"
    assert calls[0]["disclosure_played"] is True

    tr = client.get(f"/v1/calls/{call_id}/transcript", headers=auth_header(a["access_token"]))
    assert tr.status_code == 200 and tr.json()["language"] == "en"


def test_call_cross_tenant_isolation(client):
    a = signup(client, "p1-a@clinic.example.com", "P1 A")
    b = signup(client, "p1-b@clinic.example.com", "P1 B")
    call_id = str(uuid.uuid4())
    _post_event(client, _call_event(a["organization_id"], call_id, "call.started"))

    # Tenant B cannot see or fetch tenant A's call.
    assert client.get("/v1/calls", headers=auth_header(b["access_token"])).json() == []
    assert client.get(f"/v1/calls/{call_id}", headers=auth_header(b["access_token"])).status_code == 404


def test_recording_url_rbac(client):
    a = signup(client, "p1-rec@clinic.example.com", "P1 Rec")
    org = a["organization_id"]
    call_id = str(uuid.uuid4())
    _post_event(client, _call_event(org, call_id, "call.started"))
    _post_event(client, _call_event(org, call_id, "recording.ready", duration_ms=5000))

    # Owner can mint a signed URL.
    owner_resp = client.get(f"/v1/calls/{call_id}/recording", headers=auth_header(a["access_token"]))
    assert owner_resp.status_code == 200
    assert "/internal/recordings/download?" in owner_resp.json()["url"]

    # Viewer is denied recording access (403).
    viewer_token = _make_viewer_token(client, org)
    viewer_resp = client.get(f"/v1/calls/{call_id}/recording", headers=auth_header(viewer_token))
    assert viewer_resp.status_code == 403


def test_signed_recording_url_download_verifies(client, tmp_path):
    from urllib.parse import parse_qs, urlparse

    get_settings().recordings_dir = str(tmp_path)
    a = signup(client, "p1-dl@clinic.example.com", "P1 DL")
    org = a["organization_id"]
    call_id = str(uuid.uuid4())
    _post_event(client, _call_event(org, call_id, "recording.ready", duration_ms=5000))
    url = client.get(f"/v1/calls/{call_id}/recording", headers=auth_header(a["access_token"])).json()["url"]

    path = url.split(get_settings().public_base_url, 1)[1]
    # Valid signature but no file on disk yet -> graceful 404.
    assert client.get(path).status_code == 404
    # Once the real file exists at the keyed location, the signed URL serves its bytes.
    key = parse_qs(urlparse(url).query)["key"][0]
    target = tmp_path / key
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"OggS-bytes")
    ok = client.get(path)
    assert ok.status_code == 200 and ok.content == b"OggS-bytes"

    # A tampered signature is rejected (403).
    bad = client.get(path.replace("sig=", "sig=00"))
    assert bad.status_code == 403


# --- Toll-fraud guard -------------------------------------------------------

def test_tollfraud_blocks_non_india_destination():
    g = TollFraudGuard()
    with pytest.raises(TollFraudBlocked):
        g.check_and_reserve("org1", destination="+14155550100")  # US number
    g.check_and_reserve("org1", destination="+919000000000")  # India OK


def test_tollfraud_concurrency_limit():
    from app.tollfraud import TenantLimits

    g = TollFraudGuard(TenantLimits(max_concurrent_calls=2, max_calls_per_day=100))
    g.check_and_reserve("org1", destination="+919000000001")
    g.check_and_reserve("org1", destination="+919000000002")
    with pytest.raises(TollFraudBlocked):
        g.check_and_reserve("org1", destination="+919000000003")
    g.release("org1")
    g.check_and_reserve("org1", destination="+919000000004")  # slot freed
