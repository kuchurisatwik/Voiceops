"""Full-platform end-to-end journey (R4 acceptance).

Walks a single tenant through the entire product surface in one test and asserts
each stage, proving the pieces fit together:

  signup -> provision number -> create agent -> deploy (bind number, activate)
  -> knowledge base + document ingest + retrieval
  -> tool registry + gateway dry-run
  -> goal definition
  -> drive a live (mock-provider) streaming call through the signed event ingress
  -> analytics overview + routing read models reflect the call
  -> operator dashboard is served

Uses mock providers (STT/LLM/TTS/telephony) so it runs anywhere; the same signed
event path is exercised end to end. If the runtime package is not importable the
call-driving portion is skipped, but the control-plane journey still runs.
"""
import json
import time

import pytest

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


class _SigningPublisher:
    """Signs runtime events and posts them to the control-plane TestClient."""

    def __init__(self, client, secret: str) -> None:
        self._client = client
        self._secret = secret

    def publish(self, event: dict) -> dict:
        body = json.dumps(event).encode()
        ts = str(int(time.time()))
        sig = compute_signature(self._secret, ts, body)
        resp = self._client.post(
            "/internal/events",
            content=body,
            headers={"Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts},
        )
        assert resp.status_code == 202, resp.text
        return resp.json()


def test_full_platform_journey(client):
    # 1. Signup -> owner token scoped to a fresh organization.
    account = signup(client, "owner@journey.example.com", "Journey Clinic")
    hdr = auth_header(account["access_token"])
    org = account["organization_id"]

    # 2. Provision a phone number.
    number = client.post(
        "/v1/phone-numbers",
        json={"provider": "mock", "number": "+911140000000"},
        headers=hdr,
    )
    assert number.status_code == 201, number.text
    number_id = number.json()["id"]

    # 3. Create an agent.
    agent = client.post(
        "/v1/agents",
        json={"name": "Front Desk", "description": "Clinic receptionist"},
        headers=hdr,
    )
    assert agent.status_code == 201, agent.text
    agent_id = agent.json()["id"]

    # 4. Deploy the agent: snapshots a version, binds the number, activates.
    deploy = client.post(
        f"/v1/agents/{agent_id}/deploy",
        json={"phone_number_id": number_id},
        headers=hdr,
    )
    assert deploy.status_code == 200, deploy.text
    assert deploy.json()["status"] == "active"
    assert deploy.json()["version"] >= 1

    # 5. Knowledge base + document ingest + retrieval.
    kb = client.post(
        "/v1/knowledge-bases",
        json={"name": "Clinic FAQ", "agent_id": agent_id},
        headers=hdr,
    )
    assert kb.status_code == 201, kb.text
    kb_id = kb.json()["id"]

    doc = client.post(
        f"/v1/knowledge-bases/{kb_id}/documents",
        json={
            "title": "Opening hours",
            "text": "The clinic is open Monday to Saturday from 9 AM to 8 PM. "
                    "We are closed on Sundays and national holidays.",
        },
        headers=hdr,
    )
    assert doc.status_code == 201, doc.text
    assert doc.json()["status"] == "ready"

    search = client.post(
        f"/v1/knowledge-bases/{kb_id}/search",
        json={"query": "what are your opening hours", "top_k": 3},
        headers=hdr,
    )
    assert search.status_code == 200, search.text
    assert len(search.json()) >= 1  # retrieval returned grounded chunks

    # 6. Tool registry + gateway dry-run.
    tool = client.post("/v1/tools", json=_CAL_TOOL, headers=hdr)
    assert tool.status_code == 201, tool.text
    tool_id = tool.json()["id"]
    dry_run = client.post(
        f"/v1/tools/{tool_id}/test",
        json={"arguments": {"date": "2026-09-05", "slot": "11:30"}},
        headers=hdr,
    )
    assert dry_run.status_code == 200
    assert dry_run.json()["status"] == "succeeded"

    # 7. Define a goal for the agent.
    goal = client.post(
        "/v1/goals",
        json={"agent_id": agent_id, "name": "book_appointment", "description": "Book a slot"},
        headers=hdr,
    )
    assert goal.status_code == 201, goal.text

    # 8. Drive a real streaming call (mock providers) through the signed ingress.
    session_mod = pytest.importorskip("voiceops_runtime.session")
    from voiceops_runtime.providers import (
        Language,
        MockLLM,
        MockSTT,
        MockTelephony,
        MockTTS,
    )

    turns = [("what are your opening hours", "en-IN"), ("thanks bye", "en-IN")]
    call_session = session_mod.CallSession(
        organization_id=org,
        agent_id=agent_id,
        from_number="+919000000001",
        to_number="+911140000000",
        stt=MockSTT(turns),
        llm=MockLLM(),
        tts=MockTTS(),
        telephony=MockTelephony(),
        publisher=_SigningPublisher(client, get_settings().internal_event_secret),
        greeting_language=Language.INDIAN_ENGLISH.value,
    )
    call_id = call_session.run()

    # Call persisted, completed, disclosure recorded, cost derived server-side.
    call = client.get(f"/v1/calls/{call_id}", headers=hdr).json()
    assert call["status"] == "completed"
    assert call["disclosure_played"] is True
    assert call["cost_estimate"] is not None and call["cost_estimate"] > 0

    events = client.get(f"/v1/calls/{call_id}/events", headers=hdr)
    assert events.status_code == 200 and len(events.json()) > 0

    # 9. Analytics read models reflect the call.
    overview = client.get("/v1/analytics/overview", headers=hdr).json()
    assert overview["call_count"] >= 1
    assert overview["total_cost_inr"] > 0

    routing = client.get("/v1/analytics/routing", headers=hdr).json()
    assert routing["total_turns"] >= 1

    # 10. Operator console SPA is served (same-origin), and /dashboard redirects to it.
    shell = client.get("/app/")
    assert shell.status_code == 200
    assert "<title>VoiceOps</title>" in shell.text
    assert client.get("/dashboard", follow_redirects=False).status_code in (307, 308)
