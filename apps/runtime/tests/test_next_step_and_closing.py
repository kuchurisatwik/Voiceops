"""The next step after an answer, and closing the call (SecureShield insurance call, 2026-09-25).

The agent asked "shall I book an appointment?" and never waited for the answer, so "చేయండి" (do it)
went to free chat and no name or number was ever asked; an insurer was run as a clinic; polite
Telugu yes/no ("అవునండి", "లేదండి") was not understood; and "anything else?" was not waited on, so the
call did not end.
"""
from __future__ import annotations

import pytest

from tests.test_engine import FakeTools, make_engine, say
from voiceops_runtime.conversation import phrases as P
from voiceops_runtime.conversation import slots as S
from voiceops_runtime.conversation.engine import INTENT_BOOK, INTENT_FAQ, INTENT_HUMAN, INTENT_LEAD, classify_intent
from voiceops_runtime.conversation.goals import GOAL_BOOK, GOAL_LEAD, Workflow, workflow_from_config

INSURER = ["health insurance", "motor insurance", "travel insurance", "term life insurance"]
PROFILE = "SecureShield Insurance. Health, motor, travel and term life insurance. Gold Health Plan: up to 10 lakh."


def insurer(language, tools=None, next_step="callback"):
    tools = tools or FakeTools(taken=())
    wf = Workflow(services=list(INSURER), profile=PROFILE, next_step=next_step)
    return make_engine(language, tools=tools, workflow=wf), tools


def taken(tools):
    return [a for n, a in tools.calls if n == "take_message"]


# ---- (1) the catalogue's offer is awaited --------------------------------------------------------
@pytest.mark.parametrize("language, ask, yes", [
    ("te-IN", "యా నేను ఇన్సూరెన్స్ సర్వీసెస్ గురించి చూద్దాం అనుకుంటున్నానండి", "చేయండి."),
    ("en-IN", "what services do you offer?", "yes"),
    ("hi-IN", "आपकी सर्विसेस क्या हैं?", "हाँ"),
])
def test_yes_to_the_booking_offer_after_the_catalogue_starts_the_booking(language, ask, yes):
    e = make_engine(language)                       # a clinic: next step is a booking
    say(e, ask)
    assert e.state.awaiting == "offer_booking"
    say(e, yes)
    assert e.state.goal == GOAL_BOOK


@pytest.mark.parametrize("language, ask, asks_contact, name, number", [
    ("te-IN", "యా నేను ఇన్సూరెన్స్ సర్వీసెస్ గురించి చూద్దాం అనుకుంటున్నానండి", "మీ టీమ్ నన్ను కాంటాక్ట్ చేయండి",
     "నా పేరు సాత్విక్", "98480 12345"),
    ("en-IN", "what services do you offer?", "please have your team call me", "Satwik", "98480 12345"),
    ("hi-IN", "आपकी सर्विसेस क्या हैं?", "मुझसे संपर्क कीजिए", "मेरा नाम सात्विक है", "98480 12345"),
])
def test_an_insurer_lists_what_it_offers_and_takes_name_and_number_when_asked(language, ask, asks_contact, name,
                                                                               number):
    """An insurer's list ends "which one would you like to know about?" - not an appointment, and
    not an advisor call nobody asked for yet. Asked to be contacted, it takes name and number."""
    e, tools = insurer(language)
    line = say(e, ask)
    assert line == P.phrase(language, "services_are_which",
                            services=P.join_list(INSURER, language, joiner="and"))
    assert "appointment" not in line.lower() and "అపాయింట్" not in line and "अपॉइंटमेंट" not in line
    assert e.state.awaiting == "which_service", "waits for which one - no offer armed"
    say(e, asks_contact)
    assert e.state.goal == GOAL_LEAD and e.state.awaiting == "customer_name"
    say(e, name)
    assert e.state.awaiting == "phone_number"
    say(e, number)
    saved = taken(tools)
    assert saved and saved[0]["phone"] == "9848012345"


