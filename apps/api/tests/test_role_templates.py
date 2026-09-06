"""The role template library the console offers, and its consistency.

The deep contract (does each template actually run?) is asserted against the engine in
``apps/runtime/tests/test_role_templates.py``; here we check the endpoint and the internal
consistency the console depends on.
"""
from __future__ import annotations

from app.role_templates import get_template, list_templates
from tests.conftest import auth_header, signup


def test_endpoint_requires_a_signed_in_member(client):
    assert client.get("/v1/role-templates").status_code == 401


def test_endpoint_returns_the_library(client):
    account = signup(client, "roles@clinic.example.com", "Roles Clinic")
    resp = client.get("/v1/role-templates", headers=auth_header(account["access_token"]))
    assert resp.status_code == 200
    body = resp.json()
    assert body and [t["key"] for t in body] == [t["key"] for t in list_templates()]
    order = next(t for t in body if t["key"] == "order_taking")
    assert order["goal"]["name"] == "take_order"
    assert order["tool"]["kind"] == "webhook"


def test_every_template_is_self_consistent():
    """What the console relies on: a label to show, a goal to write into the workflow, and — when
    the goal calls a tool — the tool block it needs to create that tool."""
    for t in list_templates():
        assert t["key"] and t["label"] and t["summary"] and t["good_for"], t["key"]
        goal = t["goal"]
        assert goal["name"] and goal["intents"] and goal["slots"], t["key"]
        tool = (goal.get("action") or {}).get("tool")
        if tool:
            assert t["tool"]["name"] == tool, t["key"]
            assert t["tool"]["kind"] == "webhook" and t["tool"]["sample_response"], t["key"]


def test_lookup_by_key():
    assert get_template("order_taking")["label"] == "Take an order"
    assert get_template("nope") is None
