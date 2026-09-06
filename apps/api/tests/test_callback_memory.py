"""Track C: the worker's take_message tool records a callback as a durable memory
via a signed memory.record event, which then surfaces on the call-detail Memories
card (GET /v1/calls/{id}/memories). A memory is only persisted when the call has a
known customer (resolved from from_number) and the event carries content.
"""
import json
import time
import uuid

from app.config import get_settings
from app.webhooks import compute_signature
from tests.conftest import auth_header, signup


def _signed(client, path, payload):
    body = json.dumps(payload).encode()
    ts = repr(time.time())  # sub-second ts -> unique signature (avoids replay dedupe)
    sig = compute_signature(get_settings().internal_event_secret, ts, body)
    return client.post(path, content=body, headers={
        "Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts})


def _event(org, call_id, aid, etype, payload=None, from_number="+919000012345"):
    return {"event_id": str(uuid.uuid4()), "organization_id": org, "call_id": call_id,
            "session_id": str(uuid.uuid4()), "agent_id": aid, "from_number": from_number,
            "to_number": "+911140000000", "direction": "inbound", "event_type": etype,
            "payload": payload or {}, "latency_ms": None}


def test_take_message_creates_retrievable_memory(client):
    a = signup(client, "cb@clinic.example.com", "Callback Clinic")
    org, hdr = a["organization_id"], auth_header(a["access_token"])
    aid = client.post("/v1/agents", json={"name": "Reception", "description": "x"}, headers=hdr).json()["id"]

    cid = str(uuid.uuid4())
    # call.started with a from_number so a customer is resolved (memory requires it).
    started = _signed(client, "/internal/events", _event(org, cid, aid, "call.started", {}))
    real_id = started.json()["call_id"]

    # The take_message tool emits exactly this event shape.
    rec = _signed(client, "/internal/events", _event(org, cid, aid, "memory.record", {
        "kind": "callback",
        "content": "Callback for Priya (+919000012345): wants a cleaning next week",
        "metadata": {"caller_name": "Priya", "phone": "+919000012345"},
    }))
    assert rec.status_code == 202, rec.text

    mems = client.get(f"/v1/calls/{real_id}/memories", headers=hdr)
    assert mems.status_code == 200, mems.text
    items = mems.json()
    assert len(items) == 1
    assert items[0]["kind"] == "callback"
    assert "Priya" in items[0]["content"]


def test_memory_record_without_customer_is_skipped(client):
    """No from_number -> no customer -> the memory is not persisted (documented limitation)."""
    a = signup(client, "cb2@clinic.example.com", "Callback Clinic 2")
    org, hdr = a["organization_id"], auth_header(a["access_token"])
    aid = client.post("/v1/agents", json={"name": "Reception", "description": "x"}, headers=hdr).json()["id"]

    cid = str(uuid.uuid4())
    started = _signed(client, "/internal/events", _event(org, cid, aid, "call.started", {}, from_number=None))
    real_id = started.json()["call_id"]
    _signed(client, "/internal/events", _event(org, cid, aid, "memory.record",
            {"kind": "callback", "content": "no customer"}, from_number=None))

    mems = client.get(f"/v1/calls/{real_id}/memories", headers=hdr)
    assert mems.status_code == 200
    assert mems.json() == []
