"""Phone numbers: the entry points callers dial, and who answers them.

A number is only useful when it is attached to an agent, and a number taken out of service must
stop answering without erasing the calls it already took.
"""
from __future__ import annotations

from tests.conftest import auth_header, signup


def _agent(client, headers, name="Front Desk"):
    resp = client.post("/v1/agents", json={"name": name}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_provision_assign_and_release(client):
    account = signup(client, "numbers@clinic.example.com", "Numbers Clinic")
    headers = auth_header(account["access_token"])
    agent = _agent(client, headers)

    created = client.post("/v1/phone-numbers", json={"provider": "exotel", "number": "+911140000000"},
                          headers=headers)
    assert created.status_code == 201, created.text
    number = created.json()
    # A new number answers nothing until an agent is put behind it.
    assert number["status"] == "available" and number["agent_id"] is None

    assigned = client.post(f"/v1/phone-numbers/{number['id']}/assign?agent_id={agent['id']}", headers=headers)
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["status"] == "assigned" and assigned.json()["agent_id"] == agent["id"]

    # Moving a number to another agent is a re-assign, not a second number.
    other = _agent(client, headers, "After hours")
    moved = client.post(f"/v1/phone-numbers/{number['id']}/assign?agent_id={other['id']}", headers=headers)
    assert moved.json()["agent_id"] == other["id"]
    assert len(client.get("/v1/phone-numbers", headers=headers).json()) == 1

    released = client.post(f"/v1/phone-numbers/{number['id']}/release", headers=headers)
    assert released.status_code == 200, released.text
    assert released.json()["status"] == "released" and released.json()["agent_id"] is None
    # The row stays, so the calls it took still point at something real.
    assert [n["id"] for n in client.get("/v1/phone-numbers", headers=headers).json()] == [number["id"]]


def test_a_number_cannot_be_pointed_at_another_tenants_agent(client):
    mine = signup(client, "mine@clinic.example.com", "Mine")
    theirs = signup(client, "theirs@clinic.example.com", "Theirs")
    my_headers = auth_header(mine["access_token"])
    their_agent = _agent(client, auth_header(theirs["access_token"]), "Their Desk")
    number = client.post("/v1/phone-numbers", json={"provider": "exotel", "number": "+911140000001"},
                         headers=my_headers).json()

    resp = client.post(f"/v1/phone-numbers/{number['id']}/assign?agent_id={their_agent['id']}", headers=my_headers)
    assert resp.status_code == 404


def test_release_and_assign_are_owner_side_actions(client):
    account = signup(client, "viewer-numbers@clinic.example.com", "Viewer Numbers")
    headers = auth_header(account["access_token"])
    number = client.post("/v1/phone-numbers", json={"provider": "mock", "number": "+911140000002"},
                         headers=headers).json()
    assert client.post(f"/v1/phone-numbers/{number['id']}/release").status_code == 401
    assert client.post("/v1/phone-numbers/unknown-id/release", headers=headers).status_code == 404


def test_releasing_is_recorded_in_the_activity_log(client):
    account = signup(client, "audit-numbers@clinic.example.com", "Audit Numbers")
    headers = auth_header(account["access_token"])
    number = client.post("/v1/phone-numbers", json={"provider": "mock", "number": "+911140000003"},
                         headers=headers).json()
    client.post(f"/v1/phone-numbers/{number['id']}/release", headers=headers)

    session = client.app.state.session_factory()
    try:
        from app.models import AuditLog
        actions = [a.action for a in session.query(AuditLog)
                   .filter(AuditLog.organization_id == account["organization_id"]).all()]
    finally:
        session.close()
    assert "phone_number.provision" in actions and "phone_number.release" in actions


def test_adding_the_same_number_twice_is_explained_not_a_crash(client):
    account = signup(client, "dupe-numbers@clinic.example.com", "Dupe Numbers")
    headers = auth_header(account["access_token"])
    body = {"provider": "exotel", "number": "+911140000009"}
    first = client.post("/v1/phone-numbers", json=body, headers=headers)
    assert first.status_code == 201

    again = client.post("/v1/phone-numbers", json=body, headers=headers)
    assert again.status_code == 409
    assert "already" in again.json()["detail"].lower()

    # A released number can be put back into service by adding it again — no duplicate row.
    client.post(f"/v1/phone-numbers/{first.json()['id']}/release", headers=headers)
    back = client.post("/v1/phone-numbers", json=body, headers=headers)
    assert back.status_code == 201 and back.json()["id"] == first.json()["id"]
    assert back.json()["status"] == "available"
    assert len(client.get("/v1/phone-numbers", headers=headers).json()) == 1


def test_another_tenant_may_hold_the_same_number(client):
    a = signup(client, "tenant-a@clinic.example.com", "Tenant A")
    b = signup(client, "tenant-b@clinic.example.com", "Tenant B")
    body = {"provider": "exotel", "number": "+911140000010"}
    assert client.post("/v1/phone-numbers", json=body, headers=auth_header(a["access_token"])).status_code == 201
    assert client.post("/v1/phone-numbers", json=body, headers=auth_header(b["access_token"])).status_code == 201
