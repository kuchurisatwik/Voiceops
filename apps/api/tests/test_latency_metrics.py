"""Latency analytics over turn.summary / call.config events (Performance page + call turns)."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from app.latency_metrics import TARGET_TTFA_MS, call_turns, latency_overview
from app.models import Agent, Call, CallEvent, ToolDefinition, ToolExecution


def _call(db, org, agent_id, when, call_id=None):
    c = Call(organization_id=org, agent_id=agent_id, direction="inbound", status="completed", outcome="handled",
             duration_ms=60000, cost_estimate=2.0, from_number="+919000000001", created_at=when,
             started_at=when, ended_at=when, **({"id": call_id} if call_id else {}))
    db.add(c)
    db.flush()
    return c


def _event(db, org, call, event_type, payload, when, latency_ms=None):
    db.add(CallEvent(organization_id=org, call_id=call.id, session_id="s1", event_type=event_type,
                     payload_json=json.dumps(payload), latency_ms=latency_ms, created_at=when))


def _turn(n, ttfa, *, ttft=350, transcript=250, ttfb=210, tools=None, config_key="cfgA", said="hours?"):
    tool_ms = sum(t["ms"] for t in (tools or []))
    return {"turn": n, "config_key": config_key, "caller_said": said, "ttfa_ms": ttfa,
            "transcript_delay_ms": transcript, "eou_ms": 320, "ttft_ms": ttft, "tts_ttfb_ms": ttfb,
            "tools": tools or [], "tool_ms": tool_ms, "reply_ms": 3000, "tokens_per_second": 17.0,
            "unattributed_ms": max(0, ttfa - 320 - ttft - ttfb - tool_ms)}


def test_latency_overview_percentiles_configs_agents_tools_and_slowest(db_session):
    org = "org-lat"
    now = datetime(2026, 9, 5, 10, 0, tzinfo=UTC)
    fast = Agent(organization_id=org, name="Front Desk", status="active", created_by="u1")
    slow = Agent(organization_id=org, name="Lead Qualifier", status="active", created_by="u1")
    db_session.add_all([fast, slow])
    db_session.flush()

    c1 = _call(db_session, org, fast.id, now - timedelta(days=1))
    c2 = _call(db_session, org, slow.id, now - timedelta(hours=2))
    cfg_a = {"config_key": "cfgA", "llm_model": "sarvam-105b-conversations", "tts_chunking": "clause"}
    cfg_b = {"config_key": "cfgB", "llm_model": "fast-model", "tts_chunking": "clause"}
    _event(db_session, org, c1, "call.config", cfg_a, now - timedelta(days=1))
    _event(db_session, org, c2, "call.config", cfg_b, now - timedelta(hours=2))
    t = now - timedelta(days=1)
    prefetch = [{"name": "knowledge_prefetch", "ms": 12, "error": False}]
    _event(db_session, org, c1, "turn.summary", _turn(1, 900, tools=prefetch), t)
    _event(db_session, org, c1, "turn.summary", _turn(2, 1100), t + timedelta(seconds=20))
    _event(db_session, org, c1, "turn.summary", _turn(3, 2600, ttft=1500, said="location?"), t + timedelta(seconds=40))
    t2 = now - timedelta(hours=2)
    _event(db_session, org, c2, "turn.summary", _turn(1, 700, ttft=200, config_key="cfgB"), t2)
    # A turn outside the 7-day window must not count.
    old = _call(db_session, org, fast.id, now - timedelta(days=20))
    _event(db_session, org, old, "turn.summary", _turn(1, 9000), now - timedelta(days=20))
    tool = ToolDefinition(organization_id=org, name="book_appointment", kind="calendar")
    db_session.add(tool)
    db_session.flush()
    db_session.add_all([
        ToolExecution(organization_id=org, tool_id=tool.id, call_id=c1.id, idempotency_key="k1", status="succeeded",
                      arguments_json="{}", latency_ms=80, created_at=t),
        ToolExecution(organization_id=org, tool_id=tool.id, call_id=c1.id, idempotency_key="k2", status="failed",
                      arguments_json="{}", latency_ms=400, created_at=t),
    ])
    db_session.commit()

    d = latency_overview(db_session, org, "7d", now=now)
    assert d["turns"] == 4 and d["calls"] == 2 and d["target_ms"] == TARGET_TTFA_MS
    assert d["ttfa"]["p50"] in (900, 1100) and d["ttfa"]["p95"] == 2600 and d["ttfa"]["max"] == 2600
    assert d["ttfa"]["under_target_pct"] == 50.0
    stage = {s["key"]: s for s in d["stages"]}
    assert stage["ttft_ms"]["p95"] == 1500 and stage["tool_ms"]["n"] == 4
    # per-agent: the fast agent's single quick turn sorts first
    assert d["by_agent"][0]["name"] == "Lead Qualifier" and d["by_agent"][0]["p50"] == 700
    assert d["by_agent"][1]["turns"] == 3
    # per-config: most recent first, with its snapshot attached
    assert d["by_config"][0]["config_key"] == "cfgB" and d["by_config"][0]["config"]["llm_model"] == "fast-model"
    assert d["by_config"][1]["turns"] == 3 and d["by_config"][1]["ttft_p50"] == 350
    models = {m["model"]: m for m in d["models"]}
    assert models["fast-model"]["ttft"]["p50"] == 200 and models["sarvam-105b-conversations"]["turns"] == 3
    tools = {(r["source"], r["name"]): r for r in d["tools"]}
    gateway = tools[("gateway", "book_appointment")]
    assert gateway["runs"] == 2 and gateway["failure_pct"] == 50.0
    assert tools[("worker", "knowledge_prefetch")]["p50"] == 12
    assert d["slowest"][0]["ttfa_ms"] == 2600 and d["slowest"][0]["caller_said"] == "location?"
    assert sum(b["turns"] for b in d["series"]) == 4
    # agent filter narrows every section
    only = latency_overview(db_session, org, "7d", agent_id=slow.id, now=now)
    assert only["turns"] == 1 and only["by_config"][0]["config_key"] == "cfgB" and only["tools"] == []


def test_call_turns_returns_ordered_turns_with_config(db_session):
    org = "org-turns"
    now = datetime(2026, 9, 5, 10, 0, tzinfo=UTC)
    agent = Agent(organization_id=org, name="Front Desk", status="active", created_by="u1")
    db_session.add(agent)
    db_session.flush()
    c = _call(db_session, org, agent.id, now)
    _event(db_session, org, c, "call.config", {"config_key": "cfgZ", "llm_model": "m"}, now)
    _event(db_session, org, c, "turn.summary", _turn(2, 1200, config_key="cfgZ"), now + timedelta(seconds=30))
    _event(db_session, org, c, "turn.summary", _turn(1, 800, config_key="cfgZ"), now + timedelta(seconds=10))
    db_session.commit()
    d = call_turns(db_session, org, c.id)
    assert [t["turn"] for t in d["turns"]] == [1, 2]
    assert d["config"]["llm_model"] == "m"
    assert d["summary"]["turns"] == 2 and d["summary"]["ttfa"]["under_target_pct"] == 50.0
    assert call_turns(db_session, "other-org", c.id)["turns"] == []


def test_latency_overview_is_empty_safe(db_session):
    d = latency_overview(db_session, "org-none", "30d")
    assert d["turns"] == 0 and d["ttfa"]["p50"] is None and d["by_config"] == [] and d["tools"] == []
    assert all(s["n"] == 0 for s in d["stages"])


def test_latency_endpoints_via_signed_events_and_tenant_scope(client):
    import time
    import uuid

    from app.config import get_settings
    from app.webhooks import compute_signature
    from tests.conftest import auth_header, signup

    def post(event):
        body = json.dumps(event).encode()
        ts = str(int(time.time()))
        sig = compute_signature(get_settings().internal_event_secret, ts, body)
        return client.post("/internal/events", content=body,
                           headers={"Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts})

    a = signup(client, "lat-a@clinic.example.com", "Lat A")
    b = signup(client, "lat-b@clinic.example.com", "Lat B")
    call_id = f"room-{uuid.uuid4()}"
    base = {"organization_id": a["organization_id"], "call_id": call_id, "session_id": "s1"}
    assert post({**base, "event_type": "call.started", "payload": {}}).status_code == 202
    cfg = {"config_key": "k1", "llm_model": "m"}
    assert post({**base, "event_type": "call.config", "payload": cfg}).status_code == 202
    turn = {**base, "event_type": "turn.summary", "payload": _turn(1, 950, config_key="k1"), "latency_ms": 950}
    assert post(turn).status_code == 202

    d = client.get("/v1/analytics/latency?range=7d", headers=auth_header(a["access_token"])).json()
    assert d["turns"] == 1 and d["ttfa"]["p50"] == 950 and d["by_config"][0]["config"]["llm_model"] == "m"
    t = client.get(f"/v1/calls/{call_id}/turns", headers=auth_header(a["access_token"])).json()
    assert t["summary"]["turns"] == 1 and t["config"]["config_key"] == "k1"
    # another tenant sees nothing, and cannot open the call
    assert client.get("/v1/analytics/latency", headers=auth_header(b["access_token"])).json()["turns"] == 0
    assert client.get(f"/v1/calls/{call_id}/turns", headers=auth_header(b["access_token"])).status_code == 404
    assert client.get("/v1/analytics/latency?range=1y", headers=auth_header(a["access_token"])).status_code == 422


def test_voice_turn_completed_is_read_like_turn_summary(db_session):
    org = "org-engine"
    now = datetime(2026, 9, 5, 10, 0, tzinfo=UTC)
    agent = Agent(organization_id=org, name="Front Desk", status="active", created_by="u1")
    db_session.add(agent)
    db_session.flush()
    c = _call(db_session, org, agent.id, now)
    _event(db_session, org, c, "call.config", {"config_key": "cfgE", "llm_model": "m"}, now - timedelta(minutes=3))
    legacy = _turn(1, 800, config_key="cfgE")
    rich = {**_turn(2, 1900, ttft=1200, config_key="cfgE", said="book tomorrow 4 pm"),
            "intent": "book_appointment", "state": "collecting_slots", "routing_strategy": "fast_llm",
            "bottleneck": "ttft_ms", "cost_inr": 0.42,
            "stages": [{"name": "llm", "ms": 1200}, {"name": "tts", "ms": 210}]}
    _event(db_session, org, c, "turn.summary", legacy, now - timedelta(minutes=2))
    _event(db_session, org, c, "voice.turn.completed", rich, now - timedelta(minutes=1))
    db_session.commit()

    d = call_turns(db_session, org, c.id)
    assert [t["turn"] for t in d["turns"]] == [1, 2] and d["summary"]["turns"] == 2
    assert d["summary"]["ttfa"]["under_target_pct"] == 50.0
    t1, t2 = d["turns"]
    # The engine fields are always present: None on a legacy turn, populated on the new event.
    assert (t1["intent"], t1["state"], t1["bottleneck"]) == (None, None, None)
    assert t1["event_type"] == "turn.summary" and t2["event_type"] == "voice.turn.completed"
    assert (t2["intent"], t2["state"], t2["bottleneck"]) == ("book_appointment", "collecting_slots", "ttft_ms")
    assert t2["routing_strategy"] == "fast_llm" and t2["cost_inr"] == 0.42 and len(t2["stages"]) == 2

    o = latency_overview(db_session, org, "7d", now=now)
    assert o["turns"] == 2 and o["calls"] == 1 and o["ttfa"]["max"] == 1900
    assert o["by_config"][0]["config_key"] == "cfgE" and o["by_config"][0]["turns"] == 2
    slowest = o["slowest"]
    assert slowest[0]["ttfa_ms"] == 1900 and slowest[0]["intent"] == "book_appointment"
    assert slowest[0]["state"] == "collecting_slots" and slowest[0]["bottleneck"] == "ttft_ms"
    assert slowest[1]["ttfa_ms"] == 800 and slowest[1]["intent"] is None and "bottleneck" in slowest[1]
