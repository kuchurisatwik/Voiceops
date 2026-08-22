"""Workspace member management (R5): list, invite, role change, remove, guards."""
from tests.conftest import auth_header, signup


def test_owner_is_listed_after_signup(client):
    a = signup(client, "mem-owner@clinic.example.com", "Mem Owner")
    members = client.get("/v1/members", headers=auth_header(a["access_token"]))
    assert members.status_code == 200
    assert len(members.json()) == 1
    assert members.json()[0]["role"] == "owner"
    assert members.json()[0]["email"] == "mem-owner@clinic.example.com"


def test_invite_member_and_they_can_login(client):
    a = signup(client, "mem-inv@clinic.example.com", "Mem Inv")
    hdr = auth_header(a["access_token"])
    resp = client.post("/v1/members", json={
        "email": "analyst@clinic.example.com", "password": "analystpass123", "role": "analyst",
    }, headers=hdr)
    assert resp.status_code == 201, resp.text
    assert resp.json()["role"] == "analyst"

    # The invited user can authenticate into the same workspace.
    login = client.post("/v1/auth/login", json={
        "email": "analyst@clinic.example.com", "password": "analystpass123"})
    assert login.status_code == 200
    assert login.json()["organization_id"] == a["organization_id"]

    assert len(client.get("/v1/members", headers=hdr).json()) == 2


def test_duplicate_member_conflicts(client):
    a = signup(client, "mem-dup@clinic.example.com", "Mem Dup")
    hdr = auth_header(a["access_token"])
    body = {"email": "dup@clinic.example.com", "password": "duppass12345", "role": "viewer"}
    assert client.post("/v1/members", json=body, headers=hdr).status_code == 201
    assert client.post("/v1/members", json=body, headers=hdr).status_code == 409


def test_change_member_role(client):
    a = signup(client, "mem-role@clinic.example.com", "Mem Role")
    hdr = auth_header(a["access_token"])
    mid = client.post("/v1/members", json={
        "email": "u@clinic.example.com", "password": "upass1234567", "role": "viewer"},
        headers=hdr).json()["id"]
    resp = client.patch(f"/v1/members/{mid}", json={"role": "admin"}, headers=hdr)
    assert resp.status_code == 200
    assert resp.json()["role"] == "admin"


def test_cannot_demote_last_owner(client):
    a = signup(client, "mem-lastowner@clinic.example.com", "Mem LastOwner")
    hdr = auth_header(a["access_token"])
    owner_mid = client.get("/v1/members", headers=hdr).json()[0]["id"]
    resp = client.patch(f"/v1/members/{owner_mid}", json={"role": "admin"}, headers=hdr)
    assert resp.status_code == 400


def test_cannot_remove_last_owner(client):
    a = signup(client, "mem-rmowner@clinic.example.com", "Mem RmOwner")
    hdr = auth_header(a["access_token"])
    owner_mid = client.get("/v1/members", headers=hdr).json()[0]["id"]
    assert client.delete(f"/v1/members/{owner_mid}", headers=hdr).status_code == 400


def test_remove_member(client):
    a = signup(client, "mem-rm@clinic.example.com", "Mem Rm")
    hdr = auth_header(a["access_token"])
    mid = client.post("/v1/members", json={
        "email": "gone@clinic.example.com", "password": "gonepass1234", "role": "viewer"},
        headers=hdr).json()["id"]
    assert client.delete(f"/v1/members/{mid}", headers=hdr).status_code == 204
    assert len(client.get("/v1/members", headers=hdr).json()) == 1


def test_viewer_cannot_manage_members(client):
    import uuid

    from app.models import OrganizationMember, Role, User
    from app.security import create_access_token, hash_password

    a = signup(client, "mem-rbac@clinic.example.com", "Mem RBAC")
    org = a["organization_id"]
    session = client.app.state.session_factory()
    try:
        u = User(email=f"v-{uuid.uuid4().hex}@x.example.com", password_hash=hash_password("pw12345678"))
        session.add(u)
        session.flush()
        session.add(OrganizationMember(organization_id=org, user_id=u.id, role=Role.VIEWER.value))
        session.commit()
        viewer = create_access_token(user_id=u.id, organization_id=org, role=Role.VIEWER.value)
    finally:
        session.close()

    resp = client.post("/v1/members", json={
        "email": "x@clinic.example.com", "password": "xpass1234567", "role": "viewer"},
        headers=auth_header(viewer))
    assert resp.status_code == 403


def test_members_are_tenant_isolated(client):
    signup(client, "mem-i-a@clinic.example.com", "Mem IA")
    b = signup(client, "mem-i-b@clinic.example.com", "Mem IB")
    # Tenant B never sees tenant A's members.
    b_members = client.get("/v1/members", headers=auth_header(b["access_token"])).json()
    assert len(b_members) == 1
    assert b_members[0]["email"] == "mem-i-b@clinic.example.com"
