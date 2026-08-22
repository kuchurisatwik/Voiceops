"""Tool Gateway — validates and executes tool calls (05-ai/tool-specification).

Pipeline for every call (fail closed at each step):
  1. lookup      — tenant-scoped tool definition (denied if missing/disabled)
  2. authorize   — high-risk tools require explicit confirmation/approval
  3. validate    — arguments checked against the tool's input schema
  4. idempotency — a repeated idempotency_key returns the prior result
  5. execute     — the handler runs (bounded by the tool's timeout policy)
  6. sanitize    — result shaped to the output schema (no leaking internals)
  7. audit+cost  — an append-only tool_executions row with timing, status, INR cost

The LLM never reaches the database or a business API — only this gateway does.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models import ToolDefinition, ToolExecution
from app.tools.handlers import ToolHandler, default_handlers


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
        # 1. Lookup — strictly tenant-scoped.
        tool = (
            self._db.query(ToolDefinition)
            .filter(ToolDefinition.organization_id == organization_id, ToolDefinition.name == tool_name)
            .first()
        )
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

        # 5. Execute (handler). 6. Sanitize to the output schema.
        started = time.perf_counter()
        try:
            raw = handler.execute(arguments, config=_loads(tool.config_json))
        except NotImplementedError as err:
            return self._record(organization_id, tool, call_id, idempotency_key, arguments,
                                 status="failed", output=None, error=str(err)[:255],
                                 latency_ms=int((time.perf_counter() - started) * 1000), cost=0.0)
        except Exception as err:  # noqa: BLE001 - handler failures become controlled results
            return self._record(organization_id, tool, call_id, idempotency_key, arguments,
                                 status="failed", output=None, error=f"handler_error:{type(err).__name__}",
                                 latency_ms=int((time.perf_counter() - started) * 1000), cost=0.0)
        latency_ms = int((time.perf_counter() - started) * 1000)
        output = self._sanitize(raw, _loads(tool.output_schema_json))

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

    def _record(self, organization_id, tool, call_id, idempotency_key, arguments,
                *, status, output, error, latency_ms, cost) -> ToolResult:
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
            self._db.add(row)
            self._db.commit()
            self._db.refresh(row)
        return ToolResult(status=status, output=output, latency_ms=latency_ms,
                          cost_estimate=cost, error=error,
                          execution_id=row.id if tool is not None else None)
