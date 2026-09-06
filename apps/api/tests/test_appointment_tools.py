"""Calendar tools backed by real, tenant-scoped appointments.

Availability, booking, reschedule and cancel all run through the Tool Gateway (so
they get the same authz / schema / idempotency / audit / cost treatment) and read
and write the ``appointments`` table: a slot booked on one call is refused on the
next, rescheduling frees the old slot, cancelling frees the slot again, and one
tenant's bookings never affect another's.
"""
import json

import pytest

from app.models import Appointment, ToolDefinition, ToolExecution
from app.tools.gateway import ToolGateway
from app.tools.handlers import SLOT_POOL, normalize_date, normalize_slot, slot_minutes

BOOKING_KEYS = {"booking_id", "confirmed", "date", "slot", "service", "patient_name"}


def _add_tool(db, org, *, name, kind, required, output_props=None, timeout_ms=2000):
    tool = ToolDefinition(
        organization_id=org, name=name, kind=kind,
        input_schema_json=json.dumps({"required": required}),
        output_schema_json=json.dumps({"properties": {k: {} for k in output_props}}) if output_props else None,
        enabled=True, high_risk=False, cost_inr=0.1, config_json=None, timeout_ms=timeout_ms,
    )
    db.add(tool)
    db.commit()
    db.refresh(tool)
    return tool


def _calendar_tools(db, org) -> ToolGateway:
    _add_tool(db, org, name="check_availability", kind="calendar_availability", required=["date"])
    _add_tool(db, org, name="book_appointment", kind="calendar", required=["date", "slot", "patient_phone"])
    _add_tool(db, org, name="reschedule_appointment", kind="calendar_reschedule",
              required=["booking_id", "new_date", "new_slot"])
    _add_tool(db, org, name="cancel_appointment", kind="calendar_cancel", required=["booking_id"])
    return ToolGateway(db)


def _run(gw, org, name, call_id=None, **arguments):
    res = gw.execute(organization_id=org, tool_name=name, arguments=arguments, call_id=call_id)
    assert res.status == "succeeded", (res.status, res.error)
    return res.output


def _book(gw, org, date, slot, phone, **extra):
    return _run(gw, org, "book_appointment", date=date, slot=slot, patient_phone=phone, **extra)


# --- Normalisation helpers ----------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("4 PM", "4:00 PM"), ("4pm", "4:00 PM"), ("16:00", "4:00 PM"), ("4.30 p.m.", "4:30 PM"),
    ("11:30", "11:30 AM"), ("11:30 AM", "11:30 AM"), ("09:00", "9:00 AM"), ("12 pm", "12:00 PM"),
    ("12:15 am", "12:15 AM"), ("  morning  slot ", "morning slot"),
])
def test_normalize_slot(raw, expected):
    assert normalize_slot(raw) == expected


def test_slot_minutes_rejects_nonsense():
    assert slot_minutes("25:00") is None and slot_minutes("13 pm") is None and slot_minutes("") is None
    assert slot_minutes("4:30 PM") == 16 * 60 + 30


@pytest.mark.parametrize("raw,expected", [
    ("2026-09-10", "2026-09-10"), ("10/09/2026", "2026-09-10"), ("10-09-2026", "2026-09-10"),
    ("10 September 2026", "2026-09-10"), ("September 10, 2026", "2026-09-10"), ("next tuesday", "next tuesday"),
])
def test_normalize_date(raw, expected):
    assert normalize_date(raw) == expected


# --- Availability -------------------------------------------------------------

def test_availability_lists_full_pool_when_nothing_booked(db_session):
    gw = _calendar_tools(db_session, "org-1")
    out = _run(gw, "org-1", "check_availability", date="2026-09-10")
    assert out == {"date": "2026-09-10", "available": True, "slots": list(SLOT_POOL)}


def test_availability_reflects_bookings(db_session):
    gw = _calendar_tools(db_session, "org-1")
    _book(gw, "org-1", "2026-09-10", "4:30 PM", "+919000000001")
    out = _run(gw, "org-1", "check_availability", date="2026-09-10")
    assert out["available"] is True
    assert "4:30 PM" not in out["slots"] and len(out["slots"]) == len(SLOT_POOL) - 1
    # Another date is untouched.
    assert _run(gw, "org-1", "check_availability", date="2026-09-11")["slots"] == list(SLOT_POOL)


