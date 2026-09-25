"""Conversation engine scenarios: deterministic booking, corrections, escalation, languages.

These drive the state machine with scripted caller utterances and a fake tool runner, and
assert the receptionist behaviour the product requires: one question per turn, never re-asking
a filled slot, confirmation before every write, structured tool use, bounded retries, and the
same behaviour in English, Hindi, Telugu and code-switched speech.
"""
from __future__ import annotations

import asyncio
import datetime as dt

import pytest

from voiceops_runtime.conversation import phrases as P
from voiceops_runtime.conversation.engine import ConversationEngine, classify_intent, search_query
from voiceops_runtime.conversation.goals import Workflow, workflow_from_config

TODAY = dt.date(2026, 9, 5)  # a Saturday
SERVICES = ["root canal", "teeth cleaning", "consultation", "braces", "dental implant"]


class FakeTools:
    """Deterministic calendar: one slot taken, bookings recorded, optional failures/slowness."""

    def __init__(self, taken=("2026-09-06|4:00 PM",), fail=None, slow_ms=0):
        self.taken = set(taken)
        self.fail = set(fail or ())
        self.slow_ms = slow_ms
        self.calls: list[tuple[str, dict]] = []
        self.bookings: dict[str, dict] = {}

    async def __call__(self, name, args):
        self.calls.append((name, dict(args)))
        if self.slow_ms:
            await asyncio.sleep(self.slow_ms / 1000)
        if name in self.fail:
            return {"status": "failed", "error": "boom"}
        if name == "check_availability":
            key = f"{args['date']}|{args.get('slot')}"
            slots = ("10:00 AM", "11:30 AM", "4:00 PM", "5:00 PM")
            free = [s for s in slots if f"{args['date']}|{s}" not in self.taken]
            return {"status": "succeeded", "output": {"date": args["date"], "available": key not in self.taken
                                                       and args.get("slot") in free, "slots": free}}
        if name == "book_appointment":
            key = f"{args['date']}|{args['slot']}"
            if key in self.taken:
                return {"status": "succeeded",
                        "output": {"confirmed": False, "reason": "slot_taken", "slots": ["5:00 PM"]}}
            bid = f"bkg_{len(self.bookings) + 1:03d}"
            self.bookings[bid] = args
            self.taken.add(key)
            return {"status": "succeeded", "output": {"booking_id": bid, "confirmed": True, **args}}
        if name == "find_appointment":
            for bid, b in self.bookings.items():
                if bid == args.get("booking_id") or (args.get("phone") and b.get("patient_phone") == args["phone"]):
                    return {"status": "succeeded", "output": {"found": True, "booking_id": bid, "date": b["date"],
                                                               "slot": b["slot"], "service": b.get("service", ""),
                                                               "patient_name": b.get("patient_name", "")}}
            return {"status": "succeeded", "output": {"found": False, "reason": "booking_not_found"}}
        if name == "reschedule_appointment":
            if args["booking_id"] not in self.bookings:
                return {"status": "succeeded", "output": {"ok": False, "reason": "not_found"}}
            return {"status": "succeeded", "output": {"ok": True, "rescheduled": True, **args}}
        if name == "cancel_appointment":
            if args["booking_id"] not in self.bookings:
                return {"status": "succeeded", "output": {"ok": False, "reason": "not_found"}}
            self.bookings.pop(args["booking_id"])
            return {"status": "succeeded", "output": {"ok": True, "cancelled": True, "booking_id": args["booking_id"]}}
        if name in ("take_message", "transfer_to_human"):
            return {"status": "succeeded", "output": {"ok": True}}
        return {"status": "failed", "error": "unknown_tool"}


def make_engine(language="en-IN", tools=None, facts=None, search=None, workflow=None):
    wf = workflow or Workflow(services=list(SERVICES), facts=facts or {})
    return ConversationEngine(wf, language=language, today=TODAY, run_tool=tools or FakeTools(), search=search,
                              ack_after_ms=50)


def say(engine, text, language=None):
    async def run():
        return " ".join([piece async for piece in engine.turn(text, language=language)])
    return asyncio.run(run())


