"""Built-in tool handlers.

Handlers implement the actual action for a tool ``kind``. They receive validated,
tenant-scoped arguments plus a ``ToolContext`` (the request's DB session, the
organization and the call) and return a plain dict result; the Tool Gateway handles
authorization, schema/idempotency, the timeout deadline, sanitization, audit, and
cost around them.

First-class kinds: ``calendar`` (book), ``calendar_lookup``, ``calendar_reschedule``, ``calendar_cancel``,
``record`` (keep what the caller asked for, no integration needed)
and ``calendar_availability`` are backed by the tenant-scoped ``appointments`` table,
so a slot booked on one call is unavailable on the next; ``human_transfer`` signals
a hand-off. ``webhook`` is a generic tenant-configured integration (marked pending
real egress).

Every calendar result is a structured dict (see each handler) so the runtime can
branch on ``available`` / ``confirmed`` / ``ok`` instead of parsing prose.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import Appointment, AppointmentStatus, CustomerRequest, RequestStatus


@dataclass
class ToolContext:
    """What a handler may touch besides its arguments: the tenant-bound session."""

    db: Session
    organization_id: str
    call_id: str | None = None
    tool_name: str | None = None
    idempotency_key: str | None = None


class ToolHandler(Protocol):
    def execute(self, arguments: dict, *, config: dict, ctx: ToolContext) -> dict: ...


# The bookable slots for any date, in chronological order. Deterministic and shared by
# every tenant until real calendars are integrated; the ``appointments`` table is what
# makes a slot unavailable.
SLOT_POOL: tuple[str, ...] = ("9:00 AM", "10:00 AM", "11:30 AM", "1:00 PM", "3:00 PM", "4:30 PM", "5:30 PM")
ACTIVE_STATUSES: tuple[str, ...] = (AppointmentStatus.BOOKED.value, AppointmentStatus.RESCHEDULED.value)
# How many alternatives to offer when a specific slot was asked for (or is taken).
MAX_ALTERNATIVES = 3

_TIME_RE = re.compile(r"^\s*(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?\s*$", re.IGNORECASE)
_DATE_FORMATS = (
    "%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y",
    "%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y", "%B %d, %Y", "%b %d, %Y",
)


# ---------------------------------------------------------------------------
# Normalisation helpers (LLM-produced arguments are spoken-language shaped)
# ---------------------------------------------------------------------------

def slot_minutes(slot: str) -> int | None:
    """Minutes since midnight for "4 PM", "4:30pm", "16:30", "4.30 p.m." … else None."""
    match = _TIME_RE.match(slot or "")
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2) or 0)
    ampm = (match.group(3) or "").replace(".", "").lower()
    if minute > 59 or hour > 23:
        return None
    if ampm:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if ampm == "pm" else 0)
    return hour * 60 + minute


def normalize_slot(slot: str) -> str:
    """Canonical "H:MM AM" form so "4pm", "16:00" and "4:00 PM" compare equal.

    Unparseable input is returned whitespace-collapsed rather than rejected: the
    pool is a suggestion list, not a validator, until real calendars land.
    """
    minutes = slot_minutes(slot)
    if minutes is None:
        return " ".join((slot or "").split())
    hour, minute = divmod(minutes, 60)
    return f"{hour % 12 or 12}:{minute:02d} {'AM' if hour < 12 else 'PM'}"


def normalize_date(value: str) -> str:
    """ISO ``YYYY-MM-DD`` for the common written forms; anything else passes through."""
    text = " ".join((value or "").split())
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return text


def _clean_phone(value) -> str | None:
    """Digits only, national form: "+91 98480-12345" and "098480 12345" both become 9848012345,
    so a caller is found by the number caller id reports however they said it when booking."""
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) > 10 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) > 10 and digits.startswith("0"):
        digits = digits[1:]
    return digits or None


def _first(arguments: dict, *keys: str) -> str:
    for key in keys:
        value = arguments.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return ""


# ---------------------------------------------------------------------------
# Appointment queries (always org-scoped through the context)
# ---------------------------------------------------------------------------

def active_appointments(ctx: ToolContext, date: str) -> list[Appointment]:
    return (
        ctx.db.query(Appointment)
        .filter(
            Appointment.organization_id == ctx.organization_id,
            Appointment.date == date,
            Appointment.status.in_(ACTIVE_STATUSES),
        )
        .order_by(Appointment.created_at.asc())
        .all()
    )


def taken_slots(ctx: ToolContext, date: str, *, exclude_id: str | None = None) -> set[str]:
    return {normalize_slot(a.slot) for a in active_appointments(ctx, date) if a.id != exclude_id}


def free_slots(ctx: ToolContext, date: str, *, exclude_id: str | None = None) -> list[str]:
    """The pool minus what is booked (chronological)."""
    taken = taken_slots(ctx, date, exclude_id=exclude_id)
    return [s for s in SLOT_POOL if s not in taken]


def nearest_slots(slots: list[str], requested: str, limit: int = MAX_ALTERNATIVES) -> list[str]:
    """Up to ``limit`` of ``slots`` closest to the requested time, chronological."""
    target = slot_minutes(requested)
    if target is None:
        chosen = slots[:limit]
    else:
        chosen = sorted(slots, key=lambda s: (abs((slot_minutes(s) or 0) - target), slot_minutes(s) or 0))[:limit]
    return [s for s in SLOT_POOL if s in chosen]


def find_booking(ctx: ToolContext, booking_id: str) -> Appointment | None:
    """Org-scoped lookup tolerant of how a caller reads an id back (case, spaces, prefix)."""
    key = re.sub(r"[\s\-]", "", booking_id or "").lower()
    if not key:
        return None
    candidates = {key}
    if key.startswith("bkg_"):
        pass
    elif key.startswith("bkg"):
        candidates.add("bkg_" + key[3:])
    else:
        candidates.add("bkg_" + key)
    return (
        ctx.db.query(Appointment)
        .filter(
            Appointment.organization_id == ctx.organization_id,
            func.lower(Appointment.booking_id).in_(sorted(candidates)),
        )
        .first()
    )


def find_upcoming_by_phone(ctx: ToolContext, phone: str | None, today: str | None = None) -> Appointment | None:
    """The caller's next active appointment (today or later), so a receptionist never needs an id."""
    phone = _clean_phone(phone)
    if not phone:
        return None
    since = today or datetime.now(UTC).date().isoformat()
    return (
        ctx.db.query(Appointment)
        .filter(
            Appointment.organization_id == ctx.organization_id,
            Appointment.patient_phone == phone,
            Appointment.status != AppointmentStatus.CANCELLED.value,
            Appointment.date >= since,
        )
        .order_by(Appointment.date.asc(), Appointment.id.asc())
        .first()
    )


