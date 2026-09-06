"""Cost is derived server-side from call usage at configured rates (ADR-0005).

Exercises the event ingress → call_service path: a call.ended event carrying a
usage block must produce a calls.cost_estimate computed from the tenant's
PricingConfig, not trusted from the event.
"""
import json
import time
import uuid

from app.config import get_settings
from app.pricing import PricingConfig
from app.pricing_repo import save_pricing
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


def _event(org, call_id, event_type, **payload):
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


# The 3-minute Hindi-call usage from the cost doc / cost-runtime tests.
_USAGE = {
    "stt_seconds": 180,
    "tts_characters": 1500,
    "llm_input_tokens": 3200,
    "llm_output_tokens": 240,
    "telephony_minutes": 3,
    "infra_minutes": 1,
    "tool_invocations": 1,
}


def test_cost_estimate_derived_from_usage_default_rates(client):
    a = signup(client, "cost-a@clinic.example.com", "Cost A")
    org = a["organization_id"]
    call_id = str(uuid.uuid4())

    _post_event(client, _event(org, call_id, "call.started"))
    assert _post_event(
        client, _event(org, call_id, "call.ended", status="completed", outcome="handled", usage=_USAGE)
    ).status_code == 202

    call = client.get(f"/v1/calls/{call_id}", headers=auth_header(a["access_token"])).json()
    # Default telephony 1.0/min + infra 0.5/min: 3.0 + 1.5(stt) + 4.5(tts)
    # + 0.09(llm in) + 0.02(llm out) + 0.2(tool) + 0.5(infra) ≈ 9.81
    assert 10.0 < call["cost_estimate"] < 10.15  # 3 min telephony + 1 min platform at 0.85 + STT/TTS/LLM/tool


def test_per_tenant_rate_override_changes_derived_cost(client):
    a = signup(client, "cost-b@clinic.example.com", "Cost B")
    org = a["organization_id"]

    # Persist a cheaper per-tenant STT rate; cost must reflect it (ADR-0005).
    session = client.app.state.session_factory()
    try:
        save_pricing(session, PricingConfig(stt_inr_per_hour=0.0), organization_id=org)
    finally:
        session.close()

    call_id = str(uuid.uuid4())
    _post_event(client, _event(org, call_id, "call.started"))
    _post_event(
        client, _event(org, call_id, "call.ended", status="completed", outcome="handled", usage=_USAGE)
    )

    call = client.get(f"/v1/calls/{call_id}", headers=auth_header(a["access_token"])).json()
    # With STT at 0, total drops by the 1.5 STT component → ≈ 8.31.
    assert 8.5 < call["cost_estimate"] < 8.65  # the same call with the tenant's free STT rate


def test_fallback_to_runtime_estimate_when_no_usage(client):
    a = signup(client, "cost-c@clinic.example.com", "Cost C")
    org = a["organization_id"]
    call_id = str(uuid.uuid4())

    _post_event(client, _event(org, call_id, "call.started"))
    body = _event(org, call_id, "call.ended", status="completed", outcome="handled")
    body["cost_estimate"] = 4.2  # legacy runtime-supplied estimate, no usage block
    _post_event(client, body)

    call = client.get(f"/v1/calls/{call_id}", headers=auth_header(a["access_token"])).json()
    assert call["cost_estimate"] == 4.2
