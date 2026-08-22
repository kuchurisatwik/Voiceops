"""Fine-grained lifecycle events persist with session_id and are queryable (R1).

Verifies the control plane stores the granular events (stt.*, llm.*, tts.*),
correlates them by session_id, records the call language (ADR-0001), and exposes
the timeline tenant-scoped.
"""
import json
import time
import uuid

from app.config import get_settings
from app.webhooks import compute_signature
from tests.conftest import auth_header, signup


def _post(client, event):
    body = json.dumps(event).encode()
    ts = str(int(time.time()))
    sig = compute_signature(get_settings().internal_event_secret, ts, body)
    return client.post(
        "/internal/events",
        content=body,
        headers={"Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts},
    )


def _ev(org, call_id, session_id, event_type, **payload):
    return {
        "event_id": str(uuid.uuid4()),
        "organization_id": org,
        "call_id": call_id,
        "session_id": session_id,
        "agent_id": "agent-1",
        "event_type": event_type,
        "payload": payload,
    }


def test_timeline_persists_finegrained_events_with_session(client):
    a = signup(client, "tl-a@clinic.example.com", "TL A")
    org = a["organization_id"]
    call_id, session_id = str(uuid.uuid4()), str(uuid.uuid4())

    for et, pl in [
        ("call.started", {}),
        ("call.connected", {"provider": "telephony-sip"}),
        ("call.disclosure_played", {"language": "hi"}),
        ("stt.started", {}),
        ("stt.completed", {"language": "hi", "text_len": 12}),
        ("intent.detected", {"routing_strategy": "fast_llm"}),
        ("llm.started", {"route": "fast"}),
        ("llm.completed", {"route": "fast"}),
        ("tts.first_audio", {"provider": "sarvam-bulbul-v3"}),
        ("call.ended", {"status": "completed", "outcome": "handled"}),
    ]:
        assert _post(client, _ev(org, call_id, session_id, et, **pl)).status_code == 202

    events = client.get(f"/v1/calls/{call_id}/events", headers=auth_header(a["access_token"])).json()
    types = {e["event_type"] for e in events}
    # All 10 granular events are stored and returned.
    assert len(events) == 10
    for expected in {"call.started", "stt.completed", "tts.first_audio", "llm.started", "call.ended"}:
        assert expected in types
    # All correlated by the same session_id.
    assert {e["session_id"] for e in events} == {session_id}

    # The call recorded its language from the disclosure/stt events.
    call = client.get(f"/v1/calls/{call_id}", headers=auth_header(a["access_token"])).json()
    assert call["session_id"] == session_id
    assert call["language"] == "hi"


def test_timeline_is_tenant_isolated(client):
    a = signup(client, "tl-b@clinic.example.com", "TL B")
    b = signup(client, "tl-c@clinic.example.com", "TL C")
    call_id, session_id = str(uuid.uuid4()), str(uuid.uuid4())
    _post(client, _ev(a["organization_id"], call_id, session_id, "call.started"))

    # Tenant B cannot read tenant A's call timeline.
    resp = client.get(f"/v1/calls/{call_id}/events", headers=auth_header(b["access_token"]))
    assert resp.status_code == 404
