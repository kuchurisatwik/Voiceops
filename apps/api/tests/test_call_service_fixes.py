"""Call-service hardening: duplicate call.ended, tool metering, goals by name,
customer lookup, and signed bodies that carry a nonce."""
import json
import time
import uuid
from datetime import UTC, datetime, timedelta

from app.config import get_settings
from app.models import Call, CallEvent, Customer, Goal, GoalResult, Memory
from app.webhooks import compute_signature
from tests.conftest import auth_header, signup

_PHONE = "+919000000042"


def _signed(client, path, payload):
    body = json.dumps(payload).encode()
    ts = repr(time.time())  # sub-second -> unique signature per call (module-level replay cache)
    sig = compute_signature(get_settings().internal_event_secret, ts, body)
    return client.post(path, content=body,
                       headers={"Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts})


def _event(org, call_id, event_type, *, agent_id=None, from_number=_PHONE, **payload):
    return {"event_id": str(uuid.uuid4()), "organization_id": org, "call_id": call_id, "agent_id": agent_id,
            "from_number": from_number, "to_number": "+911140000000", "direction": "inbound",
            "event_type": event_type, "payload": payload}


def _post_event(client, event):
    resp = _signed(client, "/internal/events", event)
    assert resp.status_code == 202, resp.text
    return resp.json()


def _agent(client, hdr) -> str:
    return client.post("/v1/agents", json={"name": "Front Desk"}, headers=hdr).json()["id"]


# --- Duplicate call.ended -----------------------------------------------------

def test_second_call_ended_keeps_the_first_duration_and_outcome(client):
    a = signup(client, "dup-ended@clinic.example.com", "Dup Ended")
    org, hdr = a["organization_id"], auth_header(a["access_token"])
    call_id = f"room-{uuid.uuid4()}"
    _post_event(client, _event(org, call_id, "call.started"))
    _post_event(client, _event(org, call_id, "call.ended", status="completed", outcome="handled",
                               usage={"telephony_minutes": 1}))
    first = client.get(f"/v1/calls/{call_id}", headers=hdr).json()
    assert first["status"] == "completed" and first["duration_ms"] is not None and first["duration_ms"] < 60_000

    # Simulate the room-reuse bug: the call "started" an hour ago from the DB's point of view,
    # then a second call.ended arrives for the same call id.
    session = client.app.state.session_factory()
    try:
        call = session.get(Call, call_id)
        call.started_at = datetime.now(UTC) - timedelta(hours=1)
        first_ended_at = call.ended_at
        session.commit()
    finally:
        session.close()
    _post_event(client, _event(org, call_id, "call.ended", status="failed", outcome="dropped",
                               usage={"telephony_minutes": 60}))

    again = client.get(f"/v1/calls/{call_id}", headers=hdr).json()
    assert again["duration_ms"] == first["duration_ms"]  # not recomputed to ~3,600,000
    assert again["status"] == "completed" and again["outcome"] == "handled"
    assert again["cost_estimate"] == first["cost_estimate"]
    session = client.app.state.session_factory()
    try:
        call = session.get(Call, call_id)
        assert call.ended_at.replace(tzinfo=UTC) == first_ended_at.replace(tzinfo=UTC)
        # Both events are still on the timeline.
        n = session.query(CallEvent).filter(CallEvent.call_id == call_id, CallEvent.event_type == "call.ended").count()
        assert n == 2
    finally:
        session.close()


# --- Tool metering ------------------------------------------------------------

def _make_tool(client, hdr):
    client.post("/v1/tools", json={"name": "book_appointment", "kind": "calendar",
                                   "input_schema": {"required": ["date", "slot", "patient_phone"]}}, headers=hdr)


def _execute(client, org, call_id, arguments):
    return _signed(client, "/internal/tools/execute", {"organization_id": org, "tool_name": "book_appointment",
                                                        "arguments": arguments, "call_id": call_id}).json()


def _price_tools(client, org, rate=0.2):
    """Give this tenant a metered tool rate.

    Built-in tools are free by default - they write to our own database - so cost alone can no
    longer show how many invocations were counted. Pricing them for this tenant restores the
    signal and exercises the per-tenant override at the same time.
    """
    from app.pricing import DEFAULT_PRICING
    from app.pricing_repo import save_pricing

    session = client.app.state.session_factory()
    try:
        save_pricing(session, DEFAULT_PRICING.with_overrides(tool_inr_per_invocation=rate),
                     organization_id=org)
    finally:
        session.close()


def test_tool_invocations_are_metered_from_the_gateway_log_when_runtime_does_not_count(client):
    a = signup(client, "meter-tools@clinic.example.com", "Meter Tools")
    org, hdr = a["organization_id"], auth_header(a["access_token"])
    _make_tool(client, hdr)
    _price_tools(client, org)
    call_id = str(uuid.uuid4())
    _post_event(client, _event(org, call_id, "call.started"))
    ok = _execute(client, org, call_id, {"date": "2026-09-10", "slot": "9:00 AM", "patient_phone": "+919000000001"})
    failed = _execute(client, org, call_id, {"date": "2026-09-10"})  # missing arguments -> failed, still ran
    denied = _signed(client, "/internal/tools/execute", {"organization_id": org, "tool_name": "nope",
                                                          "arguments": {}, "call_id": call_id}).json()
    assert (ok["status"], failed["status"], denied["status"]) == ("succeeded", "failed", "denied")

    # No tool_invocations in the usage block -> 2 invocations (succeeded + failed) at INR 0.20 each.
    _post_event(client, _event(org, call_id, "call.ended", status="completed", outcome="handled",
                               usage={"telephony_minutes": 1}))
    call = client.get(f"/v1/calls/{call_id}", headers=hdr).json()
    assert abs(call["cost_estimate"] - (1.0 + 2 * 0.2)) < 1e-6


def test_explicit_tool_invocation_count_from_runtime_wins(client):
    a = signup(client, "meter-tools-2@clinic.example.com", "Meter Tools 2")
    org, hdr = a["organization_id"], auth_header(a["access_token"])
    _make_tool(client, hdr)
    _price_tools(client, org)
    call_id = str(uuid.uuid4())
    _post_event(client, _event(org, call_id, "call.started"))
    _execute(client, org, call_id, {"date": "2026-09-10", "slot": "9:00 AM", "patient_phone": "+919000000001"})
    _post_event(client, _event(org, call_id, "call.ended", status="completed", outcome="handled",
                               usage={"telephony_minutes": 1, "tool_invocations": 5}))
    call = client.get(f"/v1/calls/{call_id}", headers=hdr).json()
    assert abs(call["cost_estimate"] - (1.0 + 5 * 0.2)) < 1e-6


def test_tool_metering_is_scoped_to_the_call(client):
    a = signup(client, "meter-tools-3@clinic.example.com", "Meter Tools 3")
    org, hdr = a["organization_id"], auth_header(a["access_token"])
    _make_tool(client, hdr)
    other, mine = str(uuid.uuid4()), str(uuid.uuid4())
    _post_event(client, _event(org, other, "call.started"))
    _post_event(client, _event(org, mine, "call.started"))
    _execute(client, org, other, {"date": "2026-09-10", "slot": "9:00 AM", "patient_phone": "+919000000001"})
    _post_event(client, _event(org, mine, "call.ended", status="completed", outcome="handled",
                               usage={"telephony_minutes": 1}))
    call = client.get(f"/v1/calls/{mine}", headers=hdr).json()
    assert abs(call["cost_estimate"] - 1.0) < 1e-6


# --- goal.result by name --------------------------------------------------------

def test_goal_result_by_name_creates_the_goal_once_and_records_outcomes(client):
    a = signup(client, "goal-name@clinic.example.com", "Goal Name")
    org, hdr = a["organization_id"], auth_header(a["access_token"])
    agent_id = _agent(client, hdr)
    c1, c2 = str(uuid.uuid4()), str(uuid.uuid4())
    for call_id, achieved in ((c1, True), (c2, False)):
        _post_event(client, _event(org, call_id, "call.started", agent_id=agent_id))
        _post_event(client, _event(org, call_id, "goal.result", agent_id=agent_id, goal_name="appointment_booked",
                                   achieved=achieved, detail={"booking_id": "bkg_1"} if achieved else None))

    goals = client.get(f"/v1/goals?agent_id={agent_id}", headers=hdr).json()
    assert [g["name"] for g in goals] == ["appointment_booked"]
    r1 = client.get(f"/v1/calls/{c1}/goals", headers=hdr).json()
    r2 = client.get(f"/v1/calls/{c2}/goals", headers=hdr).json()
    assert len(r1) == 1 and r1[0]["achieved"] is True and r1[0]["goal_id"] == goals[0]["id"]
    assert len(r2) == 1 and r2[0]["achieved"] is False and r2[0]["goal_id"] == goals[0]["id"]
    session = client.app.state.session_factory()
    try:
        assert session.query(Goal).filter(Goal.organization_id == org).count() == 1
        assert session.query(GoalResult).filter(GoalResult.organization_id == org).count() == 2
    finally:
        session.close()


def test_goal_result_by_name_falls_back_to_the_calls_agent(client):
    a = signup(client, "goal-name-2@clinic.example.com", "Goal Name 2")
    org, hdr = a["organization_id"], auth_header(a["access_token"])
    agent_id = _agent(client, hdr)
    call_id = str(uuid.uuid4())
    _post_event(client, _event(org, call_id, "call.started", agent_id=agent_id))
    _post_event(client, _event(org, call_id, "goal.result", goal_name="faq_answered", achieved=True))
    assert [g["name"] for g in client.get(f"/v1/goals?agent_id={agent_id}", headers=hdr).json()] == ["faq_answered"]


def test_goal_result_by_name_never_attaches_to_a_foreign_or_unknown_agent(client):
    a = signup(client, "goal-name-a@clinic.example.com", "Goal Name A")
    b = signup(client, "goal-name-b@clinic.example.com", "Goal Name B")
    agent_a = _agent(client, auth_header(a["access_token"]))
    for agent_id in (agent_a, "ghost-agent"):
        call_id = str(uuid.uuid4())
        _post_event(client, _event(b["organization_id"], call_id, "call.started", agent_id=agent_id))
        _post_event(client, _event(b["organization_id"], call_id, "goal.result", agent_id=agent_id,
                                   goal_name="stolen", achieved=True))
        assert client.get(f"/v1/calls/{call_id}/goals", headers=auth_header(b["access_token"])).json() == []
    session = client.app.state.session_factory()
    try:
        assert session.query(Goal).filter(Goal.name == "stolen").count() == 0
    finally:
        session.close()


# --- Customer lookup ------------------------------------------------------------

def test_customer_lookup_returns_name_and_latest_facts(client):
    a = signup(client, "lookup@clinic.example.com", "Lookup")
    org = a["organization_id"]
    call_id = str(uuid.uuid4())
    _post_event(client, _event(org, call_id, "call.started"))
    session = client.app.state.session_factory()
    try:
        customer = session.query(Customer).filter(Customer.organization_id == org, Customer.phone == _PHONE).one()
        customer.name = "Ravi"
        base = datetime(2026, 9, 1, 10, 0, tzinfo=UTC)
        for i in range(7):
            session.add(Memory(organization_id=org, customer_id=customer.id, kind="fact", content=f"fact {i}",
                               created_at=base + timedelta(minutes=i)))
        session.commit()
        customer_id = customer.id
    finally:
        session.close()

    resp = _signed(client, "/internal/customers/lookup", {"organization_id": org, "phone": _PHONE})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"customer_id": customer_id, "name": "Ravi",
                           "facts": ["fact 6", "fact 5", "fact 4", "fact 3", "fact 2"]}


def test_customer_lookup_facts_come_from_memory_events(client):
    a = signup(client, "lookup-2@clinic.example.com", "Lookup 2")
    org = a["organization_id"]
    call_id = str(uuid.uuid4())
    _post_event(client, _event(org, call_id, "call.started"))
    _post_event(client, _event(org, call_id, "memory.record", kind="preference", content="Prefers mornings"))
    out = _signed(client, "/internal/customers/lookup", {"organization_id": org, "phone": _PHONE}).json()
    assert out["customer_id"] and out["name"] is None and out["facts"] == ["Prefers mornings"]


def test_customer_lookup_unknown_or_foreign_caller_is_empty(client):
    a = signup(client, "lookup-a@clinic.example.com", "Lookup A")
    b = signup(client, "lookup-b@clinic.example.com", "Lookup B")
    _post_event(client, _event(a["organization_id"], str(uuid.uuid4()), "call.started"))
    empty = {"customer_id": None, "name": None, "facts": []}
    assert _signed(client, "/internal/customers/lookup",
                   {"organization_id": a["organization_id"], "phone": "+910000000000"}).json() == empty
    # Tenant B asking about tenant A's caller learns nothing.
    assert _signed(client, "/internal/customers/lookup",
                   {"organization_id": b["organization_id"], "phone": _PHONE}).json() == empty


def test_customer_lookup_requires_a_valid_signature(client):
    body = json.dumps({"organization_id": "x", "phone": _PHONE}).encode()
    resp = client.post("/internal/customers/lookup", content=body,
                       headers={"X-Signature": "deadbeef", "X-Timestamp": str(int(time.time()))})
    assert resp.status_code == 400


# --- Signed bodies may carry a nonce -----------------------------------------------

def test_signed_internal_bodies_ignore_a_nonce_field(client):
    a = signup(client, "nonce@clinic.example.com", "Nonce")
    org, hdr = a["organization_id"], auth_header(a["access_token"])
    agent_id = _agent(client, hdr)
    _make_tool(client, hdr)
    kb_id = client.post("/v1/knowledge-bases", json={"name": "FAQ"}, headers=hdr).json()["id"]
    call_id = str(uuid.uuid4())
    nonce = {"nonce": uuid.uuid4().hex}

    assert _signed(client, "/internal/events", {**_event(org, call_id, "call.started"), **nonce}).status_code == 202
    assert _signed(client, "/internal/tools/execute", {
        "organization_id": org, "tool_name": "book_appointment", "call_id": call_id,
        "arguments": {"date": "2026-09-10", "slot": "9:00 AM", "patient_phone": "+919000000001"}, **nonce,
    }).json()["status"] == "succeeded"
    assert _signed(client, "/internal/knowledge/search", {
        "organization_id": org, "knowledge_base_id": kb_id, "query": "what are your hours?", "top_k": 3, **nonce,
    }).status_code == 200
    assert _signed(client, "/internal/agents/runtime-config",
                   {"organization_id": org, "agent_id": agent_id, **nonce}).status_code == 200
    assert _signed(client, "/internal/customers/lookup",
                   {"organization_id": org, "phone": _PHONE, **nonce}).status_code == 200