def is_reask(line: str, language: str = "en-IN") -> bool:
    """Did it apologise and ask again, in any of its phrasings?"""
    heads = [v.split("{question}", 1)[0].strip() for v in P.variants(language, "reask")]
    return any(h and line.lstrip().startswith(h) for h in heads)


def asks(line: str, key: str, language: str = "en-IN") -> bool:
    """Does this line ask for ``key``, in any of the phrasings the receptionist uses?

    Assertions name the thing being asked for, not one exact sentence: the receptionist varies its
    wording on purpose, and a test pinned to one phrasing tests the wording rather than the logic.
    """
    return any(v in line for v in P.variants(language, key))


class Conversation:
    """Records every agent line so tests can assert on questions asked."""

    def __init__(self, engine):
        self.engine = engine
        self.lines: list[str] = []

    def caller(self, text, language=None):
        out = say(self.engine, text, language)
        self.lines.append(out)
        return out

    def times_asked(self, key, language="en-IN"):
        # Any of the phrasings counts: the receptionist varies how it asks, and inspecting the
        # options must not advance the rotation that decides what it says next.
        options = P.variants(language, key)
        return sum(1 for line in self.lines if any(q in line for q in options))


# ---- intent rules ---------------------------------------------------------------------
@pytest.mark.parametrize("text,intent", [
    ("I want to book an appointment", "book_appointment"),
    ("how much does a consultation cost?", "faq"),
    ("cancel my appointment please", "cancel_appointment"),
    ("can I reschedule to another day", "reschedule_appointment"),
    ("I want to talk to someone", "human_transfer"),
    ("mujhe appointment lena hai", "book_appointment"),
    ("अपॉइंटमेंट बुक करना है", "book_appointment"),
    ("నాకు అపాయింట్‌మెంట్ కావాలి", "book_appointment"),
    ("clinic kab khulta hai?", "faq"),
    ("thank you so much", "thanks"),
    ("no thanks, that's all", "bye"),
    ("can you repeat that", "repeat"),
    ("okay", "ack"),
    ("okay so I want to book", "book_appointment"),
])
def test_intent_rules(text, intent):
    assert classify_intent(text)[0] == intent


# ---- booking ----------------------------------------------------------------------------
def test_booking_asks_only_for_missing_slots_and_confirms_before_writing():
    tools = FakeTools()
    c = Conversation(make_engine(tools=tools))
    assert asks(c.caller("I want to book an appointment"), "ask_service")
    assert "What day" in c.caller("root canal")
    assert "What time" in c.caller("tomorrow")
    assert "your name" in c.caller("5 pm")
    assert asks(c.caller("my name is Ravi Kumar"), "ask_phone_number")
    line = c.caller("98480 12345")
    # Availability was checked with a structured call, then the details are read back for confirmation.
    assert tools.calls[0][0] == "check_availability" and tools.calls[0][1]["slot"] == "5:00 PM"
    assert "Shall I confirm" in line and "Ravi Kumar" in line and "root canal" in line
    done = c.caller("yes")
    assert "confirmed" in done and "bkg_" not in done  # the id is kept for the record, never read out
    assert c.engine.goal_result()["detail"]["booking_id"] == "bkg_001"
    assert tools.bookings["bkg_001"]["patient_phone"] == "9848012345"
    assert c.engine.state.completed and c.engine.outcome() == "completed"
    assert c.engine.goal_result()["achieved"] is True
    # every slot asked exactly once
    for key in ("ask_service", "ask_date", "ask_time", "ask_customer_name", "ask_phone_number"):
        assert c.times_asked(key) == 1, key
    bye = c.caller("no that's all")
    assert "Goodbye" in bye and c.engine.decision.end_call


def test_multi_slot_utterance_skips_known_questions():
    tools = FakeTools()
    c = Conversation(make_engine(tools=tools))
    first = c.caller("Tomorrow at 5 for a root canal, my number is 98480 12345")
    assert "your name" in first  # service, date, time and phone were all understood
    assert c.engine.state.slots["date"] == "2026-09-06" and c.engine.state.slots["time"] == "17:00"
    c.caller("Priya")
    assert c.times_asked("ask_service") == 0 and c.times_asked("ask_date") == 0 and c.times_asked("ask_time") == 0


