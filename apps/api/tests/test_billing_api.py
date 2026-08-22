"""Billing API (R5): plans, subscription, usage, invoices — RBAC + isolation."""
import uuid

from app.models import OrganizationMember, Role, User
from app.security import create_access_token, hash_password
from tests.conftest import auth_header, signup


def _member_token(client, org, role):
    session = client.app.state.session_factory()
    try:
        u = User(email=f"m-{uuid.uuid4().hex}@x.example.com", password_hash=hash_password("pw12345678"))
        session.add(u)
        session.flush()
        session.add(OrganizationMember(organization_id=org, user_id=u.id, role=role))
        session.commit()
        return create_access_token(user_id=u.id, organization_id=org, role=role)
    finally:
        session.close()


def test_plans_catalog_is_listed(client):
    a = signup(client, "bill-plans@clinic.example.com", "Bill Plans")
    plans = client.get("/v1/billing/plans", headers=auth_header(a["access_token"]))
    assert plans.status_code == 200
    ids = {p["id"] for p in plans.json()}
    assert ids == {"starter", "growth", "scale"}


def test_subscription_defaults_to_starter(client):
    a = signup(client, "bill-sub@clinic.example.com", "Bill Sub")
    sub = client.get("/v1/billing/subscription", headers=auth_header(a["access_token"]))
    assert sub.status_code == 200
    assert sub.json()["plan_id"] == "starter"
    assert sub.json()["status"] == "active"


def test_owner_can_change_plan(client):
    a = signup(client, "bill-change@clinic.example.com", "Bill Change")
    resp = client.post("/v1/billing/subscription", json={"plan_id": "growth"},
                       headers=auth_header(a["access_token"]))
    assert resp.status_code == 200
    assert resp.json()["plan_id"] == "growth"


def test_unknown_plan_is_rejected(client):
    a = signup(client, "bill-bad@clinic.example.com", "Bill Bad")
    resp = client.post("/v1/billing/subscription", json={"plan_id": "platinum"},
                       headers=auth_header(a["access_token"]))
    assert resp.status_code == 400


def test_viewer_cannot_change_plan(client):
    a = signup(client, "bill-rbac@clinic.example.com", "Bill RBAC")
    viewer = _member_token(client, a["organization_id"], Role.VIEWER.value)
    resp = client.post("/v1/billing/subscription", json={"plan_id": "growth"},
                       headers=auth_header(viewer))
    assert resp.status_code == 403


def test_usage_and_invoice_flow(client):
    """Drive a call to completion, then usage + invoice reflect it."""
    import json
    import time

    from app.config import get_settings
    from app.webhooks import compute_signature

    a = signup(client, "bill-flow@clinic.example.com", "Bill Flow")
    org = a["organization_id"]
    hdr = auth_header(a["access_token"])
    secret = get_settings().internal_event_secret

    def post_event(event):
        body = json.dumps(event).encode()
        ts = str(int(time.time()))
        sig = compute_signature(secret, ts, body)
        r = client.post("/internal/events", content=body, headers={
            "Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts})
        assert r.status_code == 202, r.text
        return r.json()

    call_id = f"call-{uuid.uuid4().hex}"
    post_event({"organization_id": org, "call_id": call_id, "event_type": "call.started",
                "direction": "inbound", "from_number": "+919000000001"})

    # Backdate the call's start so it has a realistic (billable) duration; the two
    # HTTP events would otherwise complete within the same millisecond.
    from datetime import UTC, datetime, timedelta

    from app.models import Call
    session = client.app.state.session_factory()
    try:
        call = session.query(Call).filter(Call.id == call_id).first()
        call.started_at = datetime.now(UTC) - timedelta(minutes=2)
        session.commit()
    finally:
        session.close()

    # End with usage so cost is derived and the call is metered.
    post_event({"organization_id": org, "call_id": call_id, "event_type": "call.ended",
                "payload": {"status": "completed", "usage": {
                    "telephony_minutes": 2, "infra_minutes": 2, "stt_seconds": 120,
                    "tts_characters": 400, "llm_input_tokens": 500, "llm_output_tokens": 60}}})

    usage = client.get("/v1/billing/usage", headers=hdr).json()
    assert usage["unbilled_events"] >= 1
    assert usage["unbilled_minutes"] >= 1

    inv = client.post("/v1/billing/invoices/generate", json={}, headers=hdr)
    assert inv.status_code == 200, inv.text
    body = inv.json()
    assert body["plan_id"] == "starter"
    assert body["total_inr"] >= body["subscription_inr"]

    listed = client.get("/v1/billing/invoices", headers=hdr).json()
    assert len(listed) == 1

    # After invoicing, the usage is billed and no longer outstanding.
    assert client.get("/v1/billing/usage", headers=hdr).json()["unbilled_minutes"] == 0.0


def test_billing_is_tenant_isolated(client):
    a = signup(client, "bill-i-a@clinic.example.com", "Bill IA")
    b = signup(client, "bill-i-b@clinic.example.com", "Bill IB")
    client.post("/v1/billing/subscription", json={"plan_id": "scale"},
                headers=auth_header(a["access_token"]))
    # Tenant B sees its own default, not tenant A's scale plan.
    sub_b = client.get("/v1/billing/subscription", headers=auth_header(b["access_token"]))
    assert sub_b.json()["plan_id"] == "starter"
