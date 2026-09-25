"""The caller's reply to "Is there anything else I can help with?".

A bare "okay" or "yes" used to hand the call to free chat with no question open, so the "no" that
followed never ended the call, and "nothing" was not understood as a no at all.
"""
from __future__ import annotations

import pytest

from tests.test_engine import make_engine, say
from voiceops_runtime.conversation import phrases as P


def _asked_anything_else(language: str = "en-IN"):
    # The question is answered (a configured fact), then "anything else?" is open.
    e = make_engine(language=language, facts={"hours": "We are open 10 AM to 7 PM, Monday to Saturday."})
    say(e, "what are your timings")
    e.state.awaiting = "anything_else"
    return e


@pytest.mark.parametrize("reply", ["nothing", "Nothing.", "I'm good", "that's it", "no", "no thanks", "nahi"])
def test_nothing_more_ends_the_call(reply):
    e = _asked_anything_else()
    assert say(e, reply) == P.phrase("en-IN", "goodbye") and e.state.closed


@pytest.mark.parametrize("reply", ["okay", "hmm", "alright"])
def test_okay_asks_again_once_and_a_second_okay_is_goodbye(reply):
    e = _asked_anything_else()
    assert say(e, reply) in P.variants("en-IN", "anything_else")
    assert e.state.awaiting == "anything_else" and not e.state.closed
    assert say(e, reply) == P.phrase("en-IN", "goodbye") and e.state.closed


@pytest.mark.parametrize("reply", ["yes", "yes please", "haan"])
def test_a_bare_yes_invites_the_question_and_keeps_it_open(reply):
    e = _asked_anything_else()
    assert say(e, reply) in P.variants("en-IN", "what_else")
    assert say(e, "no") == P.phrase("en-IN", "goodbye") and e.state.closed


def test_a_real_question_after_anything_else_is_answered_not_closed():
    e = _asked_anything_else()
    say(e, "nothing, but what are your hours?")
    assert not e.state.closed and e.decision.intent == "faq"


@pytest.mark.parametrize(("language", "reply"), [("te-IN", "ఏమీ లేదు"), ("hi-IN", "कुछ नहीं")])
def test_nothing_more_in_telugu_and_hindi_ends_the_call(language, reply):
    e = _asked_anything_else(language)
    assert say(e, reply) == P.phrase(language, "goodbye") and e.state.closed


@pytest.mark.parametrize("reply", ["No, do you have parking on Sundays?", "no what time do you close",
                                   "no, is parking free", "nahi, aap kab tak khulte hain"])
def test_a_no_that_carries_a_question_is_answered_not_hung_up_on(reply):
    """Review 2026-09-25: every one of these got "Thank you for calling. Goodbye!"."""
    e = _asked_anything_else()
    say(e, reply)
    assert not e.state.closed


@pytest.mark.parametrize("reply", ["no sir that's it", "no I'm good", "no no"])
def test_a_plain_no_still_ends_the_call(reply):
    e = _asked_anything_else()
    assert say(e, reply) == P.phrase("en-IN", "goodbye") and e.state.closed


def test_a_second_booking_after_the_first_is_a_new_booking():
    """Review 2026-09-25: "book a consultation too" was merged into the finished booking and handed
    to free chat - nothing booked, whatever the model said."""
    from tests.test_engine import FakeTools

    tools = FakeTools()
    e = make_engine(tools=tools)
    for text in ("book a root canal tomorrow at 5 pm", "my name is Ravi", "98480 12345", "yes",
                 "I'd like to book a consultation too", "day after tomorrow at 11:30 am", "yes"):
        say(e, text)
    booked = [args for name, args in tools.calls if name == "book_appointment"]
    assert [b["service"] for b in booked] == ["root canal", "consultation"]
    assert booked[1]["patient_phone"] == "9848012345", "the caller's number carries over"


def test_asking_about_a_saved_callback_does_not_save_it_twice():
    from tests.test_callbacks import engine, recorded

    e, tools = engine("en-IN")
    for text in ("please call me back about braces", "my name is Ravi", "98480 12345"):
        say(e, text)
    line = say(e, "so you will get back to me, right?")
    assert len(recorded(tools)) == 1
    assert line.startswith(P.phrase("en-IN", "callback_already_taken", phone=P.speak_phone("9848012345")))
