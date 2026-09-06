"""Functional smoke of Phase 1 (configurable agents) + Phase 2 (wired endpoints)."""
import json as _json
import time as _time
import uuid

from app.config import get_settings
from app.webhooks import compute_signature
from tests.conftest import auth_header, signup


def _signed(client, path, payload):
    body = _json.dumps(payload).encode()
    # High-precision timestamp -> unique signature per call, so identical bodies
    # (e.g. two runtime-config fetches) don't trip the replay cache. verify_webhook
    # parses the timestamp with float(), so sub-second precision is accepted.
    ts = repr(_time.time())
    sig = compute_signature(get_settings().internal_event_secret, ts, body)
    return client.post(path, content=body, headers={
        "Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts})

def _event(org, call_id, aid, etype, payload=None):
    return {"event_id": str(uuid.uuid4()), "organization_id": org, "call_id": call_id,
            "session_id": str(uuid.uuid4()), "agent_id": aid, "from_number": "+911234567890",
            "to_number": "+919999999999", "direction": "inbound", "event_type": etype,
            "payload": payload or {}, "latency_ms": None}

def test_phase_smoke(client):
    P = print
    a = signup(client, "smoke@clinic.example.com", "Smoke Clinic")
    org, hdr = a["organization_id"], auth_header(a["access_token"])
    aid = client.post("/v1/agents", json={"name": "Receptionist", "description": "front desk"},
                      headers=hdr).json()["id"]
    tool = client.post("/v1/tools", json={"name": "book_appointment", "kind": "calendar",
        "input_schema": {"required": ["date", "slot"]}, "output_schema": {"properties": {"booking_id": {}}},
        "cost_inr": 0.2}, headers=hdr).json()
    kb = client.post("/v1/knowledge-bases", json={"name": "Clinic FAQ"}, headers=hdr).json()
    P("\n=== PHASE 1: config save + load ===")
    put = client.put(f"/v1/agents/{aid}/config", json={
        "prompt": "You are the front desk. Be concise.",
        "voice_settings": {"speaker": "ashutosh", "temperature": 0.7, "pace": 1.0},
        "model_settings": {"llm_model": "sarvam-105b-conversations"},
        "tool_names": ["book_appointment"], "knowledge_base_id": kb["id"]}, headers=hdr)
    got = client.get(f"/v1/agents/{aid}/config", headers=hdr).json()
    P(" PUT", put.status_code, "| GET voice:", got["voice_settings"].get("speaker"),
      "model:", got["model_settings"].get("llm_model"), "tools:", got["tool_names"])
    P("\n=== PHASE 1: worker runtime-config (signed) ===")
    rcfg = _signed(client, "/internal/agents/runtime-config", {"organization_id": org, "agent_id": aid}).json()
    P(" tools worker sees:", rcfg.get("tool_names"))
    client.patch(f"/v1/tools/{tool['id']}", json={"enabled": False}, headers=hdr)
    rcfg2 = _signed(client, "/internal/agents/runtime-config", {"organization_id": org, "agent_id": aid}).json()
    P(" after disabling tool:", rcfg2.get("tool_names"), "(auto-dropped)")
    P("\n=== PHASE 2: member role editing ===")
    mem = client.post("/v1/members", json={"email": "mate@clinic.example.com",
        "password": "supersecret123", "role": "viewer"}, headers=hdr).json()
    upd = client.patch(f"/v1/members/{mem['id']}", json={"role": "admin"}, headers=hdr)
    members = client.get("/v1/members", headers=hdr).json()
    owner = next(m for m in members if m["role"] == "owner")
    demote = client.patch(f"/v1/members/{owner['id']}", json={"role": "viewer"}, headers=hdr)
    P(" role change:", upd.status_code, upd.json()["role"], "| demote-last-owner blocked:", demote.status_code)
    P("\n=== PHASE 2: call detail endpoints ===")
    cid = str(uuid.uuid4())
    r1 = _signed(client, "/internal/events", _event(org, cid, aid, "call.started", {}))
    real_id = r1.json().get("call_id", cid)
    r2 = _signed(client, "/internal/events", _event(org, cid, aid, "call.ended",
        {"status": "completed", "outcome": "handled", "duration_ms": 42000,
         "usage": {"stt_seconds": 20, "tts_characters": 100, "llm_input_tokens": 50,
                   "llm_output_tokens": 30, "telephony_minutes": 0.7, "infra_minutes": 0.7, "tool_invocations": 1}}))
    mems = client.get(f"/v1/calls/{real_id}/memories", headers=hdr)
    goals = client.get(f"/v1/calls/{real_id}/goals", headers=hdr)
    P(" events:", r1.status_code, r2.status_code, "| /memories:", mems.status_code, "| /goals:", goals.status_code)
    P("\n=== ALL WIRED ENDPOINTS OK ===\n")
    assert put.status_code == 200 and got["tool_names"] == ["book_appointment"]
    assert rcfg2.get("tool_names") == []
    assert upd.status_code == 200 and demote.status_code == 400
    assert r1.status_code == 202 and mems.status_code == 200 and goals.status_code == 200


def test_trackc_smoke(client):
    """Track C: appointment tools executed via the gateway + take_message -> memory."""
    P = print
    a = signup(client, "trackc@clinic.example.com", "Track C Clinic")
    org, hdr = a["organization_id"], auth_header(a["access_token"])
    aid = client.post("/v1/agents", json={"name": "Reception", "description": "x"}, headers=hdr).json()["id"]

    for name, kind, req in [
        ("book_appointment", "calendar", ["date", "slot", "patient_phone"]),
        ("reschedule_appointment", "calendar_reschedule", ["booking_id", "new_date", "new_slot"]),
        ("cancel_appointment", "calendar_cancel", ["booking_id"]),
        ("check_availability", "calendar_availability", ["date"]),
    ]:
        client.post("/v1/tools", json={"name": name, "kind": kind,
            "input_schema": {"required": req}, "output_schema": {"properties": {}},
            "cost_inr": 0.1}, headers=hdr)

    P("\n=== TRACK C: appointment tools via the gateway ===")
    book = _signed(client, "/internal/tools/execute", {"organization_id": org, "tool_name": "book_appointment",
        "arguments": {"date": "2026-09-10", "slot": "11:30 AM", "patient_phone": "+919000000001"}}).json()
    P(" book ->", book.get("status"), book.get("output"))
    booking_id = (book.get("output") or {}).get("booking_id")
    avail = _signed(client, "/internal/tools/execute", {"organization_id": org, "tool_name": "check_availability",
        "arguments": {"date": "2026-09-10"}}).json()
    P(" availability ->", avail.get("status"), (avail.get("output") or {}).get("slots"))
    resched = _signed(client, "/internal/tools/execute", {"organization_id": org, "tool_name": "reschedule_appointment",
        "arguments": {"booking_id": booking_id, "new_date": "2026-09-12", "new_slot": "3:00 PM"}}).json()
    P(" reschedule ->", resched.get("status"), resched.get("output"))
    cancel = _signed(client, "/internal/tools/execute", {"organization_id": org, "tool_name": "cancel_appointment",
        "arguments": {"booking_id": booking_id}}).json()
    P(" cancel ->", cancel.get("status"), cancel.get("output"))

    P("\n=== TRACK C: take_message -> memory ===")
    cid = str(uuid.uuid4())
    started = _signed(client, "/internal/events", _event(org, cid, aid, "call.started", {}))
    real_id = started.json()["call_id"]
    _signed(client, "/internal/events", _event(org, cid, aid, "memory.record",
        {"kind": "callback", "content": "Callback for Ravi (+911234567890): wants a filling"}))
    memlist = client.get(f"/v1/calls/{real_id}/memories", headers=hdr).json()
    P(" memories:", [(m["kind"], m["content"][:30]) for m in memlist])
    P("\n=== TRACK C OK ===\n")

    assert book["status"] == "succeeded" and book["output"]["booking_id"].startswith("bkg_")
    assert book["output"]["confirmed"] is True
    # The booked slot is gone from availability; the other six of the pool remain.
    assert avail["status"] == "succeeded" and avail["output"]["available"] is True
    assert "11:30 AM" not in avail["output"]["slots"] and len(avail["output"]["slots"]) == 6
    assert resched["status"] == "succeeded" and resched["output"]["ok"] is True
    assert resched["output"]["rescheduled"] is True and resched["output"]["slot"] == "3:00 PM"
    assert cancel["status"] == "succeeded" and cancel["output"]["ok"] is True
    assert cancel["output"]["cancelled"] is True
    assert any(m["kind"] == "callback" for m in memlist)
