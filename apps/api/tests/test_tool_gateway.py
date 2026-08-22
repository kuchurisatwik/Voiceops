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