def resolve_booking(ctx: ToolContext, arguments: dict) -> Appointment | None:
    """A booking by id when the caller has one, else their next upcoming booking by phone."""
    booking_id = _first(arguments, "booking_id")
    if booking_id:
        return find_booking(ctx, booking_id)
    return find_upcoming_by_phone(ctx, _first(arguments, "patient_phone", "phone_number", "phone"))


def _new_booking_id(ctx: ToolContext, date: str, slot: str, phone: str | None) -> str:
    """Short speakable id, deterministic for (org, date, slot, phone) and unique per org."""
    seed = f"{ctx.organization_id}|{date}|{slot}|{phone or ''}"
    for attempt in range(64):
        candidate = "bkg_" + hashlib.sha256(f"{seed}|{attempt}".encode()).hexdigest()[:12]
        exists = (
            ctx.db.query(Appointment.id)
            .filter(Appointment.organization_id == ctx.organization_id, Appointment.booking_id == candidate)
            .first()
        )
        if exists is None:
            return candidate
    raise RuntimeError("could not allocate a unique booking id")


def _booking_out(appt: Appointment) -> dict:
    return {
        "booking_id": appt.booking_id,
        "confirmed": True,
        "date": appt.date,
        "slot": appt.slot,
        "service": appt.service,
        "patient_name": appt.patient_name,
    }


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

