"""Tool registry API (R2): create/list, dry-run via the gateway, RBAC, isolation."""
import uuid

from app.models import OrganizationMember, Role, User
from app.security import create_access_token, hash_password
from tests.conftest import auth_header, signup


def _viewer_token(client, org):
    session = client.app.state.session_factory()
    try:
        u = User(email=f"v-{uuid.uuid4().hex}@x.example.com", password_hash=hash_password("pw12345678"))
        session.add(u)
        session.flush()
        session.add(OrganizationMember(organization_id=org, user_id=u.id, role=Role.VIEWER.value))
        session.commit()
        return create_access_token(user_id=u.id, organization_id=org, role=Role.VIEWER.value)
    finally:
        session.close()


_CAL = {
    "name": "book_appointment", "kind": "calendar",
    "input_schema": {"required": ["date", "slot"]},
    "output_schema": {"properties": {"booking_id": {}, "confirmed": {}}},
    "cost_inr": 0.2,
}


def test_create_and_list_tool(client):
    a = signup(client, "tools-a@clinic.example.com", "Tools A")
    hdr = auth_header(a["access_token"])
    resp = client.post("/v1/tools", json=_CAL, headers=hdr)
    assert resp.status_code == 201, resp.text
    assert resp.json()["kind"] == "calendar"
    listed = client.get("/v1/tools", headers=hdr).json()
    assert len(listed) == 1 and listed[0]["name"] == "book_appointment"


def test_duplicate_tool_name_conflicts(client):
    a = signup(client, "tools-dup@clinic.example.com", "Tools Dup")
    hdr = auth_header(a["access_token"])
    client.post("/v1/tools", json=_CAL, headers=hdr)
    assert client.post("/v1/tools", json=_CAL, headers=hdr).status_code == 409


def test_test_endpoint_runs_through_gateway(client):
    a = signup(client, "tools-test@clinic.example.com", "Tools Test")
    hdr = auth_header(a["access_token"])
    tool_id = client.post("/v1/tools", json=_CAL, headers=hdr).json()["id"]

    # Valid args → succeeded booking.
    ok = client.post(f"/v1/tools/{tool_id}/test",
                     json={"arguments": {"date": "2026-09-05", "slot": "11:30"}}, headers=hdr)
    assert ok.status_code == 200
    body = ok.json()
    assert body["status"] == "succeeded" and body["output"]["confirmed"] is True

    # Missing required arg → validation failure surfaced by the gateway.
    bad = client.post(f"/v1/tools/{tool_id}/test",
                      json={"arguments": {"date": "2026-09-05"}}, headers=hdr)
    assert bad.json()["status"] == "failed" and "missing_arguments" in bad.json()["error"]


def test_create_requires_elevated_role(client):
    a = signup(client, "tools-rbac@clinic.example.com", "Tools RBAC")
    viewer = _viewer_token(client, a["organization_id"])
    resp = client.post("/v1/tools", json=_CAL, headers=auth_header(viewer))
    assert resp.status_code == 403


def test_tools_are_tenant_isolated(client):
    a = signup(client, "tools-i-a@clinic.example.com", "Tools IA")
    b = signup(client, "tools-i-b@clinic.example.com", "Tools IB")
    client.post("/v1/tools", json=_CAL, headers=auth_header(a["access_token"]))
    # Tenant B sees none of tenant A's tools.
    assert client.get("/v1/tools", headers=auth_header(b["access_token"])).json() == []
