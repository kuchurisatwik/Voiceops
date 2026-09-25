"""Callbacks: a caller who asks to be called back leaves a message the team can act on.

From a real Telugu call (2026-09-24, SecureShield Insurance demo): the caller said "ఒకసారి మీ టీమ్ తో
కాల్ చెప్పండి" (get your team to call me), which matched no callback keyword. The model improvised -
asked for name and number in one breath, took the name, said "I'll send your details to the team",
and the call closed on "that's all" with no number and nothing recorded. The caller's last words,
"you didn't take my number", arrived after the hang-up.
"""
from __future__ import annotations

import pytest

from tests.test_engine import FakeTools, make_engine, say
from voiceops_runtime.conversation import phrases as P
from voiceops_runtime.conversation.engine import INTENT_LEAD, classify_intent
from voiceops_runtime.conversation.goals import GOAL_BOOK, GOAL_LEAD, Workflow


def engine(language: str = "en-IN"):
    tools = FakeTools()
    return make_engine(language, tools=tools), tools


def recorded(tools) -> list[dict]:
    return [args for name, args in getattr(tools, "calls", []) if name == "take_message"]


@pytest.mark.parametrize("text", [
    "ఒకసారి మీ టీమ్ తో కాల్ చెప్పండి",
    "మీ టీమ్ ని కాల్ చేయమని చెప్పండి",
    "can you have the team call me",
    "please get back to me",
    "मुझे कॉल करवा दीजिए",
])
def test_the_ways_callers_ask_for_a_call_back(text):
    assert classify_intent(text)[0] == INTENT_LEAD


def test_the_real_call_now_takes_the_number_and_records_the_message():
    e, tools = engine("te-IN")
    say(e, "నాకు ఆ పాలసీస్ చెప్పండి టర్మ్ లైఫ్ ఇన్సూరెన్స్.")
    line = say(e, "అదే అండి, ఆ డీటెయిల్స్ తెలుసుకోవాలి. ఒకసారి మీ టీమ్ తో కాల్ చెప్పండి.")
    assert e.state.goal == GOAL_LEAD and any(v in line for v in P.variants("te-IN", "ask_customer_name"))
    line = say(e, "నా పేరు సాత్విక్ అండి.")
    assert any(v in line for v in P.variants("te-IN", "ask_callback_number"))
    # "That's all" before giving the number: asked for it once, not hung up on.
    line = say(e, "అంతే అండి.")
    assert not e.state.closed and e.state.awaiting == "phone_number"
    line = say(e, "నా నంబర్ 98480 12345")
    assert "98480 12345" in line
    saved = recorded(tools)
    assert saved and saved[0]["phone"] == "9848012345"
    assert "టర్మ్ లైఫ్" in saved[0]["message"], "the team was not told what the caller wanted"


def test_a_callback_number_is_not_asked_for_as_a_booking():
    e, _ = engine("en-IN")
    say(e, "please call me back about braces")
    line = say(e, "my name is Ravi")
    assert "booking" not in line.lower()
    assert any(v in line for v in P.variants("en-IN", "ask_callback_number"))


def test_leaving_twice_without_a_number_closes_honestly():
    e, tools = engine("en-IN")
    say(e, "please call me back about braces")
    say(e, "my name is Ravi")
    say(e, "that's all, bye")
    line = say(e, "no, bye")
    assert e.state.closed and line == P.phrase("en-IN", "bye_no_number")
    assert not recorded(tools)


@pytest.mark.parametrize("language, offer, yes", [
    ("en-IN", "I'll check that with the team and get back to you. Can I take a message?", "yes"),
    ("te-IN", "వివరాలు team తో check చేసి చెబుతాను. మీకు ఏదైనా message ఇవ్వమంటారా?", "సరే"),
    ("hi-IN", "मैं यह टीम से पता करके बताती हूँ। क्या मैं संदेश ले लूँ?", "हाँ"),
])
def test_yes_to_an_offer_to_take_a_message_starts_taking_one(language, offer, yes):
    e, _ = engine(language)
    say(e, "what are the term life plans")
    e.note_spoken(offer)          # the model's reply, recorded by the worker
    line = say(e, yes)
    assert line, f"{yes!r} to the offer was met with silence"
    assert e.state.goal == GOAL_LEAD