class AvailabilityHandler:
    """Open slots for a date, minus what is booked for this tenant.

    Result: ``{"date", "available": bool, "slots": [...]}``. With a ``slot`` argument,
    ``available`` says whether that slot is free, ``slot`` echoes it normalised, and
    ``slots`` lists at most three free slots nearest to it.
    """

    def execute(self, arguments: dict, *, config: dict, ctx: ToolContext) -> dict:
        date = normalize_date(_first(arguments, "date"))
        requested = _first(arguments, "slot", "time")
        free = free_slots(ctx, date)
        if not requested:
            return {"date": date, "available": bool(free), "slots": free}
        wanted = normalize_slot(requested)
        return {
            "date": date,
            "slot": wanted,
            "available": wanted not in taken_slots(ctx, date),
            "slots": nearest_slots(free, wanted),
        }


class CalendarHandler:
    """Book a slot. Persists an ``Appointment`` unless the slot is already taken.

    Result: ``{"booking_id", "confirmed": true, "date", "slot", "service", "patient_name"}``
    or ``{"confirmed": false, "reason": "slot_taken", "date", "slot", "slots": [...]}``.
    The same caller re-booking the same slot gets the existing booking back (a retry
    is never a conflict and never double-books).
    """

    def execute(self, arguments: dict, *, config: dict, ctx: ToolContext) -> dict:
        date = normalize_date(_first(arguments, "date"))
        slot = normalize_slot(_first(arguments, "slot", "time"))
        phone = _clean_phone(_first(arguments, "patient_phone", "phone_number", "phone"))
        name = _first(arguments, "patient_name", "customer_name", "name") or None
        service = _first(arguments, "service") or None

        holder = next((a for a in active_appointments(ctx, date) if normalize_slot(a.slot) == slot), None)
        if holder is not None:
            if phone and holder.patient_phone == phone:
                return _booking_out(holder)
            return {
                "confirmed": False,
                "reason": "slot_taken",
                "date": date,
                "slot": slot,
                "slots": nearest_slots(free_slots(ctx, date), slot),
            }

        appt = Appointment(
            organization_id=ctx.organization_id,
            call_id=ctx.call_id,
            booking_id=_new_booking_id(ctx, date, slot, phone),
            date=date,
            slot=slot,
            service=service,
            patient_name=name,
            patient_phone=phone,
            status=AppointmentStatus.BOOKED.value,
        )
        ctx.db.add(appt)
        ctx.db.flush()
        return _booking_out(appt)


class FindAppointmentHandler:
    """Look up the caller's next appointment by phone (or a booking by id) without changing it.

    Result: ``{"found": true, "booking_id", "date", "slot", "service", "patient_name"}`` or
    ``{"found": false, "reason": "booking_not_found"}``.
    """

    def execute(self, arguments: dict, *, config: dict, ctx: ToolContext) -> dict:
        appt = resolve_booking(ctx, arguments)
        if appt is None:
            return {"found": False, "reason": "booking_not_found"}
        return {"found": True, **{k: v for k, v in _booking_out(appt).items() if k != "confirmed"}}