def test_taken_slot_offers_alternatives_and_books_the_chosen_one():
    tools = FakeTools(taken=("2026-09-06|4:00 PM",))
    c = Conversation(make_engine(tools=tools))
    c.caller("book a teeth cleaning tomorrow at 4 pm")
    c.caller("Anita")
    line = c.caller("9848012345")
    assert "already taken" in line and "10 AM" in line
    line = c.caller("5 pm works")
    assert "Shall I confirm" in line and "5 PM" in line
    assert "confirmed" in c.caller("haan")
    assert tools.bookings["bkg_001"]["slot"] == "5:00 PM"


def test_correction_before_confirmation_reopens_only_that_slot():
    tools = FakeTools()
    c = Conversation(make_engine(tools=tools))
    c.caller("I need a consultation tomorrow at 10 am, I'm Suresh, 98480 12345")
    line = c.caller("actually make it 11:30")
    assert "11:30" in line and "Shall I confirm" in line
    assert c.engine.state.slots["time"] == "11:30"
    assert "confirmed" in c.caller("yes")


def test_repeat_and_thanks_do_not_lose_the_pending_question():
    c = Conversation(make_engine())
    c.caller("book an appointment")
    again = c.caller("sorry, can you repeat that?")
    assert asks(again, "ask_service")
    resumed = c.caller("thanks")
    assert asks(resumed, "ask_service")
    assert c.times_asked("ask_service") == 3 or c.engine.state.awaiting == "service"


# Until a business can really transfer a call (live_transfer), a hand-over is a callback request:
# "please hold" followed by the call ending cut 13 of 144 replayed calls off with nothing recorded.
def test_slot_unanswered_three_times_then_escalates():
    tools = FakeTools()
    c = Conversation(make_engine(tools=tools))
    c.caller("book an appointment")                   # asks the service
    assert is_reask(c.caller("umm"))                  # first miss -> apologise and ask again
    assert is_reask(c.caller("the thing"))            # second miss -> asked once more
    line = c.caller("err")                            # third miss -> the team will call back
    assert line.startswith(P.phrase("en-IN", "handover_trouble"))
    assert asks(line, "ask_customer_name") and not c.engine.state.transferred
    assert not any(name == "transfer_to_human" for name, _ in tools.calls)
    c.caller("I'm Ravi")
    c.caller("98480 12345")
    need = next(args for name, args in tools.calls if name == "take_message")["message"]
    assert "could not get the service" in need and "book appointment" in need


def test_slot_unanswered_three_times_transfers_when_the_business_can():
    tools = FakeTools()
    c = Conversation(make_engine(tools=tools, workflow=Workflow(services=list(SERVICES), live_transfer=True)))
    c.caller("book an appointment")
    c.caller("umm")
    c.caller("the thing")
    line = c.caller("err")
    assert "connect you" in line
    assert c.engine.state.transferred and c.engine.outcome() == "human_transfer"
    assert ("transfer_to_human", {"reason": "could not collect service"}) in tools.calls


def test_answering_a_different_slot_is_progress_not_a_miss():
    """STT noise on one slot must not burn a cooperative caller's attempts (seen live: a split
    utterance plus a mistranscribed date led straight to a transfer)."""
    c = Conversation(make_engine())
    c.caller("book a root canal")                     # asks date
    c.caller("umm")                                   # miss 1 on date
    line = c.caller("at 4 pm")                        # time given instead: progress, plain re-ask
    assert "didn't catch" not in line and asks(line, "ask_date")
    line = c.caller("my name is Ravi Kumar")          # name given: still progress
    assert "didn't catch" not in line and asks(line, "ask_date")
    assert not c.engine.state.transferred
    assert asks(c.caller("tomorrow"), "ask_phone_number")  # date understood -> asks the phone number
    assert c.engine.state.slots["date"] == "2026-09-06"


