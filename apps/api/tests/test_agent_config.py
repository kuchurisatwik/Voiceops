"""Configurable-agents backend (migration-free): per-agent behavior config.

Config is stored on the agent's live AgentVersion (reusing existing columns) and
exposed via the user API (GET/PUT /v1/agents/{id}/config) plus a signed internal
endpoint the runtime calls (POST /internal/agents/runtime-config).
"""
import json as _json
import time as _time

from app.config import get_settings
from app.webhooks import compute_signature
from tests.conftest import auth_header, signup

_CAL_TOOL = {
    "name": "book_appointment",
    "kind": "calendar",
    "input_schema": {"required": ["date", "slot"]},
    "output_schema": {"properties": {"booking_id": {}, "confirmed": {}}},
    "cost_inr": 0.2,
}


def _agent(client, hdr) -> str:
    return client.post(
        "/v1/agents", json={"name": "Front Desk", "description": "Reception"}, headers=hdr
    ).json()["id"]


def _signed_post(client, path, payload):
    body = _json.dumps(payload).encode()
    # Sub-second timestamp: identical bodies (repeated runtime-config fetches) must not
    # collide in the module-level replay cache. verify_webhook parses it with float().
    ts = repr(_time.time())
    sig = compute_signature(get_settings().internal_event_secret, ts, body)
    return client.post(
        path,
        content=body,
        headers={"Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts},
    )


def test_put_then_get_config_round_trips(client):
    a = signup(client, "cfg-round@clinic.example.com", "Cfg Round")
    hdr = auth_header(a["access_token"])
    aid = _agent(client, hdr)

    body = {
        "prompt": "You are the clinic front desk.",
        "voice_settings": {"speaker": "kavya", "temperature": 0.4, "pace": 1.0,
                           "pitch": 0, "sample_rate": 24000},
        "model_settings": {"llm_model": "gpt-4o-mini"},
        "tool_names": [],
        "knowledge_base_id": None,
    }
    put = client.put(f"/v1/agents/{aid}/config", json=body, headers=hdr)
    assert put.status_code == 200, put.text
    saved = put.json()
    assert saved["version"] >= 1

    got = client.get(f"/v1/agents/{aid}/config", headers=hdr)
    assert got.status_code == 200, got.text
    cfg = got.json()
    assert cfg["prompt"] == body["prompt"]
    assert cfg["voice_settings"] == body["voice_settings"]
    assert cfg["model_settings"] == body["model_settings"]
    assert cfg["version"] == saved["version"] and cfg["version"] >= 1


def test_get_config_empty_when_no_version(client):
    a = signup(client, "cfg-empty@clinic.example.com", "Cfg Empty")
    hdr = auth_header(a["access_token"])
    aid = _agent(client, hdr)
    cfg = client.get(f"/v1/agents/{aid}/config", headers=hdr).json()
    assert cfg == {
        "prompt": None, "voice_settings": {}, "model_settings": {},
        "tool_names": [], "knowledge_base_id": None, "workflow": None, "version": 0,
    }


# --- Workflow (goal) definitions --------------------------------------------

_WORKFLOW = {
    "goal": "book_appointment",
    "required_slots": ["service", "date", "time", "customer_name", "phone_number"],
    "optional_slots": ["notes"],
    "services": ["cleaning", "root canal"],
    "escalation": {"max_failed_attempts": 3},
    "close_after_goal": True,
}


def test_workflow_round_trips_and_reaches_the_runtime(client):
    a = signup(client, "cfg-wf@clinic.example.com", "Cfg Workflow")
    org, hdr = a["organization_id"], auth_header(a["access_token"])
    aid = _agent(client, hdr)

    # Unset by default: present and null everywhere.
    put = client.put(f"/v1/agents/{aid}/config", json={"prompt": "hi"}, headers=hdr)
    assert put.status_code == 200 and put.json()["workflow"] is None
    rt = _signed_post(client, "/internal/agents/runtime-config", {"organization_id": org, "agent_id": aid}).json()
    assert "workflow" in rt and rt["workflow"] is None

    put = client.put(f"/v1/agents/{aid}/config", json={"prompt": "hi", "workflow": _WORKFLOW}, headers=hdr)
    assert put.status_code == 200, put.text
    assert put.json()["workflow"] == _WORKFLOW
    assert client.get(f"/v1/agents/{aid}/config", headers=hdr).json()["workflow"] == _WORKFLOW
    rt = _signed_post(client, "/internal/agents/runtime-config", {"organization_id": org, "agent_id": aid}).json()
    assert rt["workflow"] == _WORKFLOW
    assert set(rt) == {"agent_id", "business_name", "prompt", "voice_settings", "model_settings", "tool_names",
                       "knowledge_base_id", "workflow"}
    assert rt["business_name"]  # the organisation's name, spoken in the opening line

    # Clearing it (omitted or empty) goes back to null.
    put = client.put(f"/v1/agents/{aid}/config", json={"prompt": "hi", "workflow": {}}, headers=hdr)
    assert put.status_code == 200 and put.json()["workflow"] is None
    rt = _signed_post(client, "/internal/agents/runtime-config", {"organization_id": org, "agent_id": aid}).json()
    assert rt["workflow"] is None


def test_workflow_rejects_a_malformed_shape(client):
    a = signup(client, "cfg-wf-bad@clinic.example.com", "Cfg Workflow Bad")
    hdr = auth_header(a["access_token"])
    aid = _agent(client, hdr)
    for bad in ({"required_slots": "date"}, {"goal": 7}, {"escalation": [1]}, {"services": [1, 2]}):
        resp = client.put(f"/v1/agents/{aid}/config", json={"prompt": "hi", "workflow": bad}, headers=hdr)
        assert resp.status_code == 422, bad
    # Unknown keys are the runtime's business and pass through.
    ok = client.put(f"/v1/agents/{aid}/config", json={"prompt": "hi", "workflow": {"goal": "faq", "custom": 1}},
                    headers=hdr)
    assert ok.status_code == 200 and ok.json()["workflow"] == {"goal": "faq", "custom": 1}


def test_runtime_config_for_missing_agent_includes_null_workflow(client):
    a = signup(client, "cfg-wf-missing@clinic.example.com", "Cfg Workflow Missing")
    rt = _signed_post(client, "/internal/agents/runtime-config",
                      {"organization_id": a["organization_id"], "agent_id": "ghost"}).json()
    assert rt["workflow"] is None and rt["tool_names"] == []


def test_put_config_accepts_enabled_tool_and_kb(client):
    a = signup(client, "cfg-valid@clinic.example.com", "Cfg Valid")
    hdr = auth_header(a["access_token"])
    aid = _agent(client, hdr)
    client.post("/v1/tools", json=_CAL_TOOL, headers=hdr)
    kb_id = client.post("/v1/knowledge-bases", json={"name": "FAQ"}, headers=hdr).json()["id"]

    put = client.put(
        f"/v1/agents/{aid}/config",
        json={"prompt": "hi", "tool_names": ["book_appointment"], "knowledge_base_id": kb_id},
        headers=hdr,
    )
    assert put.status_code == 200, put.text
    cfg = put.json()
    assert cfg["tool_names"] == ["book_appointment"]
    assert cfg["knowledge_base_id"] == kb_id


def test_put_config_rejects_unknown_tool(client):
    a = signup(client, "cfg-badtool@clinic.example.com", "Cfg BadTool")
    hdr = auth_header(a["access_token"])
    aid = _agent(client, hdr)
    resp = client.put(
        f"/v1/agents/{aid}/config",
        json={"prompt": "hi", "tool_names": ["does_not_exist"]},
        headers=hdr,
    )
    assert resp.status_code == 400
    assert resp.json()["detail"] == "unknown_or_disabled_tool:does_not_exist"


def test_put_config_rejects_unknown_kb(client):
    a = signup(client, "cfg-badkb@clinic.example.com", "Cfg BadKB")
    hdr = auth_header(a["access_token"])
    aid = _agent(client, hdr)
    resp = client.put(
        f"/v1/agents/{aid}/config",
        json={"prompt": "hi", "knowledge_base_id": "nope"},
        headers=hdr,
    )
    assert resp.status_code == 400
    assert resp.json()["detail"] == "unknown_knowledge_base"


def test_internal_runtime_config_returns_saved_config(client):
    a = signup(client, "cfg-int@clinic.example.com", "Cfg Int")
    org = a["organization_id"]
    hdr = auth_header(a["access_token"])
    aid = _agent(client, hdr)
    client.post("/v1/tools", json=_CAL_TOOL, headers=hdr)
    client.put(
        f"/v1/agents/{aid}/config",
        json={
            "prompt": "runtime prompt",
            "voice_settings": {"speaker": "aditya"},
            "model_settings": {"llm_model": "gpt-4o-mini"},
            "tool_names": ["book_appointment"],
            "knowledge_base_id": None,
        },
        headers=hdr,
    )

    resp = _signed_post(
        client, "/internal/agents/runtime-config", {"organization_id": org, "agent_id": aid}
    )
    assert resp.status_code == 200, resp.text
    cfg = resp.json()
    assert cfg["agent_id"] == aid
    assert cfg["prompt"] == "runtime prompt"
    assert cfg["voice_settings"] == {"speaker": "aditya"}
    assert cfg["model_settings"] == {"llm_model": "gpt-4o-mini"}
    assert cfg["tool_names"] == ["book_appointment"]
    assert cfg["knowledge_base_id"] is None


def test_internal_runtime_config_filters_disabled_tools(client):
    a = signup(client, "cfg-int-filter@clinic.example.com", "Cfg Int Filter")
    org = a["organization_id"]
    hdr = auth_header(a["access_token"])
    aid = _agent(client, hdr)
    tid = client.post("/v1/tools", json=_CAL_TOOL, headers=hdr).json()["id"]
    client.put(
        f"/v1/agents/{aid}/config",
        json={"prompt": "x", "tool_names": ["book_appointment"]},
        headers=hdr,
    )
    # Disabling the tool must drop it from what the runtime sees.
    client.patch(f"/v1/tools/{tid}", json={"enabled": False}, headers=hdr)

    cfg = _signed_post(
        client, "/internal/agents/runtime-config", {"organization_id": org, "agent_id": aid}
    ).json()
    assert cfg["tool_names"] == []


def test_internal_runtime_config_missing_agent_is_empty(client):
    a = signup(client, "cfg-int-missing@clinic.example.com", "Cfg Int Missing")
    org = a["organization_id"]
    resp = _signed_post(
        client, "/internal/agents/runtime-config", {"organization_id": org, "agent_id": "ghost"}
    )
    assert resp.status_code == 200, resp.text
    cfg = resp.json()
    assert cfg["prompt"] is None
    assert cfg["tool_names"] == [] and cfg["voice_settings"] == {}
    assert cfg["knowledge_base_id"] is None


def test_internal_runtime_config_rejects_bad_signature(client):
    resp = client.post(
        "/internal/agents/runtime-config",
        content=b'{"organization_id":"x","agent_id":"y"}',
        headers={"X-Signature": "deadbeef", "X-Timestamp": str(int(_time.time()))},
    )
    assert resp.status_code == 400



def test_a_voice_the_service_does_not_speak_is_refused(client):
    """"sophia" was saved, played nothing, and every call to the agent failed on its first word."""
    from tests.conftest import auth_header, signup
    a = signup(client, "voice-check@clinic.example.com", "Voice Check")
    hdr = auth_header(a["access_token"])
    agent_id = client.post("/v1/agents", json={"name": "Desk", "description": "Reception"}, headers=hdr).json()["id"]
    for bad in ("sophia", "anushka", 123, ["ritu"]):
        r = client.put(f"/v1/agents/{agent_id}/config", json={"voice_settings": {"speaker": bad}}, headers=hdr)
        assert r.status_code == 422, bad
    ok = client.put(f"/v1/agents/{agent_id}/config", json={"voice_settings": {"speaker": " Ritu "}}, headers=hdr)
    assert ok.status_code == 200 and ok.json()["voice_settings"]["speaker"] == "ritu"
