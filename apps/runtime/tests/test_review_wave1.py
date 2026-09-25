"""The adversarial review of the 2026-09-25 recent-call fixes (wave 1): every confirmed defect, as a rule.

A put-off is never a yes; a known caller's "that number?" offer takes yes and no as the answer; a declined
hand-off leaves nothing behind; the same number said back is a confirmation, not a correction; a new
question after a saved lead is recorded; words, names and Telugu words that only sound like a product are
not requests or products.
"""
from __future__ import annotations

import pytest

from tests.test_recent_calls import (
    CAPTURE_LEAD,
    CONSULTANCY,
    INSURER,
    TODAY,
    Tools,
    a_saved_lead,
    consultancy,
    say,
    variants,
)
from voiceops_runtime.conversation import caller_requests as RQ
from voiceops_runtime.conversation import slots as S
from voiceops_runtime.conversation.engine import (
    INTENT_FAQ,
    INTENT_HUMAN,
    INTENT_REPEAT,
    ConversationEngine,
    classify_intent,
)
from voiceops_runtime.conversation.goals import Workflow, workflow_from_config


def _insurer_with_handover(language="en-IN", name=None, phone="9848012345"):
    wf = Workflow(services=list(INSURER), profile="SecureShield Insurance.", next_step="callback")
    tools = Tools()
    e = ConversationEngine(wf, language=language, today=TODAY, run_tool=tools, search=None)
    e.preload_customer(name=name, phone=phone)
    say(e, "Does the travel insurance cover adventure sports?")
    follow = e.model_follow_up("I don't have that information with me.")
    e.note_spoken("I don't have that information with me. " + follow)
    assert e.state.handover_pending, follow
    return e, tools


@pytest.mark.parametrize("language, yes, no", [("en-IN", "yes", "no"), ("te-IN", "అవును", "వద్దు"),
                                               ("hi-IN", "हाँ", "नहीं")])
def test_a_known_callers_hand_off_takes_yes_and_no_as_the_answer_to_the_offer(language, yes, no):
    e, tools = _insurer_with_handover(language, name="Ravi")
    assert e.state.awaiting == "confirm_callback_number"
    say(e, yes)
    taken = tools.named("take_message")
    assert taken and taken[0]["phone"] == "9848012345"
    e, tools = _insurer_with_handover(language, name="Ravi")
    say(e, no)
    assert not tools.calls and e.state.slots.get("phone_number") == "9848012345" and not e.state.active


@pytest.mark.parametrize("language, text", [("en-IN", "I need to think about it"),
                                            ("en-IN", "I need to discuss with my wife first"),
                                            ("te-IN", "నేను ఆలోచించాలనుకుంటున్నాను"), ("te-IN", "నేను ఆలోచిస్తాను")])
def test_putting_the_hand_off_off_is_never_a_yes_and_never_a_name(language, text):
    e, tools = _insurer_with_handover(language)
    say(e, text)
    assert "customer_name" not in e.state.slots and not e.state.callback_asked and not tools.calls


def test_a_question_with_later_in_it_is_answered_not_taken_as_a_no():
    e, _ = _insurer_with_handover()
    say(e, "Can I pay the premium later?")
    assert e.state.offers_declined == 0


def test_a_declined_hand_off_leaves_no_note_behind_for_a_later_call_back():
    e, tools = _insurer_with_handover()
    say(e, "no")
    say(e, "Please have someone call me back about the motor insurance renewal")
    say(e, "Ravi")
    say(e, "yes")
    notes = [a["message"] for a in tools.named("take_message")]
    assert notes and all("adventure" not in n for n in notes)


@pytest.mark.parametrize("text", ["yes, 98480 12345", "98480 12345", "+91 98480 12345"])
def test_confirming_the_read_back_by_saying_the_number_is_not_a_second_record(text):
    e, tools = a_saved_lead()
    say(e, "Can you repeat my number?")
    say(e, text)
    assert [n for n, _ in tools.calls] == ["create_lead"]


def test_a_new_request_after_a_saved_lead_is_recorded_and_a_reminder_is_not():
    e, tools = a_saved_lead()
    say(e, "you'll call me back, right?")
    assert [n for n, _ in tools.calls] == ["create_lead"]
    say(e, "Please ask your team to call me back about the education loan as well")
    say(e, "yes")
    notes = [a["message"] for a in tools.named("take_message")]
    assert notes and "education loan" in notes[-1]


def test_no_to_a_lead_jobs_own_yes_no_question_answers_it():
    slots = CAPTURE_LEAD["slots"]
    job = {**CAPTURE_LEAD, "slots": [slots[0], {"name": "ielts_done", "type": "yes_no",
                                                "question": {"en-IN": "Have you already taken the IELTS?"}},
                                     *slots[1:]]}
    e = ConversationEngine(workflow_from_config({**CONSULTANCY, "goals": [job]}), language="en-IN", today=TODAY,
                           run_tool=Tools(), search=None)
    say(e, "I am interested in data science")
    say(e, "No")
    assert e.state.active and e.state.goal == "capture_lead"