def test_tool_failure_retries_once_then_takes_a_callback():
    tools = FakeTools(fail={"book_appointment"})
    c = Conversation(make_engine(tools=tools))
    c.caller("book a root canal tomorrow at 5 pm, I'm Ravi, 9848012345")
    line = c.caller("yes")
    assert sum(1 for n, _ in tools.calls if n == "book_appointment") == 2
    # Name and number were given in this call, so the callback is taken at once, then confirmed -
    # without first asking for the details it already has.
    assert line.startswith(P.phrase("en-IN", "handover_failed_action_known"))
    assert "give me your details" not in line
    assert "Thank you, Ravi" in line and "98480 12345" in line
    message = next(args for name, args in tools.calls if name == "take_message")["message"]
    assert "root canal" in message and "completed automatically" in message


def test_tool_failure_retries_once_then_transfers_when_the_business_can():
    tools = FakeTools(fail={"book_appointment"})
    c = Conversation(make_engine(tools=tools, workflow=Workflow(services=list(SERVICES), live_transfer=True)))
    c.caller("book a root canal tomorrow at 5 pm, I'm Ravi, 9848012345")
    line = c.caller("yes")
    assert "couldn't complete" in line and "connect you" in line
    assert sum(1 for n, _ in tools.calls if n == "book_appointment") == 2
    assert c.engine.outcome() == "human_transfer" and c.engine.goal_result()["achieved"] is False


def test_slow_tool_is_acknowledged_before_the_result():
    tools = FakeTools(slow_ms=150)
    c = Conversation(make_engine(tools=tools))
    c.caller("root canal tomorrow 5 pm, I'm Ravi, 9848012345")
    assert any(c.lines[-1].startswith(v) for v in P.variants("en-IN", "checking"))


def test_human_request_is_honestly_a_callback():
    tools = FakeTools()
    c = Conversation(make_engine(tools=tools))
    line = c.caller("I want to talk to a real person")
    assert line.startswith(P.phrase("en-IN", "handover_person")) and asks(line, "ask_customer_name")
    assert not c.engine.decision.end_call and c.engine.decision.kind == "say"


def test_human_request_transfers_immediately_when_the_business_can():
    tools = FakeTools()
    c = Conversation(make_engine(tools=tools, workflow=Workflow(services=list(SERVICES), live_transfer=True)))
    line = c.caller("I want to talk to a real person")
    assert "connect you" in line and c.engine.decision.kind == "transfer" and c.engine.decision.end_call


# ---- other goals -----------------------------------------------------------------------
BOOKING = {"date": "2026-09-08", "slot": "4:00 PM", "service": "root canal", "patient_name": "Ravi",
           "patient_phone": "9848012345"}


def test_cancel_finds_the_booking_by_phone_and_confirms_before_cancelling():
    """No booking id is ever read over the phone: the number identifies the appointment."""
    tools = FakeTools()
    tools.bookings["bkg_777"] = dict(BOOKING)
    c = Conversation(make_engine(tools=tools))
    assert asks(c.caller("I want to cancel my appointment"), "ask_phone_number")
    line = c.caller("98480 12345")
    assert line == "I found your root canal on Tuesday 8 September at 4 PM. Shall I cancel it?"
    assert ("find_appointment", {"phone": "9848012345"}) in tools.calls
    line = c.caller("yes")
    assert line.startswith("Your appointment on Tuesday 8 September at 4 PM is cancelled.")
    assert c.engine.state.completed and "bkg_777" not in tools.bookings
    assert c.engine.goal_result() == {"goal_name": "cancel_appointment", "achieved": True,
                                      "detail": c.engine.goal_result()["detail"]}


def test_cancel_for_a_known_caller_needs_no_question_at_all():
    tools = FakeTools()
    tools.bookings["bkg_777"] = dict(BOOKING)
    e = make_engine(tools=tools)
    e.preload_customer(name="Ravi", phone="9848012345")   # caller id on a real call
    assert say(e, "cancel my appointment please").startswith("I found your root canal on Tuesday 8 September")


def test_cancel_with_no_upcoming_booking_offers_message_or_person():
    tools = FakeTools()
    c = Conversation(make_engine(tools=tools))
    c.caller("cancel my appointment")
    line = c.caller("90000 00000")
    assert line == P.phrase("en-IN", "no_upcoming_msg")  # a message offer; no live transfer
    assert not c.engine.state.active
    assert c.caller("connect me to someone").startswith(P.phrase("en-IN", "handover_person"))


