"""Goal + outcome tracking (R2): define goals, record per-call results, isolation."""
import json
import time
import uuid

from app.config import get_settings
from app.webhooks import compute_signature
from tests.conftest import auth_header, signup


def _agent(client, token):
    return client.post("/v1/agents", json={"name": "Front Desk"}, headers=auth_header(token)).json()["id"]


def _signed_event(client, event):
    body = json.dumps(event).encode()
    ts = str(int(time.time()))
    sig = compute_signature(get_settings().internal_event_secret, ts, body)
    return client.post("/internal/events", content=body,
                       headers={"Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts})


def test_create_and_list_goal(client):
    a = signup(client, "goals-a@clinic.example.com", "Goals A")
    hdr = auth_header(a["access_token"])
    agent_id = _agent(client, a["access_token"])
    resp = client.post("/v1/goals", json={"agent_id": agent_id, "name": "appointment_booked"}, headers=hdr)
    assert resp.status_code == 201, resp.text
    goals = client.get(f"/v1/goals?agent_id={agent_id}", headers=hdr).json()
    assert len(goals) == 1 and goals[0]["name"] == "appointment_booked"


def test_goal_result_recorded_from_signed_event(client):
    a = signup(client, "goals-b@clinic.example.com", "Goals B")
    hdr = auth_header(a["access_token"])
    org = a["organization_id"]
    agent_id = _agent(client, a["access_token"])
    goal_id = client.post("/v1/goals", json={"agent_id": agent_id, "name": "appointment_booked"},
                          headers=hdr).json()["id"]
    call_id = str(uuid.uuid4())

    base = {"organization_id": org, "call_id": call_id, "agent_id": agent_id,
            "from_number": "+919000000001", "to_number": "+911140000000", "direction": "inbound"}
    _signed_event(client, {**base, "event_id": str(uuid.uuid4()), "event_type": "call.started", "payload": {}})
    _signed_event(client, {**base, "event_id": str(uuid.uuid4()), "event_type": "goal.result",
                           "payload": {"goal_id": goal_id, "achieved": True, "detail": {"booking_id": "bkg_1"}}})

    results = client.get(f"/v1/calls/{call_id}/goals", headers=hdr).json()
    assert len(results) == 1
    assert results[0]["achieved"] is True and results[0]["goal_id"] == goal_id


def test_goal_result_ignored_for_foreign_goal(client):
    # A goal.result referencing another tenant's goal must not be recorded.
    a = signup(client, "goals-x@clinic.example.com", "Goals X")
    b = signup(client, "goals-y@clinic.example.com", "Goals Y")
    agent_a = _agent(client, a["access_token"])
    goal_a = client.post("/v1/goals", json={"agent_id": agent_a, "name": "g"},
                         headers=auth_header(a["access_token"])).json()["id"]

    call_id = str(uuid.uuid4())
    # Tenant B emits an event referencing tenant A's goal_id.
    base = {"organization_id": b["organization_id"], "call_id": call_id, "agent_id": None,
            "from_number": "+919000000001", "to_number": "+911140000000", "direction": "inbound"}
    _signed_event(client, {**base, "event_id": str(uuid.uuid4()), "event_type": "call.started", "payload": {}})
    _signed_event(client, {**base, "event_id": str(uuid.uuid4()), "event_type": "goal.result",
                           "payload": {"goal_id": goal_a, "achieved": True}})

    # No result recorded for B's call (foreign goal rejected).
    assert client.get(f"/v1/calls/{call_id}/goals", headers=auth_header(b["access_token"])).json() == []


def test_create_goal_requires_owned_agent(client):
    a = signup(client, "goals-c@clinic.example.com", "Goals C")
    b = signup(client, "goals-d@clinic.example.com", "Goals D")
    agent_b = _agent(client, b["access_token"])
    # Tenant A cannot attach a goal to tenant B's agent.
    resp = client.post("/v1/goals", json={"agent_id": agent_b, "name": "g"},
                       headers=auth_header(a["access_token"]))
    assert resp.status_code == 404


def test_delete_goal(client):
    from tests.conftest import auth_header, signup
    a = signup(client, "goal-del@clinic.example.com", "Goal Del")
    hdr = auth_header(a["access_token"])
    aid = client.post("/v1/agents", json={"name": "A"}, headers=hdr).json()["id"]
    gid = client.post("/v1/goals", json={"agent_id": aid, "name": "book"}, headers=hdr).json()["id"]
    assert client.delete("/v1/goals/" + gid, headers=hdr).status_code == 204
    assert client.delete("/v1/goals/" + gid, headers=hdr).status_code == 404


def test_delete_goal_tenant_isolated(client):
    from tests.conftest import auth_header, signup
    a = signup(client, "goal-iso-a@clinic.example.com", "Goal Iso A")
    b = signup(client, "goal-iso-b@clinic.example.com", "Goal Iso B")
    aid = client.post("/v1/agents", json={"name": "A"}, headers=auth_header(a["access_token"])).json()["id"]
    gid = (
        client.post("/v1/goals", json={"agent_id": aid, "name": "book"},
                    headers=auth_header(a["access_token"])).json()["id"]
    )
    assert client.delete("/v1/goals/" + gid, headers=auth_header(b["access_token"])).status_code == 404
