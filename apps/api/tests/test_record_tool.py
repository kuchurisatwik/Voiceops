"""The `record` tool: a job that works before anyone has built an integration.

What the caller asked for is kept as a request with a short spoken reference, the console lists
it, and pointing the same job at a webhook later changes nothing the caller hears (both paths
hand the agent a ``reference``).
"""
from __future__ import annotations

import json

import httpx
import pytest

from app.models import CustomerRequest, ToolDefinition
from app.tools import handlers
from app.tools.gateway import ToolGateway
from app.tools.handlers import RecordHandler, ToolContext, WebhookHandler, summarise
from tests.conftest import auth_header, signup

ORDER = {"items": "two chicken biryani and a coke", "quantity": "2", "payment": "UPI",
         "address": "Flat 4B, Sai Plaza, Kondapur", "phone": "+91 98480 12345"}


def _ctx(db_session, org="org-rec", **kw):
    return ToolContext(db=db_session, organization_id=org, call_id="call-1", tool_name="create_order",
                       idempotency_key="idem-1", **kw)


def test_it_keeps_the_details_and_returns_a_speakable_reference(db_session):
    out = RecordHandler().execute(ORDER, config={"kind": "order"}, ctx=_ctx(db_session))
    assert out["ok"] is True and out["recorded"] is True and out["kind"] == "order"
    ref = out["reference"]
    assert ref.startswith("ORD-") and len(ref) == 9
    assert not (set(ref[4:]) & set("BIOS01258")), "a reference is read out loud: no look-alike characters"

    row = db_session.query(CustomerRequest).filter(CustomerRequest.reference == ref).one()
    assert row.organization_id == "org-rec" and row.call_id == "call-1" and row.status == "new"
    assert row.contact == "9848012345"                       # normalised, so it can be dialled back
    assert json.loads(row.details_json) == ORDER             # everything collected, as collected
    assert "two chicken biryani" in row.summary and "9848012345" not in row.summary


def test_two_requests_never_share_a_reference(db_session):
    first = RecordHandler().execute(ORDER, config={"kind": "order"}, ctx=_ctx(db_session))
    second = RecordHandler().execute(ORDER, config={"kind": "order"}, ctx=_ctx(db_session))
    assert first["reference"] != second["reference"]


def test_the_kind_falls_back_to_the_tool_name(db_session):
    out = RecordHandler().execute({"issue": "mixer broken"}, config={}, ctx=_ctx(db_session))
    assert out["kind"] == "create_order" and out["reference"].startswith("CRE-")


def test_summary_reads_like_a_sentence_not_a_form():
    assert summarise({"items": "two chicken biryani", "quantity": "2"}) == "two chicken biryani · quantity: 2"
    assert summarise({"phone": "9848012345"}) == "(no details)"
    assert summarise({}) == "(no details)"


def test_through_the_gateway_it_is_audited_and_idempotent(db_session):
    tool = ToolDefinition(organization_id="org-gw", name="create_order", kind="record",
                          input_schema_json=json.dumps({"required": ["items"]}),
                          config_json=json.dumps({"kind": "order"}),
                          enabled=True, high_risk=False, cost_inr=0.0, timeout_ms=2000)
    db_session.add(tool)
    db_session.commit()
    gw = ToolGateway(db_session)
    first = gw.execute(organization_id="org-gw", tool_name="create_order", arguments=ORDER,
                       call_id="call-9", idempotency_key="call-9:create_order:1")
    assert first.status == "succeeded", (first.status, first.error)
    # The engine's automatic retry must not record the order twice.
    again = gw.execute(organization_id="org-gw", tool_name="create_order", arguments=ORDER,
                       call_id="call-9", idempotency_key="call-9:create_order:1")
    assert again.output["reference"] == first.output["reference"]
    assert db_session.query(CustomerRequest).filter(CustomerRequest.organization_id == "org-gw").count() == 1


def test_a_webhook_reads_back_the_same_reference_field(monkeypatch, db_session):
    """The success line says {reference}; a tenant's own id fills it once they connect a system."""
    monkeypatch.setattr(handlers, "webhook_client",
                        lambda timeout_s: httpx.Client(
                            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"order_id": "A17"})),
                            timeout=timeout_s))
    out = WebhookHandler().execute(ORDER, config={"url": "https://x.example.com/h", "response_map": "order_id"},
                                   ctx=_ctx(db_session))
    assert out["reference"] == "A17" and out["value"] == "A17"


# --- the tenant's inbox ------------------------------------------------------

@pytest.fixture()
def account(client):
    return signup(client, "requests@clinic.example.com", "Requests Clinic")


def _record(client, org, call_id="call-1", kind="order", args=None):
    """Record a request through the app's own session, the way a live call does."""
    session = client.app.state.session_factory()
    try:
        out = RecordHandler().execute(args or ORDER, config={"kind": kind},
                                      ctx=ToolContext(db=session, organization_id=org, call_id=call_id,
                                                      tool_name="create_order", idempotency_key=call_id + kind))
        session.commit()
        return out
    finally:
        session.close()


def test_the_console_lists_what_came_in_and_can_close_it(client, account):
    org = account["organization_id"]
    headers = auth_header(account["access_token"])
    order = _record(client, org, kind="order")
    _record(client, org, call_id="call-2", kind="ticket", args={"issue": "mixer broken", "phone": "9848012345"})
    _record(client, "someone-else", call_id="call-3", kind="order")

    rows = client.get("/v1/requests", headers=headers).json()
    # Both requests land inside one timestamp tick, and the listing then tie-breaks on a random
    # uuid - so asserting a position here tests the uuid, not the endpoint. What the endpoint
    # actually promises is: this tenant's two requests and nobody else's.
    assert {r["kind"] for r in rows} == {"ticket", "order"} and len(rows) == 2
    mine = next(r for r in rows if r["reference"] == order["reference"])
    assert mine["kind"] == "order" and mine["details"]["items"] == ORDER["items"]

    assert [r["kind"] for r in client.get("/v1/requests?kind=order", headers=headers).json()] == ["order"]
    assert len(client.get("/v1/requests?call_id=call-2", headers=headers).json()) == 1

    ticket = next(r for r in rows if r["kind"] == "ticket")
    done = client.patch(f"/v1/requests/{ticket['id']}", json={"status": "done"}, headers=headers)
    assert done.status_code == 200 and done.json()["status"] == "done"
    assert [r["reference"] for r in client.get("/v1/requests?status=new", headers=headers).json()] == \
        [order["reference"]]


def test_requests_are_private_to_their_tenant(client, account):
    other = signup(client, "nosy@other.example.com", "Other Org")
    _record(client, account["organization_id"])
    assert client.get("/v1/requests", headers=auth_header(other["access_token"])).json() == []
    assert client.get("/v1/requests").status_code == 401


def test_an_unknown_status_is_refused(client, account):
    org = account["organization_id"]
    _record(client, org)
    rid = client.get("/v1/requests", headers=auth_header(account["access_token"])).json()[0]["id"]
    bad = client.patch(f"/v1/requests/{rid}", json={"status": "maybe"}, headers=auth_header(account["access_token"]))
    assert bad.status_code == 422
