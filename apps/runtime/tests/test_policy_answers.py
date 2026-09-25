"""Policy questions: answered from the whole rule, asked about when the rule branches.

A clinic's cancellation policy has several true answers. These tests pin the four ways that went
wrong on the way to the caller, each measured with apps/api/scripts/live_agent_demo.py:

* "what is your cancellation policy" started a cancellation and asked for a phone number;
* a yes/no question with no keyword ("is rescheduling free") went to the model with no passages;
* the verbatim path read a heading, or half a line, or one branch of the rule, as the answer;
* the caller's reply to "is it a regular appointment or a procedure?" was sent wherever its own
  words pointed - "it is a root canal" became an offer to book one.
"""
from __future__ import annotations

import pytest

from tests.test_engine import make_engine, say
from voiceops_runtime.conversation import grounding as G
from voiceops_runtime.conversation.engine import (
    INTENT_CANCEL,
    INTENT_FAQ,
    INTENT_RESCHEDULE,
    answer_from_passages,
    classify_intent,
    search_query,
)
from voiceops_runtime.conversation.goals import GOAL_BOOK

# Hard-wrapped with a heading, as text arrives from a PDF: the shape that broke.
POLICY = """Appointment, cancellation and refund policy

Cancellations made more than 24 hours before the appointment time receive a full refund of
any advance paid. Cancellations made between 4 and 24 hours before the appointment retain 50
percent of the consultation fee. Cancellations made less than 4 hours before the appointment,
and no-shows, retain the full consultation fee.

For surgical procedures, root canal sittings and implant sittings the advance is
non-refundable if cancelled within 72 hours of the scheduled time, because the chair and the
specialist are blocked for you. Rescheduling a surgical procedure once, with more than 72
hours notice, carries no charge.

Patients under the age of 18 must be accompanied by a parent or legal guardian, who signs the
consent form before any procedure. Patients above the age of 60 are offered priority slots
between 10 AM and 12 PM on weekdays."""
HOURS = "We are open Monday to Saturday, 10 AM to 1 PM and 4 PM to 8 PM. We are closed on Sunday."


async def fake_search(query: str) -> list[str]:
    """The knowledge base as the runtime now receives it: short documents handed over whole."""
    low = query.lower()
    if any(w in low for w in ("timing", "opening hours", "when do you open")):
        return [HOURS]
    return [POLICY, HOURS]


def policy_engine(language: str = "en-IN"):
    return make_engine(language, search=fake_search)


# --- routing: a question about the rules is not a request ---------------------------------------

@pytest.mark.parametrize("text", [
    "what is your cancellation policy",
    "what happens if I cancel",
    "do I get my money back if I cancel",
    "is there a charge to reschedule",
    "रद्द करने पर पैसे वापस मिलेंगे क्या",
    "రద్దు చేస్తే డబ్బులు తిరిగి వస్తాయా",
])
def test_a_question_about_the_rules_is_not_a_request(text):
    assert classify_intent(text)[0] == INTENT_FAQ


@pytest.mark.parametrize("text, intent", [
    ("I want to cancel my appointment", INTENT_CANCEL),
    ("please cancel it", INTENT_CANCEL),
    ("can you reschedule my appointment", INTENT_RESCHEDULE),
])
def test_a_request_is_still_a_request(text, intent):
    assert classify_intent(text)[0] == intent


def test_the_cancellation_policy_is_answered_not_started():
    e = policy_engine()
    say(e, "what is your cancellation policy")
    assert not e.state.active, "a policy question started a cancellation"
    assert e.decision.llm_task == "faq_answer"
    assert any("72 hours" in p for p in e.decision.knowledge)


def test_a_yes_no_question_with_no_keyword_is_looked_up_not_guessed():
    e = policy_engine()
    say(e, "is rescheduling free")
    assert e.decision.llm_task == "faq_answer", "went to the model with nothing to answer from"
    assert any("Rescheduling a surgical procedure" in p for p in e.decision.knowledge)


# --- asking first when the rule branches ---------------------------------------------------------

def test_a_rule_with_branches_is_marked_for_the_model_to_ask():
    e = policy_engine()
    say(e, "what happens if I cancel")
    assert e.decision.kind == "llm" and e.decision.conditional
    assert not e.decision.followup


def test_a_plain_fact_is_still_read_out_without_asking_anything():
    e = policy_engine()
    line = say(e, "what are your timings")
    assert e.decision.kind == "say" and "10 AM" in line
    assert not e.decision.conditional


def test_one_branch_of_a_rule_is_never_read_out_as_the_answer():
    for question in ("what happens if I cancel", "do I get a refund if I cancel"):
        assert answer_from_passages(question, [POLICY]) is None