def test_reschedule_finds_the_booking_checks_the_new_slot_and_moves_it():
    tools = FakeTools()
    tools.bookings["bkg_001"] = dict(BOOKING)
    c = Conversation(make_engine(tools=tools))
    c.caller("reschedule my appointment to Monday at 10 am")
    line = c.caller("my number is 98480 12345")
    assert c.engine.state.slots["booking_id"] == "bkg_001"
    assert c.engine.state.slots["date"] == "2026-09-07" and c.engine.state.slots["time"] == "10:00"
    assert ("check_availability", {"date": "2026-09-07", "service": "root canal", "slot": "10:00 AM"}) in tools.calls
    assert line == "I found your root canal on Tuesday 8 September at 4 PM. Move it to the day after tomorrow at 10 AM?"
    assert "moved to" in c.caller("yes")
    assert ("reschedule_appointment", {"booking_id": "bkg_001", "phone": "9848012345", "new_date": "2026-09-07",
                                       "new_slot": "10:00 AM"}) in tools.calls


def test_lead_qualification_takes_a_message_without_confirmation():
    tools = FakeTools()
    c = Conversation(make_engine(tools=tools))
    c.caller("I'm interested in braces, can someone call me back")
    assert "your name" in c.lines[-1]
    c.caller("Kiran")
    line = c.caller("98480 12345")
    assert "call you back" in line
    expected = {"caller_name": "Kiran", "phone": "9848012345",
                "message": "I'm interested in braces, can someone call me back"}
    assert ("take_message", expected) in tools.calls


# ---- questions ---------------------------------------------------------------------------
def test_static_facts_answer_without_a_model_and_resume_the_booking():
    c = Conversation(make_engine(facts={"hours": "We are open 9 AM to 8 PM, Monday to Saturday."}))
    c.caller("book a root canal")
    line = c.caller("what time do you open?")
    assert line.startswith("We are open") and asks(line, "ask_date")
    assert c.engine.decision.strategy == "deterministic"


def test_knowledge_question_plans_a_bounded_model_answer():
    """Passages that do not contain a ready sentence go to the model, bounded to two of them."""
    async def search(q):
        return ["Our team has 12 years of experience.", "Patients love our friendly staff.", "extra"]

    e = make_engine(search=search)
    assert say(e, "do you accept insurance?") == ""
    d = e.decision
    assert d.kind == "llm" and d.llm_task == "faq_answer" and d.strategy == "knowledge" and len(d.knowledge) == 2


def test_faq_sentence_in_the_knowledge_base_is_read_out_without_the_model():
    faq = ("Q: Do you accept insurance? A: Yes, we accept Star Health and cashless claims for most plans. "
           "Consultation costs 400 rupees.")
    hours = "We are open Monday to Saturday, 10 AM to 7 PM."

    async def search(q):
        # Ranked by the question, as retrieval does: only the top passage is ever read aloud.
        return [hours, faq] if "open" in q.lower() else [faq, hours]

    e = make_engine(search=search)
    assert say(e, "do you accept insurance?") == "Yes, we accept Star Health and cashless claims for most plans."
    assert e.decision.kind == "say" and e.decision.strategy == "knowledge" and e.state.llm_turns == 0
    assert say(e, "how much does a consultation cost?") == "Consultation costs 400 rupees."
    assert say(e, "what are your opening hours?") == "We are open Monday to Saturday, 10 AM to 7 PM."


def test_faq_answer_resumes_the_pending_question_and_stays_english_only():
    async def search(q):
        return ["There is free parking behind the building."]

    c = Conversation(make_engine(search=search))
    c.caller("book a root canal tomorrow")
    line = c.caller("is there parking?")
    assert line.startswith("There is free parking") and asks(line, "ask_time")
    # A Hindi caller gets the model's translation, never an English sentence read out.
    e = make_engine(language="hi-IN", search=search)
    assert say(e, "parking hai kya?") == "" and e.decision.kind == "llm"