# ---- (2) the caller asking for their details to be taken ------------------------------------------
@pytest.mark.parametrize("text", [
    "గోల్డ్ లైఫ్ ఇన్సూరెన్స్ గురించి తెలుసుకోవాలి కాబట్టి. దాని నుంచి కాల్ అంటే నా డీటెయిల్స్ తీసుకోండి.",
    "అప్పుడు మీ వాళ్ళు తన కాంటాక్ట్ అయితే.",
    "నా నంబర్ నోట్ చేసుకోండి",
    "మీ టీమ్ నన్ను కాంటాక్ట్ చేయండి",
    "मेरी डिटेल्स ले लीजिए",
    "मुझसे संपर्क कीजिए",
    "take my details",
    "can someone call me about the gold plan",
    "please have an advisor contact me",
])
def test_take_my_details_is_a_callback_request(text):
    assert classify_intent(text)[0] == INTENT_LEAD


@pytest.mark.parametrize("text, intent", [
    ("what is your contact number?", INTENT_FAQ),
    ("మీ కాంటాక్ట్ నంబర్ ఏంటి?", INTENT_FAQ),
    ("రియర్ పర్సన్ కనెక్టివిటీ ఇస్తా అన్నారు.", INTENT_HUMAN),
    ("I want to talk to an agent", INTENT_HUMAN),
])
def test_neighbours_of_the_new_callback_words(text, intent):
    assert classify_intent(text)[0] == intent


def test_the_real_call_line_now_takes_name_and_number_in_telugu():
    e, tools = insurer("te-IN")
    line = say(e, "గోల్డ్ లైఫ్ ఇన్సూరెన్స్ గురించి తెలుసుకోవాలి కాబట్టి. దాని నుంచి కాల్ అంటే నా డీటెయిల్స్ తీసుకోండి.")
    assert e.state.goal == GOAL_LEAD and any(v in line for v in P.variants("te-IN", "ask_customer_name"))
    say(e, "సాత్విక్")
    say(e, "98480 12345")
    assert taken(tools) and "గోల్డ్ లైఫ్" in taken(tools)[0]["message"]


def test_asking_for_a_real_person_becomes_a_callback_with_details():
    e, tools = insurer("te-IN")
    line = say(e, "రియర్ పర్సన్ కనెక్టివిటీ ఇస్తా అన్నారు.")
    assert e.state.goal == GOAL_LEAD and e.state.awaiting == "customer_name", line


# ---- (3) "book an appointment" at a business without an appointment book --------------------------
@pytest.mark.parametrize("language, text", [
    ("en-IN", "I want to book an appointment for health insurance"),
    ("te-IN", "health insurance కోసం అపాయింట్‌మెంట్ బుక్ చేయండి"),
    ("te-IN", "గోల్డ్ హెల్త్ ప్లాన్ కోసం అపాయింట్‌మెంట్ బుక్ చేయండి"),
])
def test_an_insurer_takes_details_for_an_appointment_request(language, text):
    e, tools = insurer(language)
    line = say(e, text)
    assert e.state.goal == GOAL_LEAD and any(v in line for v in P.variants(language, "ask_customer_name")), line
    say(e, "Satwik" if language == "en-IN" else "సాత్విక్")
    say(e, "98480 12345")
    assert taken(tools)


@pytest.mark.parametrize("text, intent", [
    ("I want to book an appointment for health insurance", INTENT_BOOK),
    ("do you accept insurance for appointments?", INTENT_FAQ),
    ("how much is an appointment with insurance", INTENT_FAQ),
    ("tell me about your services", INTENT_FAQ),
])
def test_an_explicit_booking_beats_a_topic_noun_but_not_a_question(text, intent):
    assert classify_intent(text)[0] == intent


def test_a_clinic_still_books():
    e, tools = insurer("en-IN", next_step="book")
    say(e, "I want to book an appointment for health insurance")
    assert e.state.goal == GOAL_BOOK and e.state.awaiting == "date"