def test_details_the_model_asks_for_are_collected_and_recorded():
    """If the model asks for contact details anyway, the answers still land in a message."""
    tools = FakeTools()
    # A business profile, so the question goes to the model (with nothing known at all, the engine
    # makes the message offer itself and no model reply happens).
    e = make_engine("en-IN", tools=tools,
                    workflow=Workflow(services=["braces"], profile="Aarogya Dental. Braces and implants."))
    say(e, "what are the term life plans")
    e.note_spoken("Sure, I can have the team call you. May I have your name and your number?")
    assert e.state.goal == GOAL_LEAD and e.state.awaiting == "customer_name"
    say(e, "my name is Satwik")
    say(e, "9848012345")
    assert recorded(tools) and recorded(tools)[0]["phone"] == "9848012345"


@pytest.mark.parametrize("line", [
    "I couldn't find an upcoming appointment for this number. I can take a message for the team or "
    "connect you to someone. Which would you like?",
    "We are open Monday to Saturday.",
])
def test_a_line_that_is_not_asking_for_details_starts_nothing(line):
    e, _ = engine("en-IN")
    e.note_spoken(line)
    assert e.state.goal is None


def test_the_model_asking_mid_booking_does_not_hijack_the_booking():
    e, _ = engine("en-IN")
    say(e, "I want to book a root canal")
    e.note_spoken("Could you tell me your name and your number?")
    assert e.state.goal == GOAL_BOOK


def test_ok_to_an_offer_to_book_is_an_answer_not_listening():
    """The same silence hit "would you like to book?": సరే / हाँ / ok were taken as just listening."""
    e, _ = engine("te-IN")
    say(e, "రూట్ కెనాల్")
    assert e.state.awaiting == "offer_booking"
    line = say(e, "సరే")
    assert line and e.state.goal == GOAL_BOOK


# --- the callback is promised only when it is saved, to a number the caller confirmed -----------

def _caller_id_engine(language: str = "en-IN"):
    e, tools = engine(language)
    e.preload_customer(phone="9848012345")        # what the worker does with SIP caller ID
    return e, tools


def test_a_caller_id_number_is_confirmed_before_the_team_is_told_to_call_it():
    e, tools = _caller_id_engine()
    say(e, "please call me back about braces")
    line = say(e, "my name is Satwik")
    assert "2 3 4 5" in line and e.state.awaiting == "confirm_callback_number"
    assert not recorded(tools), "nothing may be promised before the number is confirmed"
    line = say(e, "yes")
    assert recorded(tools)[0]["phone"] == "9848012345" and "98480 12345" in line


def test_no_to_the_caller_id_number_asks_for_the_right_one():
    e, tools = _caller_id_engine()
    say(e, "please call me back about braces")
    say(e, "my name is Satwik")
    line = say(e, "no")
    assert any(v in line for v in P.variants("en-IN", "ask_callback_number"))
    say(e, "98765 43210")
    assert recorded(tools)[0]["phone"] == "9876543210"


def test_a_different_number_given_instead_of_yes_is_used():
    e, tools = _caller_id_engine()
    say(e, "please call me back about braces")
    say(e, "my name is Satwik")
    say(e, "call me on 98765 43210")
    assert recorded(tools)[0]["phone"] == "9876543210"


def test_ok_in_telugu_confirms_the_caller_id_number():
    e, tools = _caller_id_engine("te-IN")
    say(e, "మా టీమ్ తో కాల్ చేయమని చెప్పండి")
    say(e, "నా పేరు సాత్విక్")
    say(e, "సరే")
    assert recorded(tools) and recorded(tools)[0]["phone"] == "9848012345"


def test_a_name_we_cannot_catch_does_not_stop_the_callback():
    e, tools = engine("en-IN")
    say(e, "please call me back about braces")
    # Three answers that hold no name ("umm" alone is a caller listening, and is not counted).
    for mumble in ("hmm what", "sorry what", "err"):
        line = say(e, mumble)
    assert any(v in line for v in P.variants("en-IN", "ask_callback_number")), "moves on to the number"
    assert not any(line.startswith(a) for a in P.variants("en-IN", "got_it")), "nothing was 'got'"
    line = say(e, "98480 12345")
    assert recorded(tools)[0]["caller_name"] == ""   # never "not given", read as if the caller said it
    assert line.startswith(P.phrase("en-IN", "lead_taken_anon").split("{")[0])


