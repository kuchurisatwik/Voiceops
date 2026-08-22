"""Agent edit / pause / resume (PATCH) for the Agents control center."""
from tests.conftest import auth_header, signup


def _agent(client, hdr):
    return client.post("/v1/agents", json={"name": "Front Desk", "description": "Reception"},
                       headers=hdr).json()["id"]


def test_patch_updates_name_and_description(client):
    a = signup(client, "ag-edit@clinic.example.com", "Ag Edit")
    hdr = auth_header(a["access_token"])
    aid = _agent(client, hdr)
    resp = client.patch("/v1/agents/" + aid,
                        json={"name": "Reception Bot", "description": "Handles clinic calls"}, headers=hdr)
    assert resp.status_code == 200
    assert resp.json()["name"] == "Reception Bot"
    assert resp.json()["description"] == "Handles clinic calls"


def test_patch_pause_and_resume(client):
    a = signup(client, "ag-pause@clinic.example.com", "Ag Pause")
    hdr = auth_header(a["access_token"])
    aid = _agent(client, hdr)
    assert client.patch("/v1/agents/" + aid, json={"status": "paused"}, headers=hdr).json()["status"] == "paused"
    assert client.patch("/v1/agents/" + aid, json={"status": "active"}, headers=hdr).json()["status"] == "active"


def test_patch_rejects_bad_status(client):
    a = signup(client, "ag-bad@clinic.example.com", "Ag Bad")
    hdr = auth_header(a["access_token"])
    aid = _agent(client, hdr)
    assert client.patch("/v1/agents/" + aid, json={"status": "exploded"}, headers=hdr).status_code == 422


def test_patch_unknown_agent_404(client):
    a = signup(client, "ag-404@clinic.example.com", "Ag 404")
    hdr = auth_header(a["access_token"])
    assert client.patch("/v1/agents/nope", json={"name": "x"}, headers=hdr).status_code == 404