class RescheduleHandler:
    """Move an existing booking to a new date/slot.

    Result: ``{"ok": true, "booking_id", "rescheduled": true, "date", "slot", "service",
    "patient_name"}`` or ``{"ok": false, "reason": "booking_not_found" |
    "booking_cancelled" | "slot_taken", "booking_id", ...}`` (``slot_taken`` carries
    ``slots`` with alternatives).
    """

    def execute(self, arguments: dict, *, config: dict, ctx: ToolContext) -> dict:
        booking_id = _first(arguments, "booking_id")
        appt = resolve_booking(ctx, arguments)
        if appt is None:
            return {"ok": False, "reason": "booking_not_found", "booking_id": booking_id}
        if appt.status == AppointmentStatus.CANCELLED.value:
            return {"ok": False, "reason": "booking_cancelled", "booking_id": appt.booking_id}

        new_date = normalize_date(_first(arguments, "new_date", "date")) or appt.date
        new_slot = normalize_slot(_first(arguments, "new_slot", "slot", "time")) or appt.slot
        if new_slot in taken_slots(ctx, new_date, exclude_id=appt.id):
            return {
                "ok": False,
                "reason": "slot_taken",
                "booking_id": appt.booking_id,
                "date": new_date,
                "slot": new_slot,
                "slots": nearest_slots(free_slots(ctx, new_date, exclude_id=appt.id), new_slot),
            }

        appt.date = new_date
        appt.slot = new_slot
        appt.status = AppointmentStatus.RESCHEDULED.value
        appt.updated_at = datetime.now(UTC)
        ctx.db.flush()
        return {
            "ok": True,
            "booking_id": appt.booking_id,
            "rescheduled": True,
            "date": appt.date,
            "slot": appt.slot,
            "service": appt.service,
            "patient_name": appt.patient_name,
        }


class CancelHandler:
    """Cancel an existing booking (idempotent: cancelling twice is still ``ok``).

    Result: ``{"ok": true, "booking_id", "cancelled": true, "already_cancelled": bool,
    "date", "slot"}`` or ``{"ok": false, "reason": "booking_not_found", "booking_id"}``.
    """

    def execute(self, arguments: dict, *, config: dict, ctx: ToolContext) -> dict:
        booking_id = _first(arguments, "booking_id")
        appt = resolve_booking(ctx, arguments)
        if appt is None:
            return {"ok": False, "reason": "booking_not_found", "booking_id": booking_id}
        already = appt.status == AppointmentStatus.CANCELLED.value
        if not already:
            appt.status = AppointmentStatus.CANCELLED.value
            appt.updated_at = datetime.now(UTC)
            ctx.db.flush()
        return {
            "ok": True,
            "booking_id": appt.booking_id,
            "cancelled": True,
            "already_cancelled": already,
            "date": appt.date,
            "slot": appt.slot,
        }


class HumanTransferHandler:
    """First-class human transfer. Signals the runtime to hand off to a person."""

    def execute(self, arguments: dict, *, config: dict, ctx: ToolContext) -> dict:
        target = arguments.get("target") or config.get("default_target") or "front_desk"
        return {"transferred": True, "target": target, "reason": arguments.get("reason", "requested")}


# ---------------------------------------------------------------------------
# Record: keep what the caller asked for, with no integration to build
# ---------------------------------------------------------------------------
REFERENCE_ALPHABET = "ACDEFGHJKLMNPQRTUVWXY3479"  # no look-alikes: a reference is read out loud
SUMMARY_SKIP = ("phone", "phone_number", "contact", "mobile", "number")


def _reference(ctx: ToolContext, kind: str) -> str:
    """A short id a person can read back over the phone, unique within the organization."""
    prefix = "".join(ch for ch in (kind or "REQ").upper() if ch.isalpha())[:3] or "REQ"
    seed = f"{ctx.organization_id}|{ctx.call_id}|{ctx.tool_name}|{ctx.idempotency_key}"
    for attempt in range(64):
        digest = hashlib.sha256(f"{seed}|{attempt}|{datetime.now(UTC).timestamp()}".encode()).digest()
        body = "".join(REFERENCE_ALPHABET[b % len(REFERENCE_ALPHABET)] for b in digest[:5])
        candidate = f"{prefix}-{body}"
        taken = (
            ctx.db.query(CustomerRequest.id)
            .filter(CustomerRequest.organization_id == ctx.organization_id,
                    CustomerRequest.reference == candidate)
            .first()
        )
        if taken is None:
            return candidate
    raise RuntimeError("could not allocate a unique reference")