def test_question_with_nothing_known_deflects_instead_of_guessing():
    """No profile, no KB / nothing relevant / failed lookup: say so, and ask for the name so someone
    from the team who knows can call (the user's rule since 2026-09-25) - never guess."""
    async def empty(_q):
        return []

    async def boom(_q):
        raise RuntimeError("control plane down")

    for search in (None, empty, boom):
        e = make_engine(search=search)
        line = say(e, "do you have parking?")
        assert line.startswith(P.phrase("en-IN", "handover_intro"))
        assert asks(line, "ask_customer_name") and e.state.handover_pending
        assert e.decision.kind == "say" and e.decision.strategy == "knowledge" and e.state.llm_turns == 0


PROFILE = ("Clinic: Satwik Dental Clinic. Services: general dentistry, dental cleanings, root canals, braces. "
           "Open Monday to Saturday 9 AM to 8 PM. 2nd floor, Sai Plaza, Kondapur, Hyderabad.")


def test_general_questions_go_to_the_model_with_the_profile_when_retrieval_finds_nothing():
    """The live failure: a Telugu question found no English passage and the caller got a deflection."""
    async def empty(_q):
        return []

    wf = workflow_from_config({"profile": PROFILE})
    for lang, question in (("te-IN", "మీ సర్వీసెస్ గురించి చెప్పండి"), ("te-IN", "మీరు ఏ క్లినిక్ నుంచి కాల్ చేస్తున్నారు?"),
                           ("en-IN", "What services do you provide?"), ("hi-IN", "aap kaun si clinic se bol rahe ho?")):
        e = make_engine(language=lang, search=empty, workflow=wf)
        assert say(e, question) == "", question
        assert e.decision.intent == "faq", question
        assert e.decision.kind == "llm" and e.decision.strategy == "profile" and e.decision.llm_task == "faq_answer"


def test_the_services_question_is_answered_from_the_catalogue_not_by_searching():
    """Changed 2026-09-23. It used to read whichever passage retrieval returned, and on a real call
    that was the tenant's own sentence about what a receptionist can tell you - read out three
    times. The catalogue is configuration we already hold; searching for it was the bug."""
    searched = []

    async def search(q):
        searched.append(q)
        return ["Satwik Dental Clinic is on Kondapur Main Road. We provide general dentistry."]

    e = make_engine(search=search)
    line = say(e, "What services do you provide?")
    assert e.decision.kind == "say" and e.decision.strategy == "deterministic"
    assert not searched, "the catalogue is configuration; it must not be retrieved"
    for service in e.wf.services:
        assert service.lower() in line.lower()


def test_a_tenant_without_a_catalogue_still_reads_the_passage():
    """Retrieval remains the answer when there is nothing structured to answer from."""
    async def search(q):
        assert "services offered" in q  # topic words are still added to the retrieval query
        return ["Satwik Dental Clinic is on Kondapur Main Road. We provide general dentistry, dental cleanings, "
                "root canals, dental implants, tooth extraction, braces, crowns and bridges."]

    e = make_engine(search=search, workflow=Workflow(services=[], facts={}))
    line = say(e, "What services do you provide?")
    assert line.startswith("We provide general dentistry") and e.decision.kind == "say"


def test_bare_service_mention_offers_a_booking_and_keeps_the_service():
    """Live: "నాకు రూట్ కెనాల్ [ap]పాయింట్" arrived cut; a receptionist offers to book what was named,
    and the service is still there when the booking starts."""
    tools = FakeTools()
    c = Conversation(make_engine(tools=tools))
    line = c.caller("I need a root canal.")
    assert line == P.phrase("en-IN", "offer_booking", service="root canal")
    assert c.engine.state.awaiting == "offer_booking" and not c.engine.state.active
    assert asks(c.caller("yes please"), "ask_date")        # service kept, date asked next
    assert c.engine.state.slots["service"] == "root canal"
    # A date instead of a yes also starts the booking with the service kept.
    c2 = Conversation(make_engine(tools=FakeTools()))
    c2.caller("root canal")
    assert asks(c2.caller("Friday"), "ask_time")
    assert c2.engine.state.slots["service"] == "root canal" and c2.engine.state.slots["date"] == "2026-09-11"
    # "No" closes the offer politely.
    c3 = Conversation(make_engine(tools=FakeTools()))
    c3.caller("teeth cleaning")
    assert c3.caller("no") in P.variants("en-IN", "anything_else")


