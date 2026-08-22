"""Analytics API (R4): overview + routing aggregations, tenant-scoped."""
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
    return client.post("/internal/events", content=body,
                       headers={"Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts})


def _ev(org, call_id, et, **payload):
    return {"event_id": str(uuid.uuid4()), "organization_id": org, "call_id": call_id,
            "agent_id": None, "from_number": "+919000000001", "to_number": "+911140000000",
            "direction": "inbound", "event_type": et, "payload": payload}


def _seed_call(client, org, usage=None):
    call_id = str(uuid.uuid4())
    _post(client, _ev(org, call_id, "call.started"))
    _post(client, _ev(org, call_id, "intent.detected", routing_strategy="deterministic"))
    _post(client, {**_ev(org, call_id, "tts.first_audio"), "latency_ms": 120})
    _post(client, _ev(org, call_id, "intent.detected", routing_strategy="fast_llm"))
    _post(client, _ev(org, call_id, "intent.detected", routing_strategy="deterministic"))
    ended = _ev(org, call_id, "call.ended", status="completed", outcome="handled",
                usage=usage or {"stt_seconds": 60, "tts_characters": 400, "telephony_minutes": 1, "infra_minutes": 1})
    _post(client, ended)
    return call_id


def test_overview_aggregates_calls_cost_and_ttfa(client):
    a = signup(client, "an-a@clinic.example.com", "AN A")
    org = a["organization_id"]
    _seed_call(client, org)
    _seed_call(client, org)
    ov = client.get("/v1/analytics/overview", headers=auth_header(a["access_token"])).json()
    assert ov["call_count"] == 2
    assert ov["outcomes"].get("handled") == 2
    assert ov["total_cost_inr"] > 0
    assert ov["ttfa_ms_p50"] == 120 and ov["ttfa_ms_p95"] == 120


def test_routing_distribution_and_llm_skip(client):
    a = signup(client, "an-b@clinic.example.com", "AN B")
    org = a["organization_id"]
    _seed_call(client, org)  # 2 deterministic + 1 fast_llm per call
    r = client.get("/v1/analytics/routing", headers=auth_header(a["access_token"])).json()
    assert r["total_turns"] == 3
    assert r["strategy_counts"]["deterministic"] == 2
    assert r["llm_turns"] == 1
    assert r["llm_skip_pct"] == round(2 / 3 * 100, 1)


def test_analytics_is_tenant_scoped(client):
    a = signup(client, "an-i-a@clinic.example.com", "AN IA")
    b = signup(client, "an-i-b@clinic.example.com", "AN IB")
    _seed_call(client, a["organization_id"])
    # Tenant B sees none of A's calls.
    ov = client.get("/v1/analytics/overview", headers=auth_header(b["access_token"])).json()
    assert ov["call_count"] == 0
    assert client.get("/v1/analytics/routing", headers=auth_header(b["access_token"])).json()["total_turns"] == 0
