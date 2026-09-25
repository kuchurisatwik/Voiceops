"""A callback the agent promises is a callback the business can see.

Measured 2026-09-25: the agent had taken 5 callback requests and 0 had reached anyone. The worker
answered take_message itself and only published a "memory" event, which the server keeps only
when the caller's number is known - never on a browser call - and even then only inside that one
call's page. Nothing reached the Requests page, and the Overview's "callers waiting for a callback"
count, which reads gateway executions, could never go above zero.

take_message is now a built-in tool: every business has it without configuring anything, it runs
through the gateway like a booking (audited, idempotent), and it writes a Callback request with a
reference - which the agent must receive before it tells the caller anyone will call back.
"""
from __future__ import annotations

import json

from app.business_metrics import _business_summary
from app.models import Call, CallStatus, CustomerRequest, ToolDefinition, ToolExecution
from app.tools.gateway import ToolGateway

CALLBACK = {"caller_name": "Satwik", "phone": "9848012345",
            "message": "wants a call back about braces prices"}


def _callback(db, org="org-cb", call_id="call-cb-1", args=None, key="call-cb-1:take_message:1"):
    return ToolGateway(db).execute(organization_id=org, tool_name="take_message",
                                   arguments=CALLBACK if args is None else args,
                                   call_id=call_id, idempotency_key=key)


def test_a_business_that_never_configured_it_can_still_take_a_message(db_session):
    result = _callback(db_session)
    assert result.status == "succeeded", (result.status, result.error)
    assert result.output["reference"], "the agent needs a reference before it promises anything"
    row = db_session.query(CustomerRequest).filter(CustomerRequest.organization_id == "org-cb").one()
    assert row.kind == "callback" and row.contact and row.contact.endswith("9848012345")
    assert "braces" in (row.summary or "") + row.details_json
    assert row.reference == result.output["reference"]


def test_the_built_in_tool_is_a_real_definition_the_owner_can_see_and_switch_off(db_session):
    _callback(db_session)
    tool = db_session.query(ToolDefinition).filter(ToolDefinition.organization_id == "org-cb",
                                                   ToolDefinition.name == "take_message").one()
    assert tool.kind == "record" and tool.enabled
    assert json.loads(tool.config_json)["kind"] == "callback"


def test_a_callback_without_a_number_is_refused_not_recorded(db_session):
    result = _callback(db_session, args={"caller_name": "Satwik", "message": "call me"})
    assert result.status == "failed" and "phone" in (result.error or "")
    assert db_session.query(CustomerRequest).count() == 0


def test_a_business_that_switched_it_off_stays_switched_off(db_session):
    db_session.add(ToolDefinition(organization_id="org-cb", name="take_message", kind="record",
                                  input_schema_json=json.dumps({"required": ["phone"]}),
                                  config_json=json.dumps({"kind": "callback"}), enabled=False,
                                  high_risk=False, cost_inr=0.0, timeout_ms=2000))
    db_session.commit()
    result = _callback(db_session)
    assert result.status == "denied"
    assert db_session.query(CustomerRequest).count() == 0


def test_a_business_with_its_own_take_message_keeps_it(db_session):
    """An owner who pointed take_message at their own system is not overridden by the built-in."""
    db_session.add(ToolDefinition(organization_id="org-cb", name="take_message", kind="record",
                                  input_schema_json=json.dumps({"required": []}),
                                  config_json=json.dumps({"kind": "lead"}), enabled=True,
                                  high_risk=False, cost_inr=0.0, timeout_ms=2000))
    db_session.commit()
    result = _callback(db_session)
    assert result.status == "succeeded"
    assert db_session.query(CustomerRequest).one().kind == "lead"


def test_the_engine_retry_does_not_record_the_callback_twice(db_session):
    first = _callback(db_session)
    again = _callback(db_session)
    assert again.output["reference"] == first.output["reference"]
    assert db_session.query(CustomerRequest).count() == 1


def test_the_other_tenant_never_sees_it(db_session):
    _callback(db_session, org="org-a", call_id="call-a", key="call-a:take_message:1")
    assert db_session.query(CustomerRequest).filter(CustomerRequest.organization_id == "org-b").count() == 0
    assert db_session.query(ToolDefinition).filter(ToolDefinition.organization_id == "org-b").count() == 0


def test_the_overview_counts_callers_waiting_for_a_call_back(db_session):
    call = Call(id="call-cb-1", organization_id="org-cb", direction="inbound",
                status=CallStatus.COMPLETED.value)
    db_session.add(call)
    db_session.commit()
    _callback(db_session)
    assert db_session.query(ToolExecution).filter(ToolExecution.status == "succeeded").count() == 1
    summary = _business_summary(db_session, "org-cb", [call], [], {})
    assert summary["callbacks_requested"] == 1