def summarise(arguments: dict, max_chars: int = 300) -> str:
    """One line for the list view: the caller's own words, not the field names."""
    parts = []
    for key, value in (arguments or {}).items():
        text = " ".join(str(value or "").split())
        if not text or key.lower() in SUMMARY_SKIP:
            continue
        parts.append(text if len(text) > 3 and " " in text else f"{key.replace('_', ' ')}: {text}")
    line = " · ".join(parts)
    return line[:max_chars] if line else "(no details)"


class RecordHandler:
    """Save what the job collected and hand back a reference for the agent to read out.

    Config: ``{"kind": "order"}`` labels the request (order, ticket, lead, callback...); the
    handler falls back to the tool's own name. Result: ``{"ok": true, "reference": "ORD-K7MPQ",
    "kind": "order", "recorded": true}`` — ``reference`` is what a success line reads back.
    """

    def execute(self, arguments: dict, *, config: dict, ctx: ToolContext) -> dict:
        kind = str((config or {}).get("kind") or ctx.tool_name or "request").strip()[:40]
        contact = _clean_phone(_first(arguments, "phone", "phone_number", "contact", "mobile"))
        reference = _reference(ctx, kind)
        row = CustomerRequest(
            organization_id=ctx.organization_id,
            call_id=ctx.call_id,
            reference=reference,
            kind=kind,
            summary=summarise(arguments),
            contact=contact,
            details_json=json.dumps(arguments or {}, ensure_ascii=False)[:8000],
            status=RequestStatus.NEW.value,
        )
        ctx.db.add(row)
        ctx.db.flush()
        return {"ok": True, "recorded": True, "reference": reference, "kind": kind}


# ---------------------------------------------------------------------------
# Webhook: the tenant's own system, called with a signed JSON request
# ---------------------------------------------------------------------------
WEBHOOK_DEFAULT_TIMEOUT_MS = 2000
WEBHOOK_MAX_RESPONSE_BYTES = 64 * 1024
_PRIVATE_HOSTS = ("localhost", "0.0.0.0", "metadata.google.internal")  # noqa: S104 - a denylist entry


class WebhookError(RuntimeError):
    """The endpoint answered with an error status or something that is not JSON."""


def webhook_client(timeout_s: float):
    """The HTTP client webhooks go out on (tests replace this to avoid sockets)."""
    import httpx

    return httpx.Client(timeout=httpx.Timeout(timeout_s, connect=min(timeout_s, 1.0)), follow_redirects=False)


def _host_is_private(hostname: str) -> bool:
    import ipaddress

    host = (hostname or "").strip("[]").lower()
    if not host or host in _PRIVATE_HOSTS or host.endswith(".local") or host.endswith(".internal"):
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False  # a DNS name: resolution is the network's business (egress allowlist in prod)
    return addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved or addr.is_multicast