def test_availability_for_a_specific_slot(db_session):
    gw = _calendar_tools(db_session, "org-1")
    _book(gw, "org-1", "2026-09-10", "4:30 PM", "+919000000001")
    taken = _run(gw, "org-1", "check_availability", date="2026-09-10", slot="4:30pm")
    assert taken["available"] is False and taken["slot"] == "4:30 PM"
    # At most three alternatives, the ones nearest to the requested time, chronological.
    assert taken["slots"] == ["1:00 PM", "3:00 PM", "5:30 PM"]

    free = _run(gw, "org-1", "check_availability", date="2026-09-10", slot="10 am")
    assert free["available"] is True and free["slot"] == "10:00 AM"
    assert "10:00 AM" in free["slots"] and len(free["slots"]) <= 3


def test_availability_when_every_slot_is_booked(db_session):
    gw = _calendar_tools(db_session, "org-1")
    for i, slot in enumerate(SLOT_POOL):
        assert _book(gw, "org-1", "2026-09-10", slot, f"+9190000000{i:02d}")["confirmed"] is True
    out = _run(gw, "org-1", "check_availability", date="2026-09-10")
    assert out == {"date": "2026-09-10", "available": False, "slots": []}


# --- Booking ------------------------------------------------------------------

def test_booking_persists_a_structured_confirmation(db_session):
    gw = _calendar_tools(db_session, "org-1")
    out = _run(gw, "org-1", "book_appointment", call_id="call-1", date="2026-09-10", slot="11:30 AM",
               patient_phone="+91 90000 00001", patient_name="Ravi", service="cleaning")
    assert set(out) == BOOKING_KEYS
    assert out["confirmed"] is True and out["booking_id"].startswith("bkg_")
    assert out["date"] == "2026-09-10" and out["slot"] == "11:30 AM"
    assert out["service"] == "cleaning" and out["patient_name"] == "Ravi"

    row = db_session.query(Appointment).one()
    assert row.organization_id == "org-1" and row.call_id == "call-1" and row.status == "booked"
    assert row.booking_id == out["booking_id"] and row.patient_phone == "9000000001"
    assert db_session.query(ToolExecution).filter(ToolExecution.status == "succeeded").count() == 1


def test_double_booking_is_refused_with_alternatives(db_session):
    gw = _calendar_tools(db_session, "org-1")
    first = _book(gw, "org-1", "2026-09-10", "4:30 PM", "+919000000001")
    second = _book(gw, "org-1", "2026-09-10", "4:30 PM", "+919000000002")
    assert first["confirmed"] is True
    assert second == {"confirmed": False, "reason": "slot_taken", "date": "2026-09-10", "slot": "4:30 PM",
                      "slots": ["1:00 PM", "3:00 PM", "5:30 PM"]}
    assert db_session.query(Appointment).count() == 1


def test_same_caller_rebooking_same_slot_is_not_a_conflict(db_session):
    gw = _calendar_tools(db_session, "org-1")
    first = _book(gw, "org-1", "2026-09-10", "4:30 PM", "+919000000001")
    again = _book(gw, "org-1", "2026-09-10", "16:30", "+91 9000000001")
    assert again["confirmed"] is True and again["booking_id"] == first["booking_id"]
    assert db_session.query(Appointment).count() == 1


def test_booking_normalises_spoken_dates_and_times(db_session):
    gw = _calendar_tools(db_session, "org-1")
    out = _book(gw, "org-1", "10/09/2026", "4pm", "+919000000001")
    assert out["date"] == "2026-09-10" and out["slot"] == "4:00 PM"
    # The same moment written differently is the same slot.
    clash = _book(gw, "org-1", "2026-09-10", "16:00", "+919000000002")
    assert clash["confirmed"] is False and clash["reason"] == "slot_taken"


def test_booking_ids_stay_unique_after_a_cancel_and_rebook(db_session):
    gw = _calendar_tools(db_session, "org-1")
    first = _book(gw, "org-1", "2026-09-10", "9:00 AM", "+919000000001")
    assert _run(gw, "org-1", "cancel_appointment", booking_id=first["booking_id"])["ok"] is True
    second = _book(gw, "org-1", "2026-09-10", "9:00 AM", "+919000000001")
    assert second["confirmed"] is True and second["booking_id"] != first["booking_id"]
    assert db_session.query(Appointment).count() == 2


# --- Reschedule ---------------------------------------------------------------

def test_reschedule_moves_the_booking_and_frees_the_old_slot(db_session):
    gw = _calendar_tools(db_session, "org-1")
    booking = _book(gw, "org-1", "2026-09-10", "3:00 PM", "+919000000001", service="filling")
    out = _run(gw, "org-1", "reschedule_appointment", booking_id=booking["booking_id"],
               new_date="2026-09-12", new_slot="10 am")
    assert out == {"ok": True, "booking_id": booking["booking_id"], "rescheduled": True,
                   "date": "2026-09-12", "slot": "10:00 AM", "service": "filling", "patient_name": None}
    assert db_session.query(Appointment).one().status == "rescheduled"
    assert "3:00 PM" in _run(gw, "org-1", "check_availability", date="2026-09-10")["slots"]
    assert "10:00 AM" not in _run(gw, "org-1", "check_availability", date="2026-09-12")["slots"]


