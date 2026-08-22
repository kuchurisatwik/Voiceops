"""Customer memory wiring (R3): caller resolution + memory.record + read API."""
import json
import time
import uuid

from app.config import get_settings
from app.webhooks import compute_signature
from tests.conftest import auth_header, signup

_PHONE = "+919000000042"


def _ev(org, call_id, event_type, from_number=_PHONE, **payload):
    return {
        "event_id": str(uuid.uuid4()), "organization_id": org, "call_id": call_id,
        "agent_id": None, "from_number": from_number, "to_number": "+911140000000",
        "direction": "inbound", "event_type": event_type, "payload": payload,
    }


def _post(client, event):
    body = json.dumps(event).encode()
    ts = str(int(time.time()))
    sig = compute_signature(get_settings().internal_event_secret, ts, body)
    return client.post("/internal/events", content=body,
                       headers={"Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts})


def test_memory_recorded_and_readable(client):
    a = signup(client, "mem-a@clinic.example.com", "Mem A")
    org = a["organization_id"]
    call_id = str(uuid.uuid4())

    _post(client, _ev(org, call_id, "call.started"))
    assert _post(client, _ev(org, call_id, "memory.record",
                             kind="preference", content="Prefers appointments in the morning")).status_code == 202

    mems = client.get(f"/v1/calls/{call_id}/memories", headers=auth_header(a["access_token"])).json()
    assert len(mems) == 1
    assert mems[0]["kind"] == "preference" and "morning" in mems[0]["content"]


def test_memory_persists_across_calls_for_same_caller(client):
    a = signup(client, "mem-b@clinic.example.com", "Mem B")
    org = a["organization_id"]
    hdr = auth_header(a["access_token"])

    call1 = str(uuid.uuid4())
    _post(client, _ev(org, call1, "call.started"))
    _post(client, _ev(org, call1, "memory.record", kind="fact", content="Allergic to penicillin"))

    # A second call from the SAME phone resolves to the same customer.
    call2 = str(uuid.uuid4())
    _post(client, _ev(org, call2, "call.started"))
    mems = client.get(f"/v1/calls/{call2}/memories", headers=hdr).json()
    assert any("penicillin" in m["content"] for m in mems)


def test_memory_not_recorded_without_caller_identity(client):
    a = signup(client, "mem-c@clinic.example.com", "Mem C")
    org = a["organization_id"]
    call_id = str(uuid.uuid4())
    # No from_number → no customer → memory.record is a no-op (not persisted).
    _post(client, _ev(org, call_id, "call.started", from_number=None))
    _post(client, _ev(org, call_id, "memory.record", from_number=None, kind="fact", content="x"))
    assert client.get(f"/v1/calls/{call_id}/memories", headers=auth_header(a["access_token"])).json() == []


def test_memory_is_tenant_isolated(client):
    a = signup(client, "mem-i-a@clinic.example.com", "Mem IA")
    b = signup(client, "mem-i-b@clinic.example.com", "Mem IB")
    call_id = str(uuid.uuid4())
    _post(client, _ev(a["organization_id"], call_id, "call.started"))
    _post(client, _ev(a["organization_id"], call_id, "memory.record", kind="fact", content="secret"))
    # Tenant B cannot read the call or its memories.
    assert client.get(f"/v1/calls/{call_id}/memories", headers=auth_header(b["access_token"])).status_code == 404