def read_path(data, path: str):
    """``a.b.0.c`` over nested dicts/lists; None when any step is missing."""
    cur = data
    for part in [x for x in (path or "").replace("$.", "").split(".") if x]:
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def sign_webhook(secret: str, timestamp: str, body: bytes) -> str:
    """HMAC-SHA256 over ``"<timestamp>.<body>"``, the same scheme as the internal event channel."""
    import hmac

    return hmac.new(secret.encode("utf-8"), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


class WebhookHandler:
    """POST the tool call to the tenant's endpoint and hand its JSON answer back to the agent.

    Request (JSON): ``{"tool", "arguments", "call_id", "organization_id", "idempotency_key",
    "timestamp"}``. Headers: ``X-VoiceOps-Timestamp``, ``X-VoiceOps-Signature`` (HMAC-SHA256 of
    ``"<timestamp>.<raw body>"`` with the tool's ``secret``; absent when no secret is configured),
    ``Idempotency-Key`` and any ``headers`` from the config. The endpoint must answer 2xx with a
    JSON object; ``response_map`` (``data.id``) copies one field into ``value`` for the agent to
    read back. A non-2xx status or a non-JSON body fails the tool (the engine retries once, then
    hands over); a slow endpoint hits the tool's ``timeout_ms``.
    """

    def execute(self, arguments: dict, *, config: dict, ctx: ToolContext) -> dict:
        import json as _json
        import time as _time
        from urllib.parse import urlsplit

        import httpx

        from app.config import get_settings

        url = str((config or {}).get("url") or "").strip()
        if not url:
            raise WebhookError("webhook_not_configured")
        parts = urlsplit(url)
        local = get_settings().environment == "local"
        if parts.scheme not in ("https", "http") or (parts.scheme == "http" and not local):
            raise WebhookError("webhook_https_required")
        if _host_is_private(parts.hostname or "") and not local:
            raise WebhookError("webhook_private_host_blocked")

        timeout_s = max(int((config or {}).get("timeout_ms") or WEBHOOK_DEFAULT_TIMEOUT_MS), 200) / 1000.0
        timestamp = str(int(_time.time()))
        idem = ctx.idempotency_key or hashlib.sha256(
            f"{ctx.organization_id}|{ctx.call_id}|{ctx.tool_name}|{_json.dumps(arguments, sort_keys=True)}".encode()
        ).hexdigest()[:32]
        payload = {
            "tool": ctx.tool_name, "arguments": arguments, "call_id": ctx.call_id,
            "organization_id": ctx.organization_id, "idempotency_key": idem, "timestamp": timestamp,
        }
        body = _json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json",
                   "User-Agent": "VoiceOps-Webhook/1", "X-VoiceOps-Timestamp": timestamp, "Idempotency-Key": idem}
        extra = (config or {}).get("headers")
        if isinstance(extra, dict):
            headers.update({str(k): str(v) for k, v in extra.items()})
        secret = str((config or {}).get("secret") or "").strip()
        if secret:
            headers["X-VoiceOps-Signature"] = "sha256=" + sign_webhook(secret, timestamp, body)
        method = str((config or {}).get("method") or "POST").upper()

        try:
            with webhook_client(timeout_s) as client:
                resp = client.request(method, url, content=body, headers=headers)
        except httpx.TimeoutException as err:
            raise TimeoutError("webhook_timeout") from err  # the gateway records status "timeout"
        except httpx.HTTPError as err:
            raise WebhookError(f"webhook_unreachable:{type(err).__name__}") from err
        if not 200 <= resp.status_code < 300:
            raise WebhookError(f"webhook_http_{resp.status_code}")
        if len(resp.content) > WEBHOOK_MAX_RESPONSE_BYTES:
            raise WebhookError("webhook_response_too_large")
        try:
            data = resp.json() if resp.content else {}
        except ValueError as err:
            raise WebhookError("webhook_not_json") from err
        if not isinstance(data, dict):
            data = {"result": data}
        out = dict(data)
        out.setdefault("ok", True)
        mapping = (config or {}).get("response_map")
        if isinstance(mapping, str) and mapping.strip():
            mapped = read_path(data, mapping.strip())
            out["value"] = mapped
            # A job's closing line says {reference}; the tenant's own id fills it, so the same
            # wording works whether the job is recorded here or sent to their system.
            if isinstance(mapped, (str, int, float)) and "reference" not in out:
                out["reference"] = mapped
        return out


def default_handlers() -> dict[str, ToolHandler]:
    return {
        "calendar": CalendarHandler(),
        "calendar_lookup": FindAppointmentHandler(),
        "record": RecordHandler(),
        "calendar_reschedule": RescheduleHandler(),
        "calendar_cancel": CancelHandler(),
        "calendar_availability": AvailabilityHandler(),
        "human_transfer": HumanTransferHandler(),
        "webhook": WebhookHandler(),
    }
