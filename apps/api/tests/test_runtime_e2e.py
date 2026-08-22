"""End-to-end (mock) runtime → control plane path (R1).

Drives the streaming CallSession from apps/runtime and publishes its signed
events into the control-plane TestClient. Proves the R1 exit path with mocks:
disclosure + two-way conversation persist, transcript carries language, cost is
derived from usage at configured rates, and the call is correlated by IDs.

Requires the voiceops-runtime package to be importable (installed editable into
the API venv). If it is not installed, the test is skipped rather than failing.
"""
import json
import time

import pytest

from app.config import get_settings
from app.webhooks import compute_signature
from tests.conftest import auth_header, signup

runtime = pytest.importorskip("voiceops_runtime.session")
from voiceops_runtime.providers import Language, MockLLM, MockSTT, MockTelephony, MockTTS  # noqa: E402
from voiceops_runtime.session import CallSession  # noqa: E402


class SigningPublisher:
    """Signs events and posts them to the control-plane TestClient."""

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


def _drive_call(client, org, language, turns):
    session = CallSession(
        organization_id=org,
        agent_id="agent-e2e",
        from_number="+919000000001",
        to_number="+911140000000",
        stt=MockSTT(turns),
        llm=MockLLM(),
        tts=MockTTS(),
        telephony=MockTelephony(),
        publisher=SigningPublisher(client, get_settings().internal_event_secret),
        greeting_language=language,
    )
    return session.run()


def test_mock_call_persists_with_transcript_and_derived_cost(client):
    a = signup(client, "e2e-en@clinic.example.com", "E2E EN")
    org = a["organization_id"]
    turns = [("what are your opening hours", "en-IN"), ("thanks bye", "en-IN")]

    call_id = _drive_call(client, org, Language.INDIAN_ENGLISH.value, turns)

    # Call is persisted, completed, disclosure recorded, and cost derived (> 0).
    call = client.get(f"/v1/calls/{call_id}", headers=auth_header(a["access_token"])).json()
    assert call["status"] == "completed"
    assert call["disclosure_played"] is True
    assert call["cost_estimate"] is not None and call["cost_estimate"] > 0

    # Transcript persisted and retrievable.
    tr = client.get(f"/v1/calls/{call_id}/transcript", headers=auth_header(a["access_token"]))
    assert tr.status_code == 200
    assert tr.json()["language"] in {"en-IN", "en"}


def test_mock_hindi_call_end_to_end(client):
    a = signup(client, "e2e-hi@clinic.example.com", "E2E HI")
    org = a["organization_id"]
    turns = [("clinic kitne baje khula rehta hai", "hi"), ("dhanyavaad bye", "hi")]

    call_id = _drive_call(client, org, Language.HINDI.value, turns)

    call = client.get(f"/v1/calls/{call_id}", headers=auth_header(a["access_token"])).json()
    assert call["status"] == "completed"
    # Transcript contains a Hindi-tagged caller segment.
    tr = client.get(f"/v1/calls/{call_id}/transcript", headers=auth_header(a["access_token"])).json()
    segments = json.loads(tr["segments_json"])
    assert any(s.get("language") == "hi" and s["speaker"] == "caller" for s in segments)


def test_mock_call_is_tenant_isolated(client):
    a = signup(client, "e2e-a@clinic.example.com", "E2E A")
    b = signup(client, "e2e-b@clinic.example.com", "E2E B")
    call_id = _drive_call(client, a["organization_id"], Language.INDIAN_ENGLISH.value,
                          [("hours?", "en-IN"), ("bye", "en-IN")])

    # Tenant B cannot see tenant A's call.
    assert client.get(f"/v1/calls/{call_id}", headers=auth_header(b["access_token"])).status_code == 404
