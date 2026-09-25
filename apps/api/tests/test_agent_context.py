"""An agent built in the console must know what a demo agent knows.

A demo is built from a form, so its service catalogue and business profile were derived at creation
and stored. An agent built in the console - a name, a knowledge base, some jobs - never had them
derived, so the same question behaved differently depending on how the agent was made: a demo
answered "what services do you provide?" from its catalogue, a real agent fell through to retrieval
and read back whichever passage happened to contain the word "services".
"""
from __future__ import annotations

import json

from app.agent_context import derived_workflow_context, with_derived_context
from tests.conftest import auth_header, signup

INFO = ("Apex Dental Clinic is on Kondapur Main Road, Hyderabad. We offer teeth cleaning, "
        "root canal treatment, braces and dental implants. Open 9 AM to 8 PM.")


def _agent_with_knowledge(client, headers, text=INFO):
    agent = client.post("/v1/agents", json={"name": "Front Desk"}, headers=headers).json()
    kb = client.post("/v1/knowledge-bases", json={"name": "About", "agent_id": agent["id"]},
                     headers=headers).json()
    client.post(f"/v1/knowledge-bases/{kb['id']}/documents",
                json={"title": "About the business", "category": "general", "text": text},
                headers=headers)
    # The console links the knowledge base onto the agent's config; mirror that here.
    cfg = client.get(f"/v1/agents/{agent['id']}/config", headers=headers).json()
    client.put(f"/v1/agents/{agent['id']}/config", headers=headers, json={
        "prompt": cfg.get("prompt"), "voice_settings": cfg.get("voice_settings") or {},
        "model_settings": cfg.get("model_settings") or {}, "tool_names": cfg.get("tool_names") or [],
        "knowledge_base_id": kb["id"], "workflow": cfg.get("workflow"),
    })
    return agent, kb


def test_a_console_built_agent_gets_the_catalogue_a_demo_would_have(client):
    account = signup(client, "parity@clinic.example.com", "Apex Dental Clinic")
    headers = auth_header(account["access_token"])
    agent, kb = _agent_with_knowledge(client, headers)

    session = client.app.state.session_factory()
    try:
        derived = derived_workflow_context(session, account["organization_id"], kb["id"],
                                           "Apex Dental Clinic")
    finally:
        session.close()

    assert derived.get("services"), "no service catalogue derived from the knowledge base"
    assert any("root canal" in s.lower() for s in derived["services"]), derived["services"]
    assert "Apex Dental Clinic" in derived.get("profile", "")


def test_the_runtime_is_handed_the_derived_catalogue(client):
    """End to end: what the voice worker actually receives for a console-built agent."""
    from tests.test_demo_setup import _runtime_config

    account = signup(client, "parity2@clinic.example.com", "Apex Dental Clinic")
    headers = auth_header(account["access_token"])
    agent, _ = _agent_with_knowledge(client, headers)

    cfg = _runtime_config(client, account["organization_id"], agent["id"])
    workflow = cfg["workflow"] or {}
    assert workflow.get("services"), "the runtime would answer the services question by searching"
    assert workflow.get("profile")


def test_what_the_tenant_configured_is_never_overwritten(client):
    """A stored catalogue is the tenant's decision and outranks anything derived."""
    account = signup(client, "parity3@clinic.example.com", "Apex Dental Clinic")
    headers = auth_header(account["access_token"])
    agent, kb = _agent_with_knowledge(client, headers)

    cfg = client.get(f"/v1/agents/{agent['id']}/config", headers=headers).json()
    chosen = {"services": ["only this one"], "profile": "Written by the tenant."}
    client.put(f"/v1/agents/{agent['id']}/config", headers=headers, json={
        "prompt": cfg.get("prompt"), "voice_settings": cfg.get("voice_settings") or {},
        "model_settings": cfg.get("model_settings") or {}, "tool_names": cfg.get("tool_names") or [],
        "knowledge_base_id": cfg.get("knowledge_base_id"), "workflow": chosen,
    })

    from tests.test_demo_setup import _runtime_config
    workflow = _runtime_config(client, account["organization_id"], agent["id"])["workflow"]
    assert workflow["services"] == ["only this one"]
    assert workflow["profile"] == "Written by the tenant."


def test_an_agent_with_no_knowledge_is_left_alone():
    assert with_derived_context(None, {}) is None
    assert with_derived_context({"goals": []}, {}) == {"goals": []}


def test_only_the_missing_half_is_filled():
    merged = with_derived_context({"profile": "kept"}, {"services": ["a"], "profile": "derived"})
    assert merged == {"profile": "kept", "services": ["a"]}


# --- a real call that failed must say why -------------------------------------
# The demo page explains a failed call to the caller. The console showed an operator only "failed",
# which is no use at 2am - and the reason was already sitting on the call.ended event.

def _signed_event(client, org, call_id, event_type, payload=None, agent_id=None):
    import time
    import uuid as _uuid

    from app.config import get_settings
    from app.webhooks import compute_signature

    body = json.dumps({"organization_id": org, "call_id": call_id, "event_type": event_type,
                       "agent_id": agent_id, "direction": "inbound", "session_id": "s1",
                       "payload": payload or {}, "nonce": _uuid.uuid4().hex}).encode()
    ts = str(int(time.time()))
    sig = compute_signature(get_settings().internal_event_secret, ts, body)
    return client.post("/internal/events", content=body, headers={
        "Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts})


def test_a_failed_call_tells_the_operator_why(client):
    account = signup(client, "callfail@clinic.example.com", "Fail Clinic")
    headers = auth_header(account["access_token"])
    org = account["organization_id"]
    agent = client.post("/v1/agents", json={"name": "Desk"}, headers=headers).json()
    call_id = "call-that-failed"

    _signed_event(client, org, call_id, "call.started", agent_id=agent["id"])
    _signed_event(client, org, call_id, "call.ended", agent_id=agent["id"], payload={
        "status": "failed", "outcome": "error", "duration_ms": 4000,
        "failure": {"code": "provider_quota",
                    "message": "The voice service is temporarily unavailable.",
                    "detail": "sarvam: Credits exhausted."},
    })

    call = client.get(f"/v1/calls/{call_id}", headers=headers).json()
    assert call["status"] == "failed"
    assert call["failure_code"] == "provider_quota"
    assert "Credits exhausted" in call["failure_reason"]


def test_a_call_that_went_fine_carries_no_failure(client):
    account = signup(client, "callok@clinic.example.com", "OK Clinic")
    headers = auth_header(account["access_token"])
    org = account["organization_id"]
    agent = client.post("/v1/agents", json={"name": "Desk"}, headers=headers).json()

    _signed_event(client, org, "call-ok", "call.started", agent_id=agent["id"])
    _signed_event(client, org, "call-ok", "call.ended", agent_id=agent["id"],
                  payload={"status": "completed", "outcome": "handled", "duration_ms": 9000})

    call = client.get("/v1/calls/call-ok", headers=headers).json()
    assert call["status"] == "completed"
    assert call["failure_code"] is None and call["failure_reason"] is None