def test_service_named_as_part_of_a_question_stays_a_question():
    """"for a root canal" after "do you accept insurance?" is about the question, not a booking."""
    async def search(q):
        return ["We accept UPI, cards and Star Health insurance."]

    c = Conversation(make_engine(search=search))
    c.caller("do you accept insurance?")
    line = c.caller("is it covered for a root canal?")
    assert not c.engine.state.active and line == ""      # handed to the model with the context
    assert c.engine.decision.kind == "llm"


def test_a_bare_okay_is_listening_not_a_question():
    """Live: "ఓకే" after an answer produced a needless model turn and cut the answer off."""
    c = Conversation(make_engine(search=None, workflow=workflow_from_config({"profile": PROFILE})))
    for ack in ("ఓకే.", "okay", "Hmm", "ठीक है", "సరే"):
        assert c.caller(ack) == "", ack
        assert c.engine.decision.kind == "say" and c.engine.decision.intent == "ack"
    # ...but as an answer to "shall I confirm?" it means yes.
    tools = FakeTools()
    c = Conversation(make_engine(tools=tools))
    c.caller("book a root canal tomorrow at 5 pm, I'm Ravi, 9848012345")
    assert "confirmed" in c.caller("okay")
    assert any(n == "book_appointment" for n, _ in tools.calls)


def test_partial_phone_number_is_asked_for_in_full_not_sent_to_the_model():
    c = Conversation(make_engine())
    c.caller("book a root canal tomorrow at 5 pm, I'm Ravi")
    assert asks(c.lines[-1], "ask_phone_number")
    line = c.caller("eight two four double seven two")      # 7 digits
    assert line == P.phrase("en-IN", "phone_incomplete") and c.engine.decision.kind == "say"
    line = c.caller("eight two four double seven two one four zero four")
    assert "Shall I confirm" in line and c.engine.state.slots["phone_number"] == "8247721404"


def test_repeat_my_number_reads_it_back_for_confirmation():
    c = Conversation(make_engine())
    c.caller("book a root canal tomorrow at 5 pm, I'm Ravi, 9848012345")
    line = c.caller("can you repeat my number?")
    assert line == P.phrase("en-IN", "confirm_phone", phone=P.speak_phone("9848012345"))


def test_telugu_address_question_is_a_faq():
    assert classify_intent("అడ్రస్ చెప్పండి మీది")[0] == "faq"
    assert classify_intent("నా నెంబర్ రిపీట్ చేయరా ఒకసారి?")[0] == "repeat"


def test_a_fragment_that_talked_over_the_question_is_not_a_miss():
    """Live: "నాకు రూట్ కెనాల్ అపాయింట్మెంట్" / "బుక్ చేయాలి." split by a pause; the second half must
    not produce "sorry, I didn't catch that" nor count towards the hand-over."""
    e = make_engine()

    async def run():
        first = " ".join([p async for p in e.turn("I want a root canal appointment")])
        second = " ".join([p async for p in e.turn("to be booked.", interrupted=True)])
        return first, second

    first, second = asyncio.run(run())
    assert "What day" in first
    assert P.undecorate(second) in P.variants("en-IN", "ask_date")   # plain re-ask, no apology
    assert e.state.asked["date"] == 1                       # the fragment did not count


def test_leaving_mid_booking_closes_politely_instead_of_escalating():
    """Live: "nothing else, thank you" while a phone number was pending led to a hand-over."""
    c = Conversation(make_engine())
    c.caller("book a root canal tomorrow at 5 pm, I'm Ravi")
    c.caller("8 4772 1404")                       # incomplete number
    line = c.caller("nothing else, thank you")
    assert line == P.phrase("en-IN", "bye_incomplete")
    assert c.engine.decision.end_call and not c.engine.state.transferred
    assert c.engine.outcome() == "abandoned"


def test_two_part_question_gets_both_answer_sentences():
    async def search(q):
        return ["We do not need a referral. Children above 3 years are welcome. Parking is free."]

    e = make_engine(search=search)
    line = say(e, "Do you treat children? And do I need a referral?")
    assert line == "We do not need a referral. Children above 3 years are welcome."