def test_a_number_we_cannot_catch_closes_honestly_without_a_promise():
    e, tools = engine("en-IN")
    say(e, "please call me back about braces")
    say(e, "my name is Ravi")
    for mumble in ("umm", "hmm what", "err"):
        line = say(e, mumble)
    assert e.state.closed and line == P.phrase("en-IN", "bye_no_number")
    assert not recorded(tools)


def test_a_callback_that_cannot_be_saved_is_never_promised():
    tools = FakeTools(fail={"take_message"})
    e = make_engine("en-IN", tools=tools)
    say(e, "please call me back about braces")
    say(e, "my name is Ravi")
    line = say(e, "98480 12345")
    assert "call you back on" not in line
    assert line.endswith(P.phrase("en-IN", "message_failed")) and e.state.closed
    assert not any(name == "transfer_to_human" for name, _ in tools.calls)


def test_a_long_call_does_not_cut_off_the_callback_being_taken():
    e, tools = engine("en-IN")
    e.wf.max_turns = 3
    say(e, "please call me back about braces")
    say(e, "my name is Ravi")
    say(e, "98480 12345")
    assert recorded(tools), "the grace turns let the message be finished"


# --- the nine findings of the 2026-09-25 review, each reproduced by an independent skeptic --------

def _taken(tools) -> int:
    return len(recorded(tools))


def test_r2_the_agents_own_confirmation_is_not_an_offer_to_take_another_message():
    e, tools = engine("en-IN")
    say(e, "please call me back about braces")
    say(e, "my name is Ravi")
    say(e, "98480 12345")
    assert _taken(tools) == 1
    assert e.state.awaiting == "anything_else", "the agent's own line must not re-arm an offer"
    assert say(e, "okay") in P.variants("en-IN", "anything_else")   # heard, not a second request
    assert say(e, "no") == P.phrase("en-IN", "goodbye") and e.state.closed
    assert _taken(tools) == 1


def test_r3_call_me_ravi_answers_the_name_question_and_keeps_the_booking():
    e, tools = engine("en-IN")
    say(e, "book a root canal tomorrow at 5 pm")
    say(e, "you can call me Ravi")
    assert e.state.goal == GOAL_BOOK and e.state.slots.get("customer_name") == "Ravi"
    say(e, "reach me on 98480 12345")
    assert e.state.goal == GOAL_BOOK and e.state.slots.get("phone_number") == "9848012345"


def test_r1_asking_for_a_person_while_the_callback_is_taken_carries_on():
    e, tools = engine("en-IN")
    say(e, "please call me back about braces")
    line = say(e, "I want to talk to a real person")
    assert not e.state.closed and e.state.goal == GOAL_LEAD
    assert line.startswith(P.phrase("en-IN", "handover_person")) and asks_name(line)


def test_r1_asking_for_a_person_after_the_callback_is_saved_says_it_is_saved():
    e, tools = engine("en-IN")
    for text in ("please call me back about braces", "my name is Ravi", "98480 12345"):
        say(e, text)
    line = say(e, "I want to talk to a real person")
    assert line.startswith(P.phrase("en-IN", "callback_already_taken", phone="98480 12345"))
    assert "couldn't save" not in line and not e.state.closed and _taken(tools) == 1


def test_r4_goodbye_at_the_caller_id_question_gets_one_last_chance_then_an_honest_close():
    e, tools = _caller_id_engine()
    say(e, "please call me back about braces")
    say(e, "my name is Satwik")
    line = say(e, "bye")
    assert line.startswith(P.phrase("en-IN", "before_you_go", question="").strip()[:12]) and not e.state.closed
    line = say(e, "bye")
    assert e.state.closed and line == P.phrase("en-IN", "bye_no_callback") and _taken(tools) == 0


def test_r4_r9_an_unclear_reply_is_asked_once_then_the_number_is_asked_for():
    e, tools = _caller_id_engine()
    say(e, "please call me back about braces")
    say(e, "my name is Satwik")
    line = say(e, "hmm")                            # thinking is not consent
    assert _taken(tools) == 0 and "2 3 4 5" in line
    line = say(e, "the thing")
    assert any(v in line for v in P.variants("en-IN", "ask_callback_number")) and _taken(tools) == 0


