"""Tool Gateway pipeline (R2, 05-ai/tool-specification): authz, schema,
idempotency, execute, sanitize, audit, cost, and tenant isolation."""
import json

from app.models import ToolDefinition, ToolExecution
from app.tools.gateway import ToolGateway


def _add_tool(db, org, **kw):
    tool = ToolDefinition(
        organization_id=org,
        name=kw.get("name", "book_appointment"),
        kind=kw.get("kind", "calendar"),
        input_schema_json=json.dumps(kw.get("input_schema", {"required": ["date", "slot"]})),
        output_schema_json=json.dumps(kw.get("output_schema", {"properties": {"booking_id": {}, "confirmed": {}}})),
        enabled=kw.get("enabled", True),
        high_risk=kw.get("high_risk", False),
        cost_inr=kw.get("cost_inr", 0.2),
        config_json=kw.get("config_json"),
    )
    db.add(tool)
    db.commit()
    db.refresh(tool)
    return tool


def test_calendar_booking_succeeds_and_is_audited(db_session):
    _add_tool(db_session, "org-1")
    gw = ToolGateway(db_session)
    res = gw.execute(organization_id="org-1", tool_name="book_appointment",
                     arguments={"date": "2026-09-05", "slot": "11:30", "patient_phone": "+9198"})
    assert res.status == "succeeded"
    assert res.output["confirmed"] is True and res.output["booking_id"].startswith("bkg_")
    assert res.cost_estimate == 0.2
    # Audited (append-only).
    rows = db_session.query(ToolExecution).all()
    assert len(rows) == 1 and rows[0].status == "succeeded"


def test_missing_required_argument_fails_validation(db_session):
    _add_tool(db_session, "org-1")
    gw = ToolGateway(db_session)
    res = gw.execute(organization_id="org-1", tool_name="book_appointment", arguments={"date": "2026-09-05"})
    assert res.status == "failed"
    assert "missing_arguments" in res.error and "slot" in res.error


def test_unknown_or_disabled_tool_is_denied(db_session):
    _add_tool(db_session, "org-1", enabled=False)
    gw = ToolGateway(db_session)
    assert gw.execute(organization_id="org-1", tool_name="book_appointment", arguments={}).status == "denied"
    assert gw.execute(organization_id="org-1", tool_name="nonexistent", arguments={}).status == "denied"


def test_high_risk_requires_confirmation(db_session):
    _add_tool(db_session, "org-1", name="charge_card", kind="human_transfer", high_risk=True,
              input_schema={"required": []})
    gw = ToolGateway(db_session)
    denied = gw.execute(organization_id="org-1", tool_name="charge_card", arguments={})
    assert denied.status == "denied" and denied.error == "confirmation_required"
    ok = gw.execute(organization_id="org-1", tool_name="charge_card", arguments={}, confirmed=True)
    assert ok.status == "succeeded"


def test_idempotency_returns_prior_result_without_reexecuting(db_session):
    _add_tool(db_session, "org-1")
    gw = ToolGateway(db_session)
    args = {"date": "2026-09-05", "slot": "11:30", "patient_phone": "+9198"}
    first = gw.execute(organization_id="org-1", tool_name="book_appointment", arguments=args,
                       idempotency_key="idem-1")
    second = gw.execute(organization_id="org-1", tool_name="book_appointment", arguments=args,
                        idempotency_key="idem-1")
    assert first.status == second.status == "succeeded"
    assert second.idempotent_replay is True
    assert first.output["booking_id"] == second.output["booking_id"]
    # Only one execution row persisted (the replay did not re-run).
    assert db_session.query(ToolExecution).filter(ToolExecution.status == "succeeded").count() == 1


def test_output_is_sanitized_to_declared_schema(db_session):
    # Output schema only allows "transferred"; "target"/"reason" must be stripped.
    _add_tool(db_session, "org-1", name="to_human", kind="human_transfer",
              input_schema={"required": []}, output_schema={"properties": {"transferred": {}}})
    gw = ToolGateway(db_session)
    res = gw.execute(organization_id="org-1", tool_name="to_human", arguments={"target": "nurse"})
    assert res.output == {"transferred": True}