def test_reschedule_refuses_a_taken_slot(db_session):
    gw = _calendar_tools(db_session, "org-1")
    mine = _book(gw, "org-1", "2026-09-10", "9:00 AM", "+919000000001")
    _book(gw, "org-1", "2026-09-10", "10:00 AM", "+919000000002")
    out = _run(gw, "org-1", "reschedule_appointment", booking_id=mine["booking_id"],
               new_date="2026-09-10", new_slot="10:00 AM")
    assert out["ok"] is False and out["reason"] == "slot_taken"
    assert out["booking_id"] == mine["booking_id"] and out["date"] == "2026-09-10" and out["slot"] == "10:00 AM"
    # Alternatives exclude both taken slots, but include the caller's own current slot.
    assert "10:00 AM" not in out["slots"] and len(out["slots"]) <= 3
    assert db_session.query(Appointment).filter(Appointment.booking_id == mine["booking_id"]).one().slot == "9:00 AM"


def test_reschedule_unknown_or_cancelled_booking(db_session):
    gw = _calendar_tools(db_session, "org-1")
    missing = _run(gw, "org-1", "reschedule_appointment", booking_id="bkg_nope", new_date="2026-09-12",
                   new_slot="1:00 PM")
    assert missing == {"ok": False, "reason": "booking_not_found", "booking_id": "bkg_nope"}
    booking = _book(gw, "org-1", "2026-09-10", "9:00 AM", "+919000000001")
    _run(gw, "org-1", "cancel_appointment", booking_id=booking["booking_id"])
    gone = _run(gw, "org-1", "reschedule_appointment", booking_id=booking["booking_id"], new_date="2026-09-12",
                new_slot="1:00 PM")
    assert gone == {"ok": False, "reason": "booking_cancelled", "booking_id": booking["booking_id"]}


# --- Cancel -------------------------------------------------------------------

def test_cancel_frees_the_slot_and_is_idempotent(db_session):
    gw = _calendar_tools(db_session, "org-1")
    booking = _book(gw, "org-1", "2026-09-10", "5:30 PM", "+919000000001")
    out = _run(gw, "org-1", "cancel_appointment", booking_id=booking["booking_id"])
    assert out == {"ok": True, "booking_id": booking["booking_id"], "cancelled": True, "already_cancelled": False,
                   "date": "2026-09-10", "slot": "5:30 PM"}
    assert db_session.query(Appointment).one().status == "cancelled"
    assert "5:30 PM" in _run(gw, "org-1", "check_availability", date="2026-09-10")["slots"]
    again = _run(gw, "org-1", "cancel_appointment", booking_id=booking["booking_id"])
    assert again["ok"] is True and again["already_cancelled"] is True


def test_cancel_unknown_booking(db_session):
    gw = _calendar_tools(db_session, "org-1")
    assert _run(gw, "org-1", "cancel_appointment", booking_id="bkg_nope") == {
        "ok": False, "reason": "booking_not_found", "booking_id": "bkg_nope"}


def test_booking_id_lookup_tolerates_how_callers_read_it_back(db_session):
    gw = _calendar_tools(db_session, "org-1")
    booking = _book(gw, "org-1", "2026-09-10", "9:00 AM", "+919000000001")
    digest = booking["booking_id"].removeprefix("bkg_")
    for spoken in (booking["booking_id"].upper(), f"BKG {digest}", digest, f"bkg-{digest}"):
        out = _run(gw, "org-1", "cancel_appointment", booking_id=spoken)
        assert out["ok"] is True and out["booking_id"] == booking["booking_id"], spoken


# --- Gateway integration -----------------------------------------------------

def test_missing_required_arguments_fail_validation(db_session):
    gw = _calendar_tools(db_session, "org-1")
    res = gw.execute(organization_id="org-1", tool_name="reschedule_appointment", arguments={"booking_id": "x"})
    assert res.status == "failed" and "missing_arguments" in res.error
    res = gw.execute(organization_id="org-1", tool_name="check_availability", arguments={})
    assert res.status == "failed" and "missing_arguments" in res.error
    assert db_session.query(Appointment).count() == 0


