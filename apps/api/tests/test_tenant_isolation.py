"""The Phase 0 guardrail: prove tenant A cannot access tenant B's data.

This maps to risk R-01 (Critical) and MVP acceptance criterion AC-8. If any
assertion here fails, the build must not ship.
"""
from tests.conftest import auth_header, signup


def test_cross_tenant_agent_get_returns_404(client):
    tenant_a = signup(client, "owner_a@clinic-a.example.com", "Clinic A")
    tenant_b = signup(client, "owner_b@clinic-b.example.com", "Clinic B")

    # Tenant A creates an agent.
    created = client.post(
        "/v1/agents",
        json={"name": "A's Front Desk", "description": "handles bookings"},
        headers=auth_header(tenant_a["access_token"]),
    )
    assert created.status_code == 201, created.text
    agent_id = created.json()["id"]
    assert created.json()["organization_id"] == tenant_a["organization_id"]

    # Tenant B tries to read Tenant A's agent by ID -> 404 (no existence leak).
    stolen = client.get(f"/v1/agents/{agent_id}", headers=auth_header(tenant_b["access_token"]))
    assert stolen.status_code == 404

    # Tenant A can read its own agent.
    own = client.get(f"/v1/agents/{agent_id}", headers=auth_header(tenant_a["access_token"]))
    assert own.status_code == 200


def test_cross_tenant_list_is_isolated(client):
    tenant_a = signup(client, "a@clinic-a.example.com", "Clinic A")
    tenant_b = signup(client, "b@clinic-b.example.com", "Clinic B")

    client.post(
        "/v1/agents",
        json={"name": "A agent"},
        headers=auth_header(tenant_a["access_token"]),
    )

    # Tenant B's list must be empty; it can never see Tenant A's agents.
    b_list = client.get("/v1/agents", headers=auth_header(tenant_b["access_token"]))
    assert b_list.status_code == 200
    assert b_list.json() == []

    a_list = client.get("/v1/agents", headers=auth_header(tenant_a["access_token"]))
    assert len(a_list.json()) == 1


def test_cross_tenant_version_creation_blocked(client):
    tenant_a = signup(client, "a2@clinic-a.example.com", "Clinic A")
    tenant_b = signup(client, "b2@clinic-b.example.com", "Clinic B")

    created = client.post(
        "/v1/agents",
        json={"name": "A agent"},
        headers=auth_header(tenant_a["access_token"]),
    )
    agent_id = created.json()["id"]

    # Tenant B cannot create a version on Tenant A's agent.
    resp = client.post(
        f"/v1/agents/{agent_id}/versions", headers=auth_header(tenant_b["access_token"])
    )
    assert resp.status_code == 404


def test_organization_id_cannot_be_spoofed_via_body(client):
    """Even if a client sends organization_id in the body, it is ignored: the
    tenant is always taken from the token."""
    tenant_a = signup(client, "a3@clinic-a.example.com", "Clinic A")
    tenant_b = signup(client, "b3@clinic-b.example.com", "Clinic B")

    created = client.post(
        "/v1/agents",
        json={"name": "spoof attempt", "organization_id": tenant_b["organization_id"]},
        headers=auth_header(tenant_a["access_token"]),
    )
    assert created.status_code == 201
    # The agent belongs to A (from token), not B (from body).
    assert created.json()["organization_id"] == tenant_a["organization_id"]
