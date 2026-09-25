"""The webhook tool: signed request, JSON result, response mapping, failures, timeouts, egress guard."""
from __future__ import annotations

import hashlib
import hmac
import json

import httpx
import pytest

from app.models import ToolDefinition
from app.tools import handlers
from app.tools.gateway import ToolGateway
from app.tools.handlers import ToolContext, WebhookError, WebhookHandler, read_path


def _mock_client(monkeypatch, handler):
    """Route webhook egress through an httpx MockTransport (no sockets)."""
    monkeypatch.setattr(handlers, "webhook_client",
                        lambda timeout_s: httpx.Client(transport=httpx.MockTransport(handler), timeout=timeout_s))


def _ctx(db_session, **kw):
    return ToolContext(db=db_session, organization_id="org-w", call_id="call-1", tool_name="create_order",
                       idempotency_key="idem-1", **kw)


def test_request_is_signed_and_carries_the_call_context(monkeypatch, db_session):
    seen = {}

    def endpoint(req: httpx.Request):
        seen["url"], seen["headers"], seen["body"] = str(req.url), dict(req.headers), req.content
        return httpx.Response(200, json={"id": "A17", "data": {"eta_min": 40}})

    _mock_client(monkeypatch, endpoint)
    out = WebhookHandler().execute({"items": "biryani", "qty": "2"}, config={
        "url": "https://orders.example.com/hook", "secret": "s3cret", "response_map": "data.eta_min",
        "headers": {"X-Tenant": "abc"}}, ctx=_ctx(db_session))
    body = json.loads(seen["body"])
    assert body["tool"] == "create_order" and body["arguments"] == {"items": "biryani", "qty": "2"}
    assert body["call_id"] == "call-1" and body["idempotency_key"] == "idem-1"
    ts = seen["headers"]["x-voiceops-timestamp"]
    expected = hmac.new(b"s3cret", f"{ts}.".encode() + seen["body"], hashlib.sha256).hexdigest()
    assert seen["headers"]["x-voiceops-signature"] == "sha256=" + expected
    assert seen["headers"]["idempotency-key"] == "idem-1" and seen["headers"]["x-tenant"] == "abc"
    # ``value`` is the mapped field; it is also offered as ``reference``, the placeholder a job's
    # closing line uses, so the same wording works whether the job is recorded here or sent out.
    assert out == {"id": "A17", "data": {"eta_min": 40}, "ok": True, "value": 40, "reference": 40}


def test_error_status_and_non_json_fail_the_tool(monkeypatch, db_session):
    _mock_client(monkeypatch, lambda req: httpx.Response(500, text="boom"))
    with pytest.raises(WebhookError, match="webhook_http_500"):
        WebhookHandler().execute({}, config={"url": "https://x.example.com/h"}, ctx=_ctx(db_session))
    _mock_client(monkeypatch, lambda req: httpx.Response(200, text="<html>"))
    with pytest.raises(WebhookError, match="webhook_not_json"):
        WebhookHandler().execute({}, config={"url": "https://x.example.com/h"}, ctx=_ctx(db_session))


def test_slow_endpoint_becomes_a_timeout(monkeypatch, db_session):
    def slow(req):
        raise httpx.ReadTimeout("slow", request=req)
    _mock_client(monkeypatch, slow)
    with pytest.raises(TimeoutError):
        WebhookHandler().execute({}, config={"url": "https://x.example.com/h"}, ctx=_ctx(db_session))


def test_private_hosts_and_plain_http_are_refused_outside_local(monkeypatch, db_session):
    from app import config as app_config

    monkeypatch.setenv("APP_ENVIRONMENT", "production")
    monkeypatch.setenv("APP_SECRET_KEY", "k" * 64)
    # Production refuses to boot without its signing secrets (test_production_guards.py).
    monkeypatch.setenv("APP_INTERNAL_EVENT_SECRET", "e" * 64)
    monkeypatch.setenv("APP_RECORDING_URL_SECRET", "r" * 64)
    app_config.get_settings.cache_clear()
    try:
        with pytest.raises(WebhookError, match="private_host"):
            WebhookHandler().execute({}, config={"url": "https://127.0.0.1/h"}, ctx=_ctx(db_session))
        with pytest.raises(WebhookError, match="https_required"):
            WebhookHandler().execute({}, config={"url": "http://orders.example.com/h"}, ctx=_ctx(db_session))
    finally:
        app_config.get_settings.cache_clear()


def test_read_path_walks_dicts_and_lists():
    data = {"data": {"items": [{"id": "x"}, {"id": "y"}]}, "flat": 1}
    assert read_path(data, "data.items.1.id") == "y"
    assert read_path(data, "$.flat") == 1
    assert read_path(data, "data.missing.id") is None


def test_gateway_runs_a_webhook_tool_with_timeout_and_idempotency(monkeypatch, db_session):
    calls = []

    def endpoint(req):
        calls.append(json.loads(req.content))
        return httpx.Response(200, json={"order_id": "A17"})

    _mock_client(monkeypatch, endpoint)
    tool = ToolDefinition(organization_id="org-w", name="create_order", kind="webhook",
                          input_schema_json=json.dumps({"required": ["items"]}),
                          output_schema_json=json.dumps({"properties": {"order_id": {}, "ok": {}, "value": {}}}),
                          config_json=json.dumps({"url": "https://orders.example.com/hook", "secret": "k",
                                                  "response_map": "order_id"}),
                          enabled=True, high_risk=False, cost_inr=0.2, timeout_ms=2000)
    db_session.add(tool)
    db_session.commit()
    gw = ToolGateway(db_session)
    first = gw.execute(organization_id="org-w", tool_name="create_order", arguments={"items": "biryani"},
                       call_id="call-9", idempotency_key="call-9:create_order:1")
    assert first.status == "succeeded", (first.status, first.error)
    assert first.output == {"order_id": "A17", "ok": True, "value": "A17"}
    assert calls[0]["idempotency_key"] == "call-9:create_order:1" and calls[0]["tool"] == "create_order"
    # The engine's retry with the same key does not hit the endpoint again.
    again = gw.execute(organization_id="org-w", tool_name="create_order", arguments={"items": "biryani"},
                       call_id="call-9", idempotency_key="call-9:create_order:1")
    assert again.status == "succeeded" and len(calls) == 1
    # Missing required input never reaches the endpoint.
    bad = gw.execute(organization_id="org-w", tool_name="create_order", arguments={}, call_id="call-9")
    assert bad.status != "succeeded" and len(calls) == 1