@pytest.mark.parametrize("text", ["Why do I need to give my Aadhaar number for the claim?",
                                  "What is the reason the doctor asked me to take an X-ray before the root canal?",
                                  "Why is it showing a different name on my policy document"])
def test_a_rules_question_about_documents_is_not_answered_with_why_we_need_your_number(text):
    e, _ = consultancy()
    line = say(e, text)
    assert not any(line.startswith(v.split("{", 1)[0]) for v in variants("en-IN", "why_contact"))


@pytest.mark.parametrize("text", ["That's fine", "no problem"])
def test_that_is_fine_to_an_offer_is_a_yes(text):
    assert not RQ.soft_declines(text)


@pytest.mark.parametrize("text", ["Why do you ask for an advance payment for custom sofas?",
                                  "डॉक्टर ने बताया था कि रूट कैनाल करना पड़ेगा, उसकी फीस कितनी है?",
                                  "ఏజెంట్ కి ఇంతకుముందే చెప్పాను, క్లెయిమ్ స్టేటస్ ఏంటి?"])
def test_a_question_that_mentions_telling_or_asking_is_not_a_complaint(text):
    assert not RQ.complains_already_told(text)


@pytest.mark.parametrize("text, intent", [
    ("Is there a human I can speak to?", INTENT_HUMAN), ("Representative please?", INTENT_HUMAN),
    ("Is there a receptionist available?", INTENT_HUMAN), ("What? I can't hear you", INTENT_REPEAT),
    ("Sorry? I didn't get you", INTENT_REPEAT),
    ("I'm not feeling well, I want to book an appointment for tomorrow", "book_appointment"),
    ("I booked for tomorrow but I'm not feeling well, please cancel my appointment", "cancel_appointment"),
    ("what is the cancellation fee", INTENT_FAQ),
])
def test_keywords_match_whole_requests(text, intent):
    assert classify_intent(text)[0] == intent


@pytest.mark.parametrize("text", ["I want to become a staff nurse, do you have courses?", "Mallikarjun", "Badal"])
def test_parts_of_words_and_names_are_not_requests(text):
    assert classify_intent(text)[0] not in (INTENT_HUMAN, INTENT_REPEAT, "reschedule_appointment")


def test_a_name_that_contains_a_romanised_verb_is_a_name_when_asked_for():
    e, _ = consultancy()
    say(e, "I am interested in data science")
    say(e, "Badal Kumar")
    assert e.state.slots.get("customer_name") == "Badal Kumar" and e.state.goal == "capture_lead"


@pytest.mark.parametrize("text", ["తర్వాత కాల్ చేస్తాను", "క్లెయిమ్ సెటిల్ అయిన తర్వాత డబ్బు ఎప్పుడు వస్తుంది?",
                                  "బ్రష్ చేసేటప్పుడు రక్తం వస్తుంది", "నేను ఏమీ కొనాలి అనుకోవట్లేదు"])
def test_native_telugu_words_that_sound_like_a_product_are_not_one(text):
    catalogue = [*INSURER, "Braces", "Root Canal"]
    assert S.extract_all(text, today=TODAY, catalogue=catalogue, language="te-IN").get("service") is None


@pytest.mark.parametrize("text, entry", [("బ్రేసెస్", "Braces"), ("రూట్ కెనాల్", "Root Canal"), ("మోటారు", "motor insurance")])
def test_products_said_in_telugu_script_still_match(text, entry):
    catalogue = [*INSURER, "Braces", "Root Canal"]
    hit = S.extract_all(text, today=TODAY, catalogue=catalogue, language="te-IN").get("service")
    assert hit is not None and hit.value == entry


@pytest.mark.parametrize("language, text, filled", [
    ("te-IN", "I am interested in data science", "data science"),
    ("hi-IN", "नमस्ते, मुझे जानकारी चाहिए", None),
])
def test_telugu_and_hindi_seeding_never_saves_function_words(language, text, filled):
    e, _ = consultancy(language)
    say(e, text)
    assert e.state.slots.get("interest") == filled


def test_the_turn_that_asks_which_case_applies_does_not_also_offer():
    passage = ("A waiting period may apply to certain treatments. The exact waiting period depends on the policy "
               "selected. If the policy is older than two years, no waiting period applies; if it is newer, a "
               "30-day waiting period applies.")

    async def search(q):
        return [passage]

    wf = Workflow(services=list(INSURER), profile="SecureShield Insurance.", next_step="callback")
    e = ConversationEngine(wf, language="en-IN", today=TODAY, run_tool=Tools(), search=search)
    say(e, "I want to know more about the waiting period")
    assert e.decision.conditional and not e.decision.offer_after