def test_output_is_sanitized_to_the_declared_schema(db_session):
    _add_tool(db_session, "org-1", name="check_availability", kind="calendar_availability", required=["date"],
              output_props=["date", "slots"])
    gw = ToolGateway(db_session)
    out = _run(gw, "org-1", "check_availability", date="2026-09-10")
    assert set(out) == {"date", "slots"}


def test_idempotent_replay_does_not_book_twice(db_session):
    gw = _calendar_tools(db_session, "org-1")
    args = {"date": "2026-09-10", "slot": "1:00 PM", "patient_phone": "+919000000001"}
    first = gw.execute(organization_id="org-1", tool_name="book_appointment", arguments=args, idempotency_key="k1")
    second = gw.execute(organization_id="org-1", tool_name="book_appointment", arguments=args, idempotency_key="k1")
    assert second.idempotent_replay is True and second.output == first.output
    assert db_session.query(Appointment).count() == 1


# --- Tenant isolation ---------------------------------------------------------

def test_appointments_are_tenant_isolated(db_session):
    gw1 = _calendar_tools(db_session, "org-1")
    gw2 = _calendar_tools(db_session, "org-2")
    mine = _book(gw1, "org-1", "2026-09-10", "9:00 AM", "+919000000001")

    # The other tenant still sees the slot as free and can book it for its own calendar.
    assert "9:00 AM" in _run(gw2, "org-2", "check_availability", date="2026-09-10")["slots"]
    theirs = _book(gw2, "org-2", "2026-09-10", "9:00 AM", "+919000000009")
    assert theirs["confirmed"] is True and theirs["booking_id"] != mine["booking_id"]

    # It can neither see, move nor cancel the first tenant's booking.
    assert _run(gw2, "org-2", "cancel_appointment", booking_id=mine["booking_id"])["reason"] == "booking_not_found"
    assert _run(gw2, "org-2", "reschedule_appointment", booking_id=mine["booking_id"], new_date="2026-09-11",
                new_slot="10:00 AM")["reason"] == "booking_not_found"
    rows = db_session.query(Appointment).filter(Appointment.organization_id == "org-1").all()
    assert len(rows) == 1 and rows[0].status == "booked" and rows[0].slot == "9:00 AM"


# --- Finding a booking by phone (no ids read over the phone) -------------------

def _with_lookup(db, org) -> ToolGateway:
    gw = _calendar_tools(db, org)
    _add_tool(db, org, name="find_appointment", kind="calendar_lookup", required=[])
    return gw


def test_find_appointment_by_phone_returns_the_next_upcoming_booking(db_session):
    org = "org-lookup"
    gw = _with_lookup(db_session, org)
    _book(gw, org, "2099-03-02", "10:00 AM", "9848012345", service="cleaning", patient_name="Ravi")
    _book(gw, org, "2099-03-01", "4:00 PM", "9848012345", service="root canal", patient_name="Ravi")
    out = _run(gw, org, "find_appointment", phone="+91 98480 12345")
    assert out["found"] is True and out["date"] == "2099-03-01" and out["slot"] == "4:00 PM"
    assert out["service"] == "root canal" and out["booking_id"].startswith("bkg_")


def test_find_appointment_unknown_phone_or_other_tenant(db_session):
    org = "org-lookup-2"
    gw = _with_lookup(db_session, org)
    _book(gw, org, "2099-03-01", "4:00 PM", "9848012345")
    assert _run(gw, org, "find_appointment", phone="9000000000") == {"found": False, "reason": "booking_not_found"}
    other = _with_lookup(db_session, "org-lookup-3")
    assert _run(other, "org-lookup-3", "find_appointment", phone="9848012345")["found"] is False


def test_cancel_and_reschedule_by_phone(db_session):
    org = "org-lookup-4"
    gw = _with_lookup(db_session, org)
    booked = _book(gw, org, "2099-03-01", "4:00 PM", "9848012345", service="root canal")
    moved = _run(gw, org, "reschedule_appointment", booking_id="", phone="9848012345",
                 new_date="2099-03-02", new_slot="11:30 AM")
    assert moved["ok"] is True and moved["booking_id"] == booked["booking_id"] and moved["date"] == "2099-03-02"
    cancelled = _run(gw, org, "cancel_appointment", booking_id="", phone="9848012345")
    assert cancelled["ok"] is True and cancelled["booking_id"] == booked["booking_id"]
    # Cancelled bookings are no longer found; a second cancel by phone reports not found.
    assert _run(gw, org, "find_appointment", phone="9848012345")["found"] is False
    assert _run(gw, org, "cancel_appointment", booking_id="", phone="9848012345")["ok"] is False