def test_r5_a_callback_we_offered_can_be_declined_with_a_plain_no():
    e, tools = engine("en-IN")
    say(e, "I want to talk to a real person")
    line = say(e, "no")
    assert line == P.phrase("en-IN", "callback_declined") and e.state.goal != GOAL_LEAD
    assert _taken(tools) == 0 and not e.state.closed


def test_r5_a_callback_the_caller_asked_for_takes_an_explicit_no_thanks():
    """Asked for by the caller: "వద్దు" to the name question skips the name (losing a wanted
    callback costs more than one question); said again to the number, it turns the call back down."""
    e, tools = engine("te-IN")
    say(e, "మా టీమ్ తో కాల్ చేయమని చెప్పండి")
    say(e, "వద్దు అండి")
    assert e.state.awaiting == "phone_number"
    line = say(e, "వద్దు అండి")
    assert line == P.phrase("te-IN", "callback_declined") and _taken(tools) == 0


def test_r6_a_rejected_caller_id_number_is_never_used_later():
    e, tools = _caller_id_engine()
    say(e, "please call me back about braces")
    say(e, "my name is Satwik")
    say(e, "no")
    assert "phone_number" not in e.customer
    say(e, "actually I want to book a root canal tomorrow at 5 pm")
    assert "phone_number" not in e.state.slots, "the caller-ID number crept back in"


def test_r7_the_hand_over_offers_before_it_promises_and_leaving_says_nothing_was_passed_on():
    for key in ("handover_person", "handover_trouble", "handover_failed_action"):
        for language in ("en-IN", "hi-IN", "te-IN"):
            line = P.phrase(language, key)
            assert "I'll have our team call" not in line and "कॉल करेगी" not in line
    e, tools = engine("en-IN")
    say(e, "I want to talk to a real person")
    line = say(e, "that's all, bye")
    assert e.state.closed and "booked" not in line.lower()


def test_r8_without_a_live_transfer_nothing_offers_to_connect_you():
    e, tools = engine("en-IN")
    line = say(e, "do you have parking?")          # nothing known about the business
    # No "connect you" either way; since 2026-09-25 the name is asked for straight away.
    assert "connect" not in line and e.state.goal == GOAL_LEAD and e.state.awaiting == "customer_name"
    line = say(e, "yes please")
    assert any(v in line for v in P.variants("en-IN", "go_ahead_name"))


def test_a_tenants_take_message_that_answers_ok_false_is_not_promised():
    class NotSaved(FakeTools):
        async def __call__(self, name, args):
            if name == "take_message":
                self.calls.append((name, dict(args)))
                return {"status": "succeeded", "output": {"ok": False, "error": "crm rejected"}}
            return await super().__call__(name, args)
    tools = NotSaved()
    e = make_engine("en-IN", tools=tools)
    for text in ("please call me back about braces", "my name is Ravi"):
        say(e, text)
    line = say(e, "98480 12345")
    assert "call you back on" not in line and line.endswith(P.phrase("en-IN", "message_failed"))


def asks_name(line: str) -> bool:
    return any(v in line for v in P.variants("en-IN", "ask_customer_name"))


def test_no_to_the_caller_id_number_after_a_hand_over_asks_for_the_right_one():
    """A bare "no" to "that number?" is "not that number": it used to cancel the callback."""
    e, tools = _caller_id_engine()
    say(e, "I want to talk to a real person")
    say(e, "my name is Ravi")
    say(e, "no")
    assert e.state.awaiting == "phone_number"
    say(e, "98480 99999")
    assert [r["phone"] for r in recorded(tools)] == ["9848099999"]


@pytest.mark.parametrize(("language", "refusal"), [("en-IN", "no thanks"), ("te-IN", "నో థాంక్స్ ఫర్ కాల్ చేసి."),
                                                   ("hi-IN", "नहीं चाहिए")])
def test_no_thanks_to_the_name_after_giving_a_number_keeps_the_callback(language, refusal):
    """Replayed Telugu call: number given, then "no thanks" to the name - the callback was dropped."""
    e, tools = engine(language)
    say(e, "please call me back on 98480 12345")
    assert e.state.awaiting == "customer_name"
    line = say(e, refusal)
    assert [r["phone"] for r in recorded(tools)] == ["9848012345"]
    assert line.startswith(P.phrase(language, "lead_taken_anon", phone=P.speak_phone("9848012345")))


