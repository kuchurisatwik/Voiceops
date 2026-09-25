"""Control-plane regressions from the second review of 2026-09-25.

Insurers named "... Health Insurance" or "... Services" were set up as clinics (callers offered
appointments), eye institutes as sales lines; the console recommended a different business type from
the one calls ran with; and callers who asked for a call back that was never saved were counted as
"handled by the AI" on the Overview, with no alert.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from app.business_metrics import OUTCOME_CALLBACK_MISSED, business_overview, classify_outcome
from app.models import Agent, Call, CustomerRequest, ToolDefinition, ToolExecution
from app.role_templates import next_step_for, suggest_pack

INSURER_NOTES = ("SecureShield Insurance offers health, motor, travel and term life insurance. Health plans cover "
                 "hospitalization, day-care procedures and medical conditions. Motor plans cover accidental damage.")


@pytest.mark.parametrize("name, notes, pack", [
    ("SecureShield Health Insurance", INSURER_NOTES, "sales_office"),
    ("Star Health Insurance", "Cashless claims at 14,000 network hospitals.", "sales_office"),
    ("Sai Insurance Services", "", "sales_office"),
    ("Balaji Travel Services", "", "sales_office"),
    ("PolicyBazaar", "Compare insurance policies. Customer service and claims support.", "sales_office"),
    ("LV Prasad Eye Institute", "Eye hospital for cataract surgery. Our doctors see patients daily.", "clinic"),
    ("Asian Institute of Gastroenterology", "Hospital with clinics and doctors for digestive diseases.", "clinic"),
    ("Chaitanya Coaching Institute", "IIT JEE coaching classes.", "sales_office"),
    ("Aarogya Dental Care", "General dentistry and braces. We accept health insurance.", "clinic"),
    ("UrbanNest Furniture", "We sell sofas and coffee tables. Sofa repairs and hotels supplied.", "sales_office"),
    ("Hotel Saravana Bhavan", "South Indian meals and tiffin.", "restaurant"),
    ("Kumar Mobile Service Centre", "", "service_centre"),
    ("Sharma Plumbing Works", "", "service_centre"),
])
def test_the_business_type_comes_from_what_the_business_is(name, notes, pack):
    assert suggest_pack(notes, name=name) == pack


def test_spa_is_not_found_in_spare_nor_hospital_in_hospitalization():
    assert suggest_pack("", name="Spare Parts Depot") is None
    assert suggest_pack("Covers hospitalization.") is None


def test_role_packs_carry_the_next_step(client):
    from tests.conftest import auth_header, signup
    a = signup(client, "packs@insurer.example.com", "Star Health Insurance")
    packs = client.get("/v1/role-packs", headers=auth_header(a["access_token"])).json()
    steps = {p["key"]: p["next_step"] for p in packs}
    assert steps["sales_office"] == "callback" and steps["clinic"] == "book"


def test_the_console_recommendation_is_the_servers_choice(client):
    from tests.conftest import auth_header, signup
    a = signup(client, "suggest@insurer.example.com", "Star Health Insurance")
    hdr = auth_header(a["access_token"])
    agent_id = client.post("/v1/agents", json={"name": "Front Desk", "description": "Reception"},
                           headers=hdr).json()["id"]
    body = client.get(f"/v1/role-packs/suggested?agent_id={agent_id}", headers=hdr).json()
    assert body["pack"] == "sales_office" and next_step_for(body["pack"]) == "callback"
    assert client.get("/v1/role-packs/suggested?agent_id=nope", headers=hdr).status_code == 404


def test_a_callback_not_saved_is_its_own_outcome():
    class _C:
        status, outcome = "completed", "callback_not_taken"
    assert classify_outcome(_C()) == OUTCOME_CALLBACK_MISSED


def _call(db, org, agent_id, outcome, when):
    c = Call(organization_id=org, agent_id=agent_id, direction="inbound", status="completed", outcome=outcome,
             duration_ms=60000, cost_estimate=1.0, from_number="+919000000001", created_at=when,
             started_at=when, ended_at=when)
    db.add(c)
    db.flush()
    return c


def test_callbacks_not_saved_are_lost_calls_with_an_alert(db_session):
    org = "orgMissed"
    now = datetime(2026, 9, 3, 6, 30, tzinfo=UTC)
    agent = Agent(organization_id=org, name="Desk", status="active", created_by="u1")
    db_session.add(agent)
    db_session.flush()
    for i in range(3):
        _call(db_session, org, agent.id, "callback_not_taken", now - timedelta(hours=i + 1))
    _call(db_session, org, agent.id, "handled", now - timedelta(hours=5))
    db_session.commit()

    data = business_overview(db_session, org, "7d", now=now)
    assert data["business"]["callbacks_missed"] == 3
    assert sum(b["failed"] for b in data["timeseries"]["buckets"]) == 3, "not counted as handled by the AI"


def test_an_open_lead_is_a_caller_waiting_for_a_call(db_session):
    org = "orgLead"
    now = datetime(2026, 9, 3, 6, 30, tzinfo=UTC)
    agent = Agent(organization_id=org, name="Sales", status="active", created_by="u1")
    db_session.add(agent)
    db_session.flush()
    c1 = _call(db_session, org, agent.id, "completed", now - timedelta(hours=1))
    c2 = _call(db_session, org, agent.id, "completed", now - timedelta(hours=2))
    for name, call, ref, kind in (("take_message", c1, "CB-1", "callback"), ("create_lead", c2, "LD-1", "lead")):
        tool = ToolDefinition(organization_id=org, name=name, kind="record")
        db_session.add(tool)
        db_session.flush()
        db_session.add(ToolExecution(organization_id=org, tool_id=tool.id, call_id=call.id,
                                     idempotency_key=f"k-{ref}", status="succeeded", arguments_json="{}",
                                     output_json=json.dumps({"reference": ref})))
        db_session.add(CustomerRequest(organization_id=org, call_id=call.id, reference=ref, kind=kind,
                                       status="new"))
    db_session.commit()

    assert business_overview(db_session, org, "7d", now=now)["business"]["callbacks_requested"] == 2
    lead = db_session.query(CustomerRequest).filter_by(organization_id=org, reference="LD-1").one()
    lead.status = "done"
    db_session.commit()
    assert business_overview(db_session, org, "7d", now=now)["business"]["callbacks_requested"] == 1


def test_a_webhook_lead_is_the_crms_to_follow_up(db_session):
    org = "orgCrm"
    now = datetime(2026, 9, 3, 6, 30, tzinfo=UTC)
    agent = Agent(organization_id=org, name="Sales", status="active", created_by="u1")
    db_session.add(agent)
    db_session.flush()
    call = _call(db_session, org, agent.id, "completed", now - timedelta(hours=1))
    tool = ToolDefinition(organization_id=org, name="create_lead", kind="webhook")
    db_session.add(tool)
    db_session.flush()
    db_session.add(ToolExecution(organization_id=org, tool_id=tool.id, call_id=call.id, idempotency_key="k-w",
                                 status="succeeded", arguments_json="{}"))
    db_session.commit()
    assert business_overview(db_session, org, "7d", now=now)["business"]["callbacks_requested"] == 0