def _completed_call(db, call_id="call-cb-1", org="org-cb"):
    call = Call(id=call_id, organization_id=org, direction="inbound", status=CallStatus.COMPLETED.value)
    db.add(call)
    db.commit()
    return call


def test_calling_the_customer_back_takes_them_off_the_overview(db_session):
    """"Waiting for a call back" must go down when the owner marks the request done."""
    call = _completed_call(db_session)
    _callback(db_session)
    row = db_session.query(CustomerRequest).one()
    row.status = "done"
    db_session.commit()
    assert _business_summary(db_session, "org-cb", [call], [], {})["callbacks_requested"] == 0


def test_a_callback_sent_to_the_businesss_own_system_still_counts(db_session):
    """A take_message pointed at a webhook writes no Requests row; the caller is still waiting."""
    call = _completed_call(db_session)
    tool = ToolDefinition(organization_id="org-cb", name="take_message", kind="webhook",
                          input_schema_json="{}", config_json="{}", enabled=True, high_risk=False,
                          cost_inr=0.0, timeout_ms=2000)
    db_session.add(tool)
    db_session.flush()
    db_session.add(ToolExecution(organization_id="org-cb", tool_id=tool.id, call_id=call.id,
                                 status="succeeded", output_json=json.dumps({"ok": True})))
    db_session.commit()
    assert _business_summary(db_session, "org-cb", [call], [], {})["callbacks_requested"] == 1


def test_the_built_in_is_kept_even_when_its_first_use_fails(db_session):
    """Created and kept before the handler runs, so a failing first call cannot undo it."""
    class Broken:
        def execute(self, arguments, *, config, ctx):
            raise RuntimeError("database hiccup")

    result = ToolGateway(db_session, handlers={"record": Broken()}).execute(
        organization_id="org-cb", tool_name="take_message", arguments=CALLBACK, call_id="call-cb-1",
        idempotency_key="k1")
    assert result.status == "failed"
    tool = db_session.query(ToolDefinition).filter(ToolDefinition.name == "take_message").one()
    assert db_session.query(ToolExecution).filter(ToolExecution.tool_id == tool.id).one().status == "failed"
    assert _callback(db_session).status == "succeeded", "the engine's retry then works"


def test_two_calls_creating_it_at_once_share_one_definition(db_session):
    """The second of two simultaneous first uses finds the first one's row instead of failing."""
    from app.tools.gateway import _builtin_definition

    first = _builtin_definition(db_session, "org-cb", "take_message")
    second = _builtin_definition(db_session, "org-cb", "take_message")   # the loser of the race
    assert second is not None and second.id == first.id
    assert db_session.query(ToolDefinition).filter(ToolDefinition.organization_id == "org-cb").count() == 1


def test_a_long_idempotency_key_fits_the_column_and_still_deduplicates(db_session):
    """Keys built from the call id and the caller's words run past 100 characters (242 measured)."""
    key = "voiceops-demo-02ec694b-3306-4d10-8f14-7f868530b2d4-224b5c:take_message:" + json.dumps(CALLBACK) * 3
    first = _callback(db_session, key=key)
    again = _callback(db_session, key=key)
    assert first.status == again.status == "succeeded"
    assert again.output["reference"] == first.output["reference"]
    stored = db_session.query(ToolExecution).filter(ToolExecution.status == "succeeded").all()
    assert len(stored) == 1 and len(stored[0].idempotency_key) <= 100
    assert db_session.query(CustomerRequest).count() == 1


def test_the_built_in_does_not_count_as_a_tool_the_owner_connected(db_session):
    """Readiness asks whether the owner connected their systems; the built-in is not that."""
    from types import SimpleNamespace

    from app.business_metrics import _readiness, _setup_state

    _callback(db_session)
    agent = SimpleNamespace(id="agent-1", description="A dental clinic", status="active")
    tools = next(i for i in _readiness(db_session, "org-cb", agent, [], 1)["items"] if i["key"] == "tools")
    assert tools["done"] is False
    assert _setup_state(db_session, "org-cb", {}, [])["has_tools"] is False


def test_an_owner_output_schema_cannot_hide_a_waiting_callback(db_session):
    """The reference ties the audit row to the request it made; filtering the output to the owner's
    declared fields dropped it, and the caller vanished from "waiting for a call back"."""
    call = _completed_call(db_session)
    db_session.add(ToolDefinition(organization_id="org-cb", name="take_message", kind="record",
                                  input_schema_json=json.dumps({"required": ["phone"]}),
                                  output_schema_json=json.dumps({"properties": {"ok": {}}}),
                                  config_json=json.dumps({"kind": "callback"}), enabled=True,
                                  high_risk=False, cost_inr=0.0, timeout_ms=2000))
    db_session.commit()
    assert _callback(db_session).status == "succeeded"
    assert _business_summary(db_session, "org-cb", [call], [], {})["callbacks_requested"] == 1