# ---- (4) closing: Telugu honorific yes/no, declined offers keep "anything else?" open --------------
@pytest.mark.parametrize("word, value", [
    ("లేదండి", "no"), ("లేదండి.", "no"), ("కాదండి", "no"), ("వద్దండి", "no"), ("అవసరం లేదండి", "no"),
    ("అవునండి", "yes"), ("సరేనండి", "yes"),
])
def test_fused_honorific_answers(word, value):
    hit = S.extract_yes_no(word, language="te-IN")
    assert hit is not None and hit.value == value


def test_ledandi_to_anything_else_after_a_callback_ends_the_call():
    e, tools = insurer("te-IN")
    say(e, "నాకు కాల్ చేయండి")
    say(e, "సాత్విక్")
    say(e, "98480 12345")
    assert e.state.awaiting == "anything_else"
    line = say(e, "లేదండి")
    assert e.state.closed and e.decision.end_call and line == P.phrase("te-IN", "goodbye")


def test_avunandi_confirms_a_booking():
    e = make_engine("te-IN")
    for text in ("రూట్ కెనాల్ బుక్ చేయండి", "రేపు", "ఉదయం పది గంటలకి", "సాత్విక్", "98480 12345"):
        say(e, text)
    assert e.state.awaiting == "confirm_details"
    say(e, "అవునండి")
    assert e.state.completed


@pytest.mark.parametrize("language, first_no, second_no", [
    ("en-IN", "no", "no"),
    ("te-IN", "లేదండి. నో అండి.", "నో అండి."),
    ("hi-IN", "नहीं", "नहीं जी"),
])
def test_no_to_an_offer_then_no_to_anything_else_says_goodbye(language, first_no, second_no):
    e, _ = insurer(language, next_step="book")
    say(e, {"en-IN": "what services do you offer?", "te-IN": "మీ సర్వీసెస్ ఏంటి?",
            "hi-IN": "आपकी सर्विसेस क्या हैं?"}[language])
    assert e.state.awaiting == "offer_booking"
    say(e, first_no)
    assert e.state.awaiting == "anything_else"
    say(e, second_no)
    assert e.state.closed and e.decision.end_call


# ---- (5) the model promised a callback and asked "anything else?" -------------------------------
@pytest.mark.parametrize("language, promise, no, yes, name", [
    ("te-IN", "సరే, నేను team కి చెప్పి మీకు మళ్ళీ call వచ్చేలా message తీసుకుంటాను. ఇంకేమైనా సహాయం కావాలా?",
     "లేదండి. నో అండి.", "అవును", "సాత్విక్"),
    ("en-IN", "Okay, I'll pass a message to the team so they call you back. Is there anything else I can help with?",
     "no", "yes", "Satwik"),
    ("hi-IN", "ठीक है, मैं टीम को संदेश दे दूँगी, वे आपको कॉल बैक करेंगे। और कुछ मदद चाहिए?", "नहीं", "हाँ", "सात्विक"),
])
def test_an_unrecorded_promise_is_kept_before_the_call_ends(language, promise, no, yes, name):
    e, tools = insurer(language)
    say(e, "gold plan details" if language == "en-IN" else "గోల్డ్ ప్లాన్ వివరాలు")
    e.note_spoken(promise)
    assert e.state.awaiting == "anything_else" and e.state.callback_promised
    line = say(e, no)
    assert not e.state.closed and line == P.phrase(language, "offer_callback_promised")
    say(e, yes)
    assert e.state.goal == GOAL_LEAD and e.state.awaiting == "customer_name"
    say(e, name)
    say(e, "98480 12345")
    assert taken(tools)


def test_declining_the_promised_callback_closes_honestly():
    e, tools = insurer("te-IN")
    e.note_spoken("సరే, నేను team కి చెప్పి మీకు మళ్ళీ call వచ్చేలా message తీసుకుంటాను. ఇంకేమైనా సహాయం కావాలా?")
    say(e, "లేదండి")
    line = say(e, "వద్దండి")
    assert e.state.closed and line == P.phrase("te-IN", "bye_no_callback") and not taken(tools)


# ---- (6) an answer to the awaited slot is not swallowed as a clarification ------------------------
async def _rules(_query):
    return ["If you cancel more than 24 hours before the appointment, the fee is refunded in full. "
            "If you cancel less than 4 hours before, the fee is not refunded."]


