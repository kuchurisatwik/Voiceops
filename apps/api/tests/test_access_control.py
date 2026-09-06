"""Access control: session identity, role rules, workspace switching, audit log.

Pins the behaviour of docs/07-security/access-control.md and the hardening applied on
2026-09-02: admins can never mint or touch owners, roles above your own cannot be
granted, viewers read dashboards but cannot create agents, billing changes are
owner-only, disabled accounts cannot sign in, and the audit trail is tenant-scoped.
"""
import uuid

from app.models import OrganizationMember, Role, User, UserStatus
from app.ratelimit import signup_limiter
from app.rbac import assignable_roles, can_assign, can_manage
from app.security import create_access_token, hash_password
from tests.conftest import auth_header, signup

PW = "supersecret123"


def _invite(client, hdr, email, role, password=PW):
    resp = client.post("/v1/members", json={"email": email, "password": password, "role": role}, headers=hdr)
    return resp


def _login(client, email, password=PW):
    resp = client.post("/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _direct_member(client, org, role, email=None, status_value=UserStatus.ACTIVE.value):
    """Insert a member row directly (bypasses invite rules) and mint their token."""
    session = client.app.state.session_factory()
    try:
        user = User(email=email or f"m-{uuid.uuid4().hex}@x.example.com",
                    password_hash=hash_password(PW), status=status_value)
        session.add(user)
        session.flush()
        session.add(OrganizationMember(organization_id=org, user_id=user.id, role=role))
        session.commit()
        return user.id, create_access_token(user_id=user.id, organization_id=org, role=role)
    finally:
        session.close()


# --- Session identity ------------------------------------------------------------

def test_signup_and_login_return_role_and_workspace(client):
    data = signup(client, "ac-owner@clinic.example.com", "Bright Smile Dental")
    assert data["role"] == "owner" and data["organization_name"] == "Bright Smile Dental"
    assert data["expires_in_seconds"] == 3600
    login = _login(client, "ac-owner@clinic.example.com")
    assert login["role"] == "owner" and login["organization_id"] == data["organization_id"]


def test_me_describes_the_session_and_assignable_roles(client):
    a = signup(client, "ac-me@clinic.example.com", "Me Clinic")
    hdr = auth_header(a["access_token"])
    assert _invite(client, hdr, "ac-analyst@clinic.example.com", "analyst").status_code == 201
    me = client.get("/v1/auth/me", headers=hdr).json()
    assert me["email"] == "ac-me@clinic.example.com" and me["role"] == "owner" and me["role_rank"] == 4
    assert me["organization_name"] == "Me Clinic" and me["member_count"] == 2
    assert me["assignable_roles"] == ["owner", "admin", "agent_manager", "analyst", "viewer"]
    assert [m["current"] for m in me["memberships"]] == [True]
    assert me["token_expires_at"] is not None

    analyst = _login(client, "ac-analyst@clinic.example.com")
    me2 = client.get("/v1/auth/me", headers=auth_header(analyst["access_token"])).json()
    assert me2["role"] == "analyst" and me2["assignable_roles"] == [] and me2["role_rank"] == 1


def test_disabled_account_cannot_sign_in(client):
    a = signup(client, "ac-dis-owner@clinic.example.com", "Dis Clinic")
    _direct_member(client, a["organization_id"], Role.VIEWER.value,
                   email="disabled@clinic.example.com", status_value=UserStatus.DISABLED.value)
    resp = client.post("/v1/auth/login", json={"email": "disabled@clinic.example.com", "password": PW})
    assert resp.status_code == 403


def test_switch_workspace_only_where_a_member(client):
    a = signup(client, "ac-multi@clinic.example.com", "First Clinic")
    b = signup(client, "ac-other-owner@clinic.example.com", "Second Clinic")
    # The owner of the first clinic is invited into the second one as a viewer.
    assert _invite(client, auth_header(b["access_token"]), "ac-multi@clinic.example.com", "viewer").status_code == 201

    login = _login(client, "ac-multi@clinic.example.com")
    assert login["organization_id"] == a["organization_id"]  # first workspace joined
    me = client.get("/v1/auth/me", headers=auth_header(login["access_token"])).json()
    assert [(m["organization_name"], m["role"], m["current"]) for m in me["memberships"]] == [
        ("First Clinic", "owner", True), ("Second Clinic", "viewer", False),
    ]

    switched = client.post("/v1/auth/switch-workspace", json={"organization_id": b["organization_id"]},
                           headers=auth_header(login["access_token"]))
    assert switched.status_code == 200, switched.text
    assert switched.json()["organization_id"] == b["organization_id"] and switched.json()["role"] == "viewer"
    # The new token is scoped to the second workspace, with viewer rights only.
    hdr2 = auth_header(switched.json()["access_token"])
    assert client.get("/v1/agents", headers=hdr2).status_code == 200
    assert client.post("/v1/agents", json={"name": "X"}, headers=hdr2).status_code == 403
    # Not a member -> 404, never a token.
    nope = client.post("/v1/auth/switch-workspace", json={"organization_id": str(uuid.uuid4())},
                       headers=auth_header(login["access_token"]))
    assert nope.status_code == 404


def test_change_password_requires_current_password(client):
    a = signup(client, "ac-pw@clinic.example.com", "PW Clinic")
    hdr = auth_header(a["access_token"])
    wrong = client.post("/v1/auth/change-password",
                        json={"current_password": "nope-nope", "new_password": "brandnewpass1"}, headers=hdr)
    assert wrong.status_code == 400
    ok = client.post("/v1/auth/change-password",
                     json={"current_password": PW, "new_password": "brandnewpass1"}, headers=hdr)
    assert ok.status_code == 204
    assert client.post("/v1/auth/login", json={"email": "ac-pw@clinic.example.com", "password": PW}).status_code == 401
    relogin = client.post("/v1/auth/login", json={"email": "ac-pw@clinic.example.com", "password": "brandnewpass1"})
    assert relogin.status_code == 200


# --- Role rules ------------------------------------------------------------------

def test_rbac_rules_table():
    assert assignable_roles("owner") == ["owner", "admin", "agent_manager", "analyst", "viewer"]
    assert assignable_roles("admin") == ["admin", "agent_manager", "analyst", "viewer"]
    assert assignable_roles("agent_manager") == [] and assignable_roles(None) == []
    assert can_assign("admin", "owner") is False and can_assign("owner", "owner") is True
    assert can_manage("admin", "owner") is False and can_manage("admin", "admin") is True
    assert can_manage("owner", "owner") is True and can_manage("agent_manager", "viewer") is False


def test_admin_cannot_mint_or_touch_owners(client):
    a = signup(client, "ac-own@clinic.example.com", "Rules Clinic")
    owner_hdr = auth_header(a["access_token"])
    assert _invite(client, owner_hdr, "ac-adm@clinic.example.com", "admin").status_code == 201
    admin_hdr = auth_header(_login(client, "ac-adm@clinic.example.com")["access_token"])

    # An admin may invite peers and below, but never an owner.
    assert _invite(client, admin_hdr, "ac-an@clinic.example.com", "analyst").status_code == 201
    assert _invite(client, admin_hdr, "ac-adm2@clinic.example.com", "admin").status_code == 201
    denied = _invite(client, admin_hdr, "ac-evil@clinic.example.com", "owner")
    assert denied.status_code == 403 and "owner" in denied.json()["detail"].lower()

    members = {m["email"]: m for m in client.get("/v1/members", headers=admin_hdr).json()}
    owner_row = members["ac-own@clinic.example.com"]
    assert owner_row["manageable"] is False and members["ac-an@clinic.example.com"]["manageable"] is True
    assert members["ac-adm@clinic.example.com"]["is_you"] is True
    # An admin cannot remove or re-role the owner.
    assert client.delete(f"/v1/members/{owner_row['id']}", headers=admin_hdr).status_code == 403
    assert client.patch(f"/v1/members/{owner_row['id']}", json={"role": "viewer"}, headers=admin_hdr).status_code == 403
    # The owner can promote the admin, and then that owner may not be removed by an admin either.
    promoted = client.patch(f"/v1/members/{members['ac-adm2@clinic.example.com']['id']}",
                            json={"role": "owner"}, headers=owner_hdr)
    assert promoted.status_code == 200 and promoted.json()["role"] == "owner"
    assert client.delete(f"/v1/members/{promoted.json()['id']}", headers=admin_hdr).status_code == 403


def test_member_list_is_for_owners_and_admins_only(client):
    a = signup(client, "ac-list@clinic.example.com", "List Clinic")
    org = a["organization_id"]
    for role in (Role.AGENT_MANAGER.value, Role.ANALYST.value, Role.VIEWER.value):
        _, token = _direct_member(client, org, role)
        assert client.get("/v1/members", headers=auth_header(token)).status_code == 403, role
    _, admin = _direct_member(client, org, Role.ADMIN.value)
    assert client.get("/v1/members", headers=auth_header(admin)).status_code == 200


def test_viewer_reads_dashboards_but_cannot_create_agents(client):
    a = signup(client, "ac-view@clinic.example.com", "View Clinic")
    org = a["organization_id"]
    _, viewer = _direct_member(client, org, Role.VIEWER.value)
    hdr = auth_header(viewer)
    assert client.get("/v1/analytics/business?range=7d", headers=hdr).status_code == 200
    assert client.get("/v1/analytics/agents", headers=hdr).status_code == 200
    assert client.get("/v1/agents", headers=hdr).status_code == 200
    assert client.post("/v1/agents", json={"name": "Nope"}, headers=hdr).status_code == 403
    agent = client.post("/v1/agents", json={"name": "Real"}, headers=auth_header(a["access_token"])).json()
    assert client.post(f"/v1/agents/{agent['id']}/versions", headers=hdr).status_code == 403
    _, analyst = _direct_member(client, org, Role.ANALYST.value)
    assert client.post("/v1/agents", json={"name": "Nope"}, headers=auth_header(analyst)).status_code == 403


def test_billing_is_readable_by_admins_and_changed_by_owners_only(client):
    a = signup(client, "ac-bill@clinic.example.com", "Bill Clinic")
    org = a["organization_id"]
    _, admin = _direct_member(client, org, Role.ADMIN.value)
    _, manager = _direct_member(client, org, Role.AGENT_MANAGER.value)
    assert client.get("/v1/billing/subscription", headers=auth_header(admin)).status_code == 200
    assert client.get("/v1/billing/invoices", headers=auth_header(admin)).status_code == 200
    change = client.post("/v1/billing/subscription", json={"plan_id": "growth"}, headers=auth_header(admin))
    assert change.status_code == 403
    assert client.post("/v1/billing/invoices/generate", json={}, headers=auth_header(admin)).status_code == 403
    assert client.get("/v1/billing/subscription", headers=auth_header(manager)).status_code == 403
    assert client.post("/v1/billing/subscription", json={"plan_id": "growth"},
                       headers=auth_header(a["access_token"])).status_code == 200


# --- Audit trail -----------------------------------------------------------------

def test_audit_log_is_tenant_scoped_and_role_gated(client):
    a = signup(client, "ac-audit@clinic.example.com", "Audit Clinic")
    b = signup(client, "ac-audit-b@clinic.example.com", "Other Clinic")
    hdr = auth_header(a["access_token"])
    client.post("/v1/agents", json={"name": "Front Desk"}, headers=hdr)
    _invite(client, hdr, "ac-audit-an@clinic.example.com", "analyst")

    entries = client.get("/v1/audit", headers=hdr)
    assert entries.status_code == 200
    actions = [e["action"] for e in entries.json()]
    assert "user.signup" in actions and "agent.create" in actions and "member.invite" in actions
    invite = next(e for e in entries.json() if e["action"] == "member.invite")
    assert invite["actor_email"] == "ac-audit@clinic.example.com" and invite["metadata"]["role"] == "analyst"
    assert all(e["outcome"] in ("success", "failure", "denied") for e in entries.json())

    filtered = client.get("/v1/audit?action=member.", headers=hdr).json()
    assert filtered and all(e["action"].startswith("member.") for e in filtered)
    assert client.get("/v1/audit?action=DROP%20TABLE", headers=hdr).status_code == 400

    # Another workspace never sees these entries; viewers cannot read the log at all.
    other = client.get("/v1/audit", headers=auth_header(b["access_token"])).json()
    assert all(e["action"] != "agent.create" for e in other)
    _, viewer = _direct_member(client, a["organization_id"], Role.VIEWER.value)
    assert client.get("/v1/audit", headers=auth_header(viewer)).status_code == 403
    analyst = _login(client, "ac-audit-an@clinic.example.com")
    assert client.get("/v1/audit", headers=auth_header(analyst["access_token"])).status_code == 200


def test_signup_is_rate_limited_per_ip(client):
    saved = signup_limiter.max_events
    signup_limiter.max_events = 3
    try:
        codes = [
            client.post("/v1/auth/signup", json={
                "email": f"rl-{i}@clinic.example.com", "password": PW, "organization_name": f"RL {i}",
            }, headers={"X-Forwarded-For": "203.0.113.9"}).status_code
            for i in range(4)
        ]
        assert codes == [201, 201, 201, 429]
    finally:
        signup_limiter.max_events = saved
        signup_limiter.reset()