def test_tools_are_tenant_scoped(db_session):
    _add_tool(db_session, "org-1")  # only org-1 has the tool
    gw = ToolGateway(db_session)
    # org-2 cannot invoke org-1's tool.
    res = gw.execute(organization_id="org-2", tool_name="book_appointment",
                     arguments={"date": "x", "slot": "y"})
    assert res.status == "denied"


def test_webhook_handler_pending_is_a_controlled_failure(db_session):
    _add_tool(db_session, "org-1", name="crm_push", kind="webhook", input_schema={"required": []})
    gw = ToolGateway(db_session)
    res = gw.execute(organization_id="org-1", tool_name="crm_push", arguments={})
    assert res.status == "failed"  # NotImplemented → controlled failure, not a crash


# --- Timeouts and failure containment -------------------------------------------

class _SleepyHandler:
    """A handler that overruns its deadline (stands in for a slow integration)."""

    def __init__(self, seconds: float) -> None:
        self._seconds = seconds

    def execute(self, arguments, *, config, ctx):
        import time
        time.sleep(self._seconds)
        return {"done": True}


class _StagingThenFailingHandler:
    """Stages a row on the session, then blows up — nothing of it may be committed."""

    def execute(self, arguments, *, config, ctx):
        from app.models import Appointment
        ctx.db.add(Appointment(organization_id=ctx.organization_id, booking_id="bkg_half", date="2026-09-10",
                               slot="9:00 AM"))
        ctx.db.flush()
        raise RuntimeError("integration exploded")


def test_handler_past_its_deadline_returns_timeout_and_is_audited(db_session):
    tool = _add_tool(db_session, "org-1", name="slow_crm", kind="webhook", input_schema={"required": []},
                     output_schema={})
    tool.timeout_ms = 50
    db_session.commit()
    gw = ToolGateway(db_session, handlers={"webhook": _SleepyHandler(0.4)})
    res = gw.execute(organization_id="org-1", tool_name="slow_crm", arguments={"x": 1}, call_id="call-9")
    assert res.status == "timeout" and res.error == "tool_timeout" and res.output is None
    assert res.cost_estimate == 0.0 and res.latency_ms >= 45
    row = db_session.query(ToolExecution).one()
    assert row.status == "timeout" and row.error == "tool_timeout" and row.call_id == "call-9"
    assert row.id == res.execution_id
    # The gateway (and its session) keep working after an abandoned handler thread.
    ok = ToolGateway(db_session, handlers={"webhook": _SleepyHandler(0.0)}).execute(
        organization_id="org-1", tool_name="slow_crm", arguments={})
    assert ok.status == "succeeded" and ok.output == {"done": True}


def test_handler_within_its_deadline_succeeds(db_session):
    _add_tool(db_session, "org-1", name="quick", kind="webhook", input_schema={"required": []}, output_schema={})
    gw = ToolGateway(db_session, handlers={"webhook": _SleepyHandler(0.01)})
    res = gw.execute(organization_id="org-1", tool_name="quick", arguments={})
    assert res.status == "succeeded" and res.output == {"done": True}


def test_handler_failure_discards_staged_rows(db_session):
    from app.models import Appointment

    _add_tool(db_session, "org-1", name="half_booking", kind="webhook", input_schema={"required": []})
    gw = ToolGateway(db_session, handlers={"webhook": _StagingThenFailingHandler()})
    res = gw.execute(organization_id="org-1", tool_name="half_booking", arguments={})
    assert res.status == "failed" and res.error == "handler_error:RuntimeError"
    assert db_session.query(Appointment).count() == 0
    assert db_session.query(ToolExecution).filter(ToolExecution.status == "failed").count() == 1


def test_new_tools_default_to_a_two_second_deadline(db_session):
    tool = _add_tool(db_session, "org-1", name="defaults")
    assert tool.timeout_ms == 2000
