"""Tool Gateway — validates and executes tool calls (05-ai/tool-specification).

Pipeline for every call (fail closed at each step):
  1. lookup      — tenant-scoped tool definition (denied if missing/disabled)
  2. authorize   — high-risk tools require explicit confirmation/approval
  3. validate    — arguments checked against the tool's input schema
  4. idempotency — a repeated idempotency_key returns the prior result
  5. execute     — the handler runs in a worker thread under the tool's timeout_ms
  6. sanitize    — result shaped to the output schema (no leaking internals)
  7. audit+cost  — an append-only tool_executions row with timing, status, INR cost

The LLM never reaches the database or a business API — only this gateway does.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import set_tenant_context
from app.models import ToolDefinition, ToolExecution
from app.tools.handlers import ToolContext, ToolHandler, default_handlers

# Deadline used when a tool definition carries no timeout (legacy rows).
DEFAULT_TIMEOUT_MS = 2000
# What the idempotency_key column holds. A longer key (one built from a call id and the caller's own
# words ran to 242 characters) is stored as its digest: Postgres would refuse it outright.
_KEY_LENGTH = ToolExecution.__table__.c.idempotency_key.type.length


@dataclass(frozen=True)
class BuiltinTool:
    kind: str
    config: dict
    required: tuple[str, ...]
    description: str


# Tools the conversation engine itself relies on, so every business has them without setting
# anything up. take_message is how a callback promised on a call reaches the business: it used to
# be answered inside the worker, which recorded nothing a business could see (5 callbacks taken,
# 0 kept, measured 2026-09-25). A business that defined its own take_message keeps it; one that
# switched it off stays switched off - only a missing definition is filled in.
BUILTIN_TOOLS: dict[str, BuiltinTool] = {
    "take_message": BuiltinTool(
        kind="record", config={"kind": "callback"}, required=("phone",),
        description="Keeps a caller's request to be called back, with their name and number."),
}


def _builtin_definition(db: Session, organization_id: str, tool_name: str) -> ToolDefinition | None:
    """Create the built-in definition for this business on first use; None if not a built-in.

    Committed before the tool runs, so a handler that fails or times out on that first call cannot
    take the definition down with it. Two calls creating it at the same moment: the second finds
    the first one's row (organization and name are unique) instead of failing the caller.
    """
    spec = BUILTIN_TOOLS.get(tool_name)
    if spec is None:
        return None
    tool = ToolDefinition(
        organization_id=organization_id, name=tool_name, kind=spec.kind, description=spec.description,
        input_schema_json=json.dumps({"required": list(spec.required)}),
        config_json=json.dumps(spec.config), enabled=True, high_risk=False, cost_inr=0.0,
        timeout_ms=DEFAULT_TIMEOUT_MS,
    )
    db.add(tool)
    try:
        db.commit()        # the after_begin listener puts the tenant back on the next transaction
    except IntegrityError:
        db.rollback()
        return (db.query(ToolDefinition)
                .filter(ToolDefinition.organization_id == organization_id, ToolDefinition.name == tool_name)
                .first())
    return tool


def is_builtin_definition(tool: ToolDefinition) -> bool:
    """True for a definition exactly as the platform creates it (not one the owner configured)."""
    spec = BUILTIN_TOOLS.get(tool.name)
    return spec is not None and tool.kind == spec.kind and _loads(tool.config_json) == spec.config


def _storable_key(key: str | None) -> str | None:
    """The key as stored and looked up: itself when it fits the column, else its digest."""
    if key is None or len(key) <= _KEY_LENGTH:
        return key
    return "sha256:" + hashlib.sha256(key.encode("utf-8")).hexdigest()


class ToolError(Exception):
    """Raised for a denied/invalid tool call (maps to a controlled result)."""


@dataclass
class ToolResult:
    status: str  # succeeded | failed | denied | timeout
    output: dict | None
    latency_ms: int
    cost_estimate: float
    error: str | None = None
    execution_id: str | None = None
    idempotent_replay: bool = False


def _loads(text: str | None) -> dict:
    return json.loads(text) if text else {}


def run_with_deadline(fn, /, *args, timeout_s: float, **kwargs):
    """Run ``fn`` in a daemon worker thread and wait at most ``timeout_s`` for it.

    Raises ``concurrent.futures.TimeoutError`` past the deadline. Python cannot cancel
    a running thread, so an overrunning handler is *abandoned*: it keeps running in
    the background and its eventual result is dropped. A daemon thread (rather than a
    pool) means a wedged integration never blocks interpreter shutdown either.
    """
    future: Future = Future()

    def _runner() -> None:
        if not future.set_running_or_notify_cancel():
            return
        try:
            future.set_result(fn(*args, **kwargs))
        except BaseException as err:  # noqa: BLE001 - delivered to the waiting caller
            future.set_exception(err)

    threading.Thread(target=_runner, name="tool-handler", daemon=True).start()
    return future.result(timeout=timeout_s)


class ToolGateway:
    def __init__(self, db: Session, handlers: dict[str, ToolHandler] | None = None) -> None:
        self._db = db
        self._handlers = handlers or default_handlers()

    def execute(
        self,
        *,
        organization_id: str,
        tool_name: str,
        arguments: dict,
        call_id: str | None = None,
        idempotency_key: str | None = None,
        confirmed: bool = False,
    ) -> ToolResult:
        idempotency_key = _storable_key(idempotency_key)
        # 1. Lookup — strictly tenant-scoped.
        tool = (
            self._db.query(ToolDefinition)
            .filter(ToolDefinition.organization_id == organization_id, ToolDefinition.name == tool_name)
            .first()
        )
        if tool is None:
            tool = _builtin_definition(self._db, organization_id, tool_name)
        if tool is None or not tool.enabled:
            return self._record(organization_id, tool, call_id, idempotency_key, arguments,
                                 status="denied", output=None, error="tool_not_available",
                                 latency_ms=0, cost=0.0)

        # 4a. Idempotency — return the prior successful result for a repeated key.
        if idempotency_key:
            prior = (
                self._db.query(ToolExecution)
                .filter(
                    ToolExecution.organization_id == organization_id,
                    ToolExecution.tool_id == tool.id,
                    ToolExecution.idempotency_key == idempotency_key,
                    ToolExecution.status == "succeeded",
                )
                .first()
            )
            if prior is not None:
                return ToolResult(
                    status="succeeded", output=_loads(prior.output_json),
                    latency_ms=prior.latency_ms or 0, cost_estimate=prior.cost_estimate or 0.0,
                    execution_id=prior.id, idempotent_replay=True,
                )

        # 2. Authorization — high-risk actions require explicit confirmation.
        if tool.high_risk and not confirmed:
            return self._record(organization_id, tool, call_id, idempotency_key, arguments,
                                 status="denied", output=None, error="confirmation_required",
                                 latency_ms=0, cost=0.0)

        # 3. Input validation against the declared schema (required keys).
        schema = _loads(tool.input_schema_json)
        missing = [k for k in schema.get("required", []) if k not in arguments]
        if missing:
            return self._record(organization_id, tool, call_id, idempotency_key, arguments,
                                 status="failed", output=None,
                                 error=f"missing_arguments:{','.join(missing)}", latency_ms=0, cost=0.0)

        handler = self._handlers.get(tool.kind)
        if handler is None:
            return self._record(organization_id, tool, call_id, idempotency_key, arguments,
                                 status="failed", output=None, error=f"no_handler:{tool.kind}",
                                 latency_ms=0, cost=0.0)

        # 5. Execute (handler) under the tool's deadline. 6. Sanitize to the output schema.
        ctx = ToolContext(db=self._db, organization_id=organization_id, call_id=call_id, tool_name=tool.name,
                          idempotency_key=idempotency_key)
        timeout_s = max(int(tool.timeout_ms or DEFAULT_TIMEOUT_MS), 1) / 1000.0
        started = time.perf_counter()
        try:
            raw = run_with_deadline(
                handler.execute, arguments, config=_loads(tool.config_json), ctx=ctx, timeout_s=timeout_s
            )
        except FutureTimeout:
            # The handler thread may still be using the request session, so the audit row
            # is written through a session of its own (fresh connection on Postgres).
            latency_ms = int((time.perf_counter() - started) * 1000)
            return self._record_detached(organization_id, tool, call_id, idempotency_key, arguments,
                                          status="timeout", error="tool_timeout", latency_ms=latency_ms)
        except NotImplementedError as err:
            return self._record(organization_id, tool, call_id, idempotency_key, arguments,
                                 status="failed", output=None, error=str(err)[:255],
                                 latency_ms=int((time.perf_counter() - started) * 1000), cost=0.0)
        except Exception as err:  # noqa: BLE001 - handler failures become controlled results
            # Discard whatever the handler had staged (e.g. a half-written booking) before
            # the audit row is committed.
            self._db.rollback()
            return self._record(organization_id, tool, call_id, idempotency_key, arguments,
                                 status="failed", output=None, error=f"handler_error:{type(err).__name__}",
                                 latency_ms=int((time.perf_counter() - started) * 1000), cost=0.0)
        latency_ms = int((time.perf_counter() - started) * 1000)
        output = self._sanitize(raw if isinstance(raw, dict) else {"result": raw}, _loads(tool.output_schema_json))
        if tool.kind == "record" and isinstance(raw, dict) and raw.get("reference"):
            # The reference ties this audit row to the request it created (the Overview counts
            # open callbacks by it); an owner's output schema must not cut that link.
            output = {**output, "reference": raw["reference"]}

        # 7. Audit + cost.
        return self._record(organization_id, tool, call_id, idempotency_key, arguments,
                            status="succeeded", output=output, error=None,
                            latency_ms=latency_ms, cost=tool.cost_inr)

    @staticmethod
    def _sanitize(raw: dict, output_schema: dict) -> dict:
        """Keep only declared output properties (never leak internals). If no
        schema is declared, pass the handler result through as-is."""
        allowed = output_schema.get("properties")
        if not allowed:
            return raw
        return {k: v for k, v in raw.items() if k in allowed}

    def _record_detached(self, organization_id, tool, call_id, idempotency_key, arguments,
                         *, status, error, latency_ms) -> ToolResult:
        """Persist an audit row without touching the request session (timeout path)."""
        bind = self._db.get_bind()
        with Session(bind=bind, expire_on_commit=False) as audit_db:
            set_tenant_context(audit_db, organization_id)
            return self._record(organization_id, tool, call_id, idempotency_key, arguments,
                                status=status, output=None, error=error, latency_ms=latency_ms,
                                cost=0.0, db=audit_db)

    def _record(self, organization_id, tool, call_id, idempotency_key, arguments,
                *, status, output, error, latency_ms, cost, db: Session | None = None) -> ToolResult:
        db = db or self._db
        row = ToolExecution(
            organization_id=organization_id,
            tool_id=tool.id if tool is not None else "unknown",
            call_id=call_id,
            idempotency_key=idempotency_key,
            status=status,
            arguments_json=json.dumps(arguments) if arguments else None,
            output_json=json.dumps(output) if output else None,
            error=error,
            latency_ms=latency_ms,
            cost_estimate=cost,
        )
        # A denied call to an unknown tool has no FK target; skip persistence then.
        if tool is not None:
            db.add(row)
            db.commit()
            db.refresh(row)
        return ToolResult(status=status, output=output, latency_ms=latency_ms,
                          cost_estimate=cost, error=error,
                          execution_id=row.id if tool is not None else None)