def test_a_heading_or_half_a_line_is_never_read_out():
    doc = "Parking\n\nParking is available behind the building for four cars."
    assert answer_from_passages("is there parking", [doc]) == \
        "Parking is available behind the building for four cars."
    wrapped = "Rescheduling a surgical procedure\nonce, with more than 72 hours notice, carries no charge."
    answer = answer_from_passages("is rescheduling a surgical procedure free", [wrapped])
    assert answer is None or answer.startswith("Rescheduling a surgical procedure once")


# --- the caller's reply goes back to the same rules ----------------------------------------------

def test_the_reply_is_answered_from_the_same_rules():
    e = policy_engine()
    say(e, "what happens if I cancel")
    e.note_spoken("Is it a regular appointment or a procedure like a root canal?")
    line = say(e, "it is a root canal")
    assert "book" not in line.lower(), "the reply was taken as an offer to book a root canal"
    assert e.decision.followup and e.decision.llm_task == "faq_answer"
    assert not e.decision.conditional, "one question back to the caller, not two"
    assert any("72 hours" in p for p in e.decision.knowledge)


def test_a_reply_that_names_an_appointment_does_not_start_a_booking():
    e = policy_engine()
    say(e, "what happens if I cancel")
    say(e, "it is a regular appointment")
    assert e.decision.followup and not e.state.active


def test_yes_answers_the_question_and_hmm_does_not():
    e = policy_engine()
    say(e, "what happens if I cancel")
    say(e, "yes")
    assert e.decision.followup

    e = policy_engine()
    say(e, "what happens if I cancel")
    assert say(e, "hmm") == ""
    assert not e.decision.followup


def test_a_new_question_after_asking_is_answered_on_its_own():
    e = policy_engine()
    say(e, "what happens if I cancel")
    line = say(e, "what are your timings")
    assert not e.decision.followup and "10 AM" in line


def test_the_reply_window_lasts_one_turn():
    e = policy_engine()
    say(e, "what happens if I cancel")
    say(e, "what are your timings")
    say(e, "it is a root canal")
    assert not e.decision.followup


def test_asking_to_book_after_a_policy_answer_still_books():
    e = policy_engine()
    say(e, "what happens if I cancel")
    say(e, "book me in for tomorrow at 4")
    assert e.state.goal == GOAL_BOOK and e.state.active
    assert not e.decision.followup


# --- how long, not how much ----------------------------------------------------------------------

@pytest.mark.parametrize("question", [
    "डिलीवरी में कितना समय लगता है",
    "how long does delivery take",
    "ఎంత సమయం పడుతుంది",
])
def test_a_question_about_how_long_is_not_sent_to_the_price_list(question):
    query = search_query(question)
    assert "price" not in query and "opening hours" not in query


@pytest.mark.parametrize("question, topic", [
    ("how much does a root canal cost", "price"),
    ("आपका समय क्या है", "opening hours"),
])
def test_price_and_hours_questions_still_get_their_topic(question, topic):
    assert topic in search_query(question)


# --- the grounding rules themselves --------------------------------------------------------------

@pytest.mark.parametrize("passage", [
    POLICY,
    "Patients under the age of 18 must come with a parent. Patients above the age of 60 get priority.",
])
def test_rules_with_branches_are_conditional(passage):
    assert G.is_conditional([passage])


@pytest.mark.parametrize("passage", [
    HOURS,
    "A consultation costs 400 rupees and is waived if you go ahead with treatment the same day. "
    "A filling is 1,800 to 2,500 rupees depending on the material.",
    "Delivery inside Hyderabad is free above 15,000 rupees, otherwise 600 rupees. "
    "Outside the city we charge 12 rupees per kilometre.",
    "Returns are accepted within seven days if the item is unused; custom-made items cannot be returned.",
])
def test_a_single_rule_or_a_plain_fact_is_not(passage):
    assert not G.is_conditional([passage])


def test_only_the_best_passage_decides():
    """A conditional passage ranked second is not a reason to question the caller."""
    assert not G.is_conditional([HOURS, POLICY])


def test_line_wraps_are_joined_and_headings_dropped():
    parts = G.sentences(G.strip_headings(POLICY))
    assert parts[0].startswith("Cancellations made more than 24 hours")
    assert "Rescheduling a surgical procedure once, with more than 72 hours notice, carries no charge." in parts
    # A wrapped line is not a heading, even when it is short and unpunctuated.
    assert G.strip_headings("We accept UPI, cards and\ncash.") == "We accept UPI, cards and\ncash."


def test_the_model_is_told_to_ask_to_answer_or_neither():
    asking = G.knowledge_rules(conditional=True, followup=False)
    answering = G.knowledge_rules(conditional=False, followup=True)
    plain = G.knowledge_rules(conditional=False, followup=False)
    assert "ask the one short question" in asking
    assert "Do not ask again" in answering and "ask the one short question" not in answering
    assert "ask the one short question" not in plain and "Do not ask again" not in plain
    # "Say you will check with the team" became promises of a call back nobody recorded (2026-09-25).
    assert all("never offer or promise a call back" in r and "check with the team" not in r
               for r in (asking, answering, plain))
