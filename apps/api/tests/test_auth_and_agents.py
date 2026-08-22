"""Happy-path tests: signup, login, agent creation, and auth enforcement."""
from tests.conftest import auth_header, signup


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_signup_creates_workspace_and_returns_token(client):
    data = signup(client, "owner@clinic.example.com", "Bright Smile Dental")
    assert data["access_token"]
    assert data["organization_id"]


def test_duplicate_email_rejected(client):
    signup(client, "dup@clinic.example.com", "Clinic")
    resp = client.post(
        "/v1/auth/signup",
        json={"email": "dup@clinic.example.com", "password": "supersecret123", "organization_name": "X"},
    )
    assert resp.status_code == 409


def test_login_returns_token(client):
    signup(client, "login@clinic.example.com", "Clinic")
    resp = client.post(
        "/v1/auth/login",
        json={"email": "login@clinic.example.com", "password": "supersecret123"},
    )
    assert resp.status_code == 200
    assert resp.json()["access_token"]


def test_login_wrong_password_rejected(client):
    signup(client, "pw@clinic.example.com", "Clinic")
    resp = client.post(
        "/v1/auth/login",
        json={"email": "pw@clinic.example.com", "password": "wrongpassword"},
    )
    assert resp.status_code == 401


def test_agents_require_authentication(client):
    resp = client.get("/v1/agents")
    assert resp.status_code == 401


def test_create_and_fetch_draft_agent(client):
    data = signup(client, "agent@clinic.example.com", "Clinic")
    created = client.post(
        "/v1/agents",
        json={"name": "Front Desk", "description": "handles calls"},
        headers=auth_header(data["access_token"]),
    )
    assert created.status_code == 201
    body = created.json()
    assert body["status"] == "draft"
    assert body["name"] == "Front Desk"


def test_agent_version_increments(client):
    data = signup(client, "ver@clinic.example.com", "Clinic")
    agent = client.post(
        "/v1/agents", json={"name": "A"}, headers=auth_header(data["access_token"])
    ).json()
    v1 = client.post(
        f"/v1/agents/{agent['id']}/versions", headers=auth_header(data["access_token"])
    ).json()
    v2 = client.post(
        f"/v1/agents/{agent['id']}/versions", headers=auth_header(data["access_token"])
    ).json()
    assert v1["version"] == 1
    assert v2["version"] == 2
