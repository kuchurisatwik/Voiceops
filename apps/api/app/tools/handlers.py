"""Built-in tool handlers (mocks-first).

Handlers implement the actual action for a tool ``kind``. They receive validated,
tenant-scoped arguments and return a plain dict result; the Tool Gateway handles
authorization, schema/idempotency, sanitization, audit, and cost around them.

First-class kinds: ``calendar`` (idempotent booking) and ``human_transfer``.
``webhook`` is a generic tenant-configured integration (marked pending real egress).
"""
from __future__ import annotations

import hashlib
from typing import Protocol


class ToolHandler(Protocol):
    def execute(self, arguments: dict, *, config: dict) -> dict: ...


class CalendarHandler:
    """First-class calendar booking. Deterministic + idempotent by construction:
    the same (date, slot, patient) always yields the same booking id, so retries
    never double-book."""

    def execute(self, arguments: dict, *, config: dict) -> dict:
        date = str(arguments.get("date", ""))
        slot = str(arguments.get("slot", ""))
        patient = str(arguments.get("patient_phone", ""))
        digest = hashlib.sha256(f"{date}|{slot}|{patient}".encode()).hexdigest()[:12]
        return {"booking_id": f"bkg_{digest}", "confirmed": True, "date": date, "slot": slot}


class HumanTransferHandler:
    """First-class human transfer. Signals the runtime to hand off to a person."""

    def execute(self, arguments: dict, *, config: dict) -> dict:
        target = arguments.get("target") or config.get("default_target") or "front_desk"
        return {"transferred": True, "target": target, "reason": arguments.get("reason", "requested")}


class WebhookHandler:
    """Generic tenant-configured webhook. Real signed egress is wired when a
    tenant configures an endpoint + credentials; kept as a clear seam here."""

    def execute(self, arguments: dict, *, config: dict) -> dict:
        raise NotImplementedError(
            "Webhook egress is wired when a tenant configures an endpoint + signing "
            "secret. Configure config_json.url and provide a handler in production."
        )


def default_handlers() -> dict[str, ToolHandler]:
    return {
        "calendar": CalendarHandler(),
        "human_transfer": HumanTransferHandler(),
        "webhook": WebhookHandler(),
    }