def test_retrieval_query_is_expanded_to_english_topic_words():
    assert search_query("మీ సర్వీసెస్ గురించి చెప్పండి").startswith("services offered treatments")
    assert "opening hours" in search_query("आप कब खुलते हैं?")
    assert "address location" in search_query("clinic ఎక్కడ ఉంది?")
    assert search_query("do you have parking?") == "parking do you have parking?"


def test_deflection_resumes_the_pending_question_mid_booking():
    c = Conversation(make_engine(search=None))
    c.caller("book a root canal for tomorrow")
    line = c.caller("is there parking?")
    assert line.startswith(P.phrase("en-IN", "no_info_msg"))
    assert asks(line, "ask_time")
    # The offers in the deflection are understood: "connect me" hands over - as a callback, with
    # the booking in progress passed to the team.
    assert c.caller("connect me to someone from the team").startswith(P.phrase("en-IN", "handover_person"))
    assert "root canal" in c.engine.state.slots["need"]


def test_nothing_is_said_after_the_goodbye():
    c = Conversation(make_engine())
    c.caller("thanks, bye")
    assert c.engine.decision.end_call
    assert c.caller("thank you") == "" and c.engine.decision.kind == "end"


def test_unknown_small_talk_goes_to_the_model_with_state():
    e = make_engine()
    say(e, "book a root canal")
    assert say(e, "my dog is not well today") == ""
    assert e.decision.kind == "llm" and e.decision.llm_task == "chat"
    assert e.decision.resume_question in P.variants("en-IN", "ask_date")
    assert "goal=book_appointment" in e.state.summary("en-IN")


# ---- languages ---------------------------------------------------------------------------
def test_hindi_booking_uses_hindi_phrases():
    tools = FakeTools()
    c = Conversation(make_engine(language="hi-IN", tools=tools))
    assert asks(c.caller("मुझे अपॉइंटमेंट बुक करना है"), "ask_service", "hi-IN")
    assert asks(c.caller("root canal"), "ask_date", "hi-IN")
    assert asks(c.caller("kal"), "ask_time", "hi-IN")
    assert asks(c.caller("shaam 5 baje"), "ask_customer_name", "hi-IN")
    assert asks(c.caller("mera naam Ravi hai"), "ask_phone_number", "hi-IN")
    line = c.caller("98480 12345")
    assert "कन्फ़र्म" in line
    assert "कन्फ़र्म है" in c.caller("haan")


def test_telugu_booking_with_code_switching():
    tools = FakeTools()
    c = Conversation(make_engine(language="te-IN", tools=tools))
    assert asks(c.caller("నాకు అపాయింట్‌మెంట్ కావాలి"), "ask_service", "te-IN")
    assert asks(c.caller("root canal"), "ask_date", "te-IN")
    assert asks(c.caller("repu"), "ask_time", "te-IN")
    assert asks(c.caller("sayantram 5 ki"), "ask_customer_name", "te-IN")
    c.caller("naa peru Lakshmi")
    line = c.caller("9848012345")
    assert "కన్ఫర్మ్" in line
    assert "కన్ఫర్మ్ అయింది" in c.caller("avunu")


def test_caller_switching_language_switches_the_phrases():
    c = Conversation(make_engine(language="en-IN"))
    c.caller("book an appointment")
    line = c.caller("root canal", language="hi")
    assert asks(line, "ask_date", "hi-IN")


# ---- workflow config -------------------------------------------------------------------
def test_workflow_from_config_overrides_slots_and_services():
    wf = workflow_from_config({"goal": "book_appointment",
                               "required_slots": ["service", "date", "time", "phone_number"],
                               "services": ["Root canal", "Cleaning"], "facts": {"hours": "9 to 5"},
                               "escalation": {"max_failed_attempts": 2}})
    g = wf.goals["book_appointment"]
    assert g.required_slots == ("service", "date", "time", "phone_number") and g.max_failed_attempts == 2
    assert wf.services == ["Root canal", "Cleaning"] and wf.facts["hours"] == "9 to 5"
    c = Conversation(make_engine(workflow=wf))
    c.caller("book a cleaning tomorrow at 5, 9848012345")
    assert "Shall I confirm" in c.lines[-1]  # no name asked: it is not required in this workflow