def test_dont_call_me_cancels_even_after_a_number():
    e, tools = engine("en-IN")
    say(e, "please call me back on 98480 12345")
    line = say(e, "no thanks, don't call me")
    assert not recorded(tools) and line == P.phrase("en-IN", "callback_declined")


def test_a_caller_who_asked_for_the_call_back_can_skip_their_name_before_the_number():
    e, tools = engine("en-IN")
    say(e, "please call me back about braces")
    say(e, "no thanks")                               # to "may I have your name?"
    assert e.state.goal == GOAL_LEAD and e.state.awaiting == "phone_number"
    say(e, "98480 12345")
    assert recorded(tools) and recorded(tools)[0]["caller_name"] == ""


def test_a_hand_over_with_every_detail_known_does_not_ask_for_them():
    """"If you give me your details" followed at once by "Thank you, Ravi" (6 replayed calls)."""
    tools = FakeTools(fail={"book_appointment"})
    e = make_engine("en-IN", tools=tools)
    for text in ("book a root canal tomorrow at 5 pm", "my name is Ravi", "98480 12345"):
        say(e, text)
    line = say(e, "yes")
    assert "give me your details" not in line
    assert line.startswith(P.phrase("en-IN", "handover_failed_action_known"))
    assert [r["phone"] for r in recorded(tools)] == ["9848012345"]


@pytest.mark.parametrize(("language", "refusal"), [("en-IN", "no thanks"), ("te-IN", "వద్దు అండి")])
def test_no_thanks_to_the_caller_id_number_asks_for_the_right_one(language, refusal):
    """Review 2026-09-25: "no thanks" to "the number ending 2345?" cancelled a callback the caller
    had asked for. Only "don't call" cancels there."""
    e, tools = _caller_id_engine(language)
    say(e, "please call me back about braces")
    say(e, "my name is Satwik")
    assert e.state.awaiting == "confirm_callback_number"
    say(e, refusal)
    assert e.state.goal == GOAL_LEAD and e.state.awaiting == "phone_number"
    say(e, "98480 99999")
    assert [r["phone"] for r in recorded(tools)] == ["9848099999"]


def test_dont_call_me_to_the_caller_id_number_cancels():
    e, tools = _caller_id_engine()
    say(e, "please call me back about braces")
    say(e, "my name is Satwik")
    line = say(e, "no, don't call me")
    assert not recorded(tools) and line == P.phrase("en-IN", "callback_declined")


def _leaving_mid_booking(language: str = "en-IN"):
    e, tools = engine(language)
    say(e, "I want to book an appointment on Friday at 5 pm")
    say(e, "my number is 98480 12345")
    assert e.state.goal == GOAL_BOOK and not e.state.completed
    return e, tools


def test_leaving_an_unfinished_booking_after_giving_a_number_is_offered_a_callback():
    """Replayed console call: the caller gave their number, the booking could not be finished, and
    they left with "nothing has been booked" - a customer the business never heard about."""
    e, tools = _leaving_mid_booking()
    line = say(e, "okay thank you, bye")
    assert line == P.phrase("en-IN", "offer_callback_at_bye", phone=P.speak_phone("9848012345"))
    assert not e.state.closed
    say(e, "yes please")
    say(e, "my name is Ravi")
    saved = recorded(tools)
    assert [(r["caller_name"], r["phone"]) for r in saved] == [("Ravi", "9848012345")]
    assert "Left before it was finished" in saved[0]["message"]
    assert "book appointment" in saved[0]["message"], "the team knows what to finish"


@pytest.mark.parametrize("answer", ["no", "no thanks, bye", "bye"])
def test_turning_the_offer_down_closes_honestly(answer):
    e, tools = _leaving_mid_booking()
    say(e, "bye")
    line = say(e, answer)
    assert e.state.closed and not recorded(tools)
    assert line == P.phrase("en-IN", "bye_incomplete")


def test_the_offer_is_made_once_and_only_with_a_number_the_caller_gave():
    e, tools = engine("en-IN")
    say(e, "I want to book an appointment on Friday at 5 pm")
    line = say(e, "bye")                                  # no number given: nothing to offer
    assert e.state.closed and line == P.phrase("en-IN", "bye_incomplete")