def test_a_date_after_a_policy_question_fills_the_date():
    e = make_engine("en-IN", search=_rules)
    say(e, "I want to book a root canal")
    assert e.state.awaiting == "date"
    say(e, "what is the cancellation refund policy?")
    assert e.decision.conditional and e.state.clarifying
    line = say(e, "tomorrow")
    assert e.state.slots.get("date") and e.decision.kind == "say", line


# ---- (8) regressions the replay of all 145 stored calls found in the first draft -------------------
@pytest.mark.parametrize("language, hmm", [("en-IN", "Hmm"), ("te-IN", "ఆ"), ("hi-IN", "हम्म")])
def test_hmm_after_the_offer_is_not_consent(language, hmm):
    """Replayed call f20bf7df: "Hmm" to "Would you like to book?" started a booking."""
    e = make_engine(language)
    say(e, {"en-IN": "What services do you provide?", "te-IN": "మీ సర్వీసెస్ ఏంటి?",
            "hi-IN": "आपकी सर्विसेस क्या हैं?"}[language])
    line = say(e, hmm)
    assert e.state.goal is None and e.state.awaiting == "offer_booking" and line == ""


def test_book_and_list_the_services_still_lists_them():
    """Replayed call 02ec694b: "I want a booking - tell me your services" wants the list first."""
    assert classify_intent("నాకు అపాయింట్మెంట్ బుకింగ్ కావాలండి క్లినిక్ సర్వీసెస్ కి సర్వీసెస్ ఏమో చెప్పండి.")[0] == INTENT_FAQ


def test_a_promise_before_an_order_is_void_once_the_order_is_placed():
    """Replayed call a2b8e0c7: a restaurant order was placed, then "No" was met with a callback offer."""
    e, tools = insurer("en-IN")
    e.note_spoken("I'll check with the team if you need more details and can take a message.")
    assert e.state.callback_promised
    say(e, "please call me back about the gold plan")
    say(e, "Satwik")
    say(e, "98480 12345")
    line = say(e, "No")
    assert e.state.closed and line == P.phrase("en-IN", "goodbye")


def test_no_but_one_more_thing_is_not_a_goodbye():
    """Replayed call 2193c255: "ఆ లేదండి ... కాల్ చేశాను ఇంకొకటి" (no ... one more thing)."""
    e, _ = insurer("te-IN")
    e.note_spoken("సరే, నేను మా టీమ్‌కి ఈ మెసేజ్ ఇస్తాను. మీకు ఇంకేమైనా సహాయం కావాలా?")
    assert e.state.awaiting == "anything_else"
    line = say(e, "ఆ లేదండి అదే కనుక్కుందాం అనుకోని. కాల్ చేశాను ఇంకొకటి.")
    assert not e.state.closed and line != P.phrase("te-IN", "offer_callback_promised")
    assert e.state.callback_promised, "the promise is still owed at the real goodbye"


@pytest.mark.parametrize("fragment", ["నాకు", "దెన్", "ఆ ఆ", "हा."])
def test_a_fragment_is_not_taken_as_the_service(fragment):
    """Replayed calls 00c58e68, 594e9fd2, 604efc, 0138d0d7: pieces of speech became the service."""
    e, _ = insurer("te-IN", next_step="book")
    say(e, "అపాయింట్‌మెంట్ బుక్ చేయండి")
    say(e, fragment)
    assert "service" not in e.state.slots and e.state.awaiting == "service"


def test_english_nonsense_for_the_service_is_still_asked_again():
    e = make_engine("en-IN")
    say(e, "book an appointment")
    say(e, "the thing")
    assert e.state.awaiting == "service" and "service" not in e.state.slots


# ---- (7) configuration ------------------------------------------------------------------------
def test_next_step_comes_from_the_workflow():
    assert workflow_from_config({"next_step": "callback"}).next_step == "callback"
    assert workflow_from_config({"goal": "lead_qualification"}).next_step == "callback"
    assert workflow_from_config({"goal": "book_appointment"}).next_step == "book"
    assert workflow_from_config(None).next_step == "book"
