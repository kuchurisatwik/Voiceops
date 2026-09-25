"""Regressions for the second pass of the 2026-09-25 review: the verifiers' refinements.

Each test names the case a verifier reproduced. The theme is the same as the first pass: a caller who
wants to be contacted is contacted, an offer the caller never heard or turned down is not consent,
and nothing the engine says goes unanswered by silence.
"""
from __future__ import annotations

import pytest

from tests.test_callbacks import recorded
from tests.test_engine import FakeTools, make_engine, say
from voiceops_runtime.conversation import caller_requests as RQ
from voiceops_runtime.conversation import phrases as P
from voiceops_runtime.conversation.engine import INTENT_LEAD, classify_intent
from voiceops_runtime.conversation.goals import GOAL_BOOK, GOAL_LEAD, Workflow
from voiceops_runtime.conversation.loanwords import to_english

PROFILE = "SecureShield Insurance. Health, motor, travel and term life insurance."


def insurance(language: str = "en-IN", next_step: str = "callback"):
    tools = FakeTools()
    wf = Workflow(services=["health insurance", "motor insurance"], profile=PROFILE, next_step=next_step)
    return make_engine(language, tools=tools, workflow=wf), tools


def offered(e) -> None:
    """The engine's own callback offer, armed (as after "I don't have that detail")."""
    line = e.follow_up_line("no_info", post_hoc=True)
    assert line and e.state.awaiting == "offer_message"
    e.note_spoken(line, from_model=False)


# ---- a yes with a question starts the callback and waits for the name --------------------------

def test_a_sure_yes_with_a_question_takes_the_callback_and_waits_for_the_name():
    e, tools = insurance()
    say(e, "What does the gold plan cover?")
    offered(e)
    say(e, "Yes, and what is the premium for the gold plan?")
    assert e.state.goal == GOAL_LEAD and e.state.awaiting == "customer_name"
    say(e, "Ravi Kumar")
    say(e, "9848012345")
    saved = recorded(tools)
    assert saved and saved[0]["caller_name"] == "Ravi Kumar" and saved[0]["phone"] == "9848012345"


def test_a_lukewarm_okay_with_a_question_answers_the_question_and_starts_nothing():
    e, _ = insurance()
    say(e, "What does the gold plan cover?")
    offered(e)
    say(e, "okay, what is the premium?")
    assert e.state.goal != GOAL_LEAD and e.state.awaiting is None


# ---- a fragment at an offer gets the offer again, and a second one too -------------------------

def test_a_fragment_at_an_offer_asks_the_offer_again_both_times():
    e, _ = insurance()
    say(e, "What does the gold plan cover?")
    offered(e)
    question = P.phrase("en-IN", "offer_callback")
    first = say(e, "then")
    second = say(e, "you")
    assert question in first and question in second
    assert e.state.awaiting == "offer_message"


@pytest.mark.parametrize("accept", ["చెసెయ్యండి", "ఇచ్చేయండి", "చేసెయ్యండి"])
def test_telugu_ways_of_saying_do_it_accept_the_offer(accept):
    e, _ = insurance("te-IN")
    say(e, "గోల్డ్ ప్లాన్ గురించి చెప్పండి")
    offered(e)
    say(e, accept)
    assert e.state.goal == GOAL_LEAD


def test_not_now_declines_the_offer():
    e, _ = insurance()
    say(e, "What does the gold plan cover?")
    offered(e)
    say(e, "not now")
    assert e.state.goal != GOAL_LEAD and e.state.awaiting == "anything_else"


# ---- the model's request for details and for a booking ------------------------------------------

def test_the_models_name_question_at_a_clinic_after_a_booking_request_waits_for_the_name():
    tools = FakeTools()
    e = make_engine("en-IN", tools=tools)
    say(e, "Do you do root canals? I want to book one")
    e.state.goal, e.state.awaiting = None, None         # as if the model had taken the turn
    e._last_text = "I want to book a root canal"
    e.note_spoken("Sure. To book it, may I have your name?")
    assert e.state.goal == GOAL_BOOK and e.state.awaiting == "customer_name"


def test_an_offer_past_the_cap_that_the_caller_heard_is_still_armed():
    e, _ = insurance()
    say(e, "What does the gold plan cover?")
    e.state.offers_made = 2
    e.note_spoken("I don't have that detail. Would you like our team to call you back about it?")
    assert e.state.awaiting == "offer_message"
    say(e, "yes please")
    assert e.state.goal == GOAL_LEAD


def test_no_offer_is_added_after_the_model_asked_for_the_details_itself():
    e, _ = insurance()
    say(e, "Tell me about the travel plan")
    reply = "I don't have the full details here. Please share your name and number."
    assert e.model_follow_up(reply) == ""
    e.note_spoken(reply)
    assert e.state.goal == GOAL_LEAD and e.state.awaiting == "customer_name"


def test_the_follow_up_is_the_counted_offer_after_i_dont_have_that():
    e, _ = insurance()
    say(e, "What is the claim settlement ratio?")
    line = e.model_follow_up("I don't have that detail with me right now.")
    # Since 2026-09-25 the hand-off asks for the name straight away (counted like any offer).
    assert line.startswith(P.phrase("en-IN", "handover_intro_after")) and e.state.offers_made == 1
    assert e.state.goal == GOAL_LEAD and e.state.awaiting == "customer_name" and e.state.handover_pending


# ---- what the caller heard -----------------------------------------------------------------------

def test_an_offer_cut_off_is_not_waiting_even_when_the_voice_said_rupees():
    e, _ = insurance()
    say(e, "What does the gold plan cover?")
    offered(e)
    sent = "Gold covers up to five lakh rupees. " + P.phrase("en-IN", "offer_callback")
    e.note_heard("Gold covers up to five lakh rupees.", interrupted=True, said=sent)
    assert e.state.awaiting is None and e.state.unheard is not None


def test_a_prefix_said_on_its_own_counts_as_part_of_the_reply():
    tools = FakeTools()
    e = make_engine("en-IN", tools=tools)
    say(e, "book a root canal tomorrow at 5 pm, I'm Ravi, 9848012345")
    assert e.state.awaiting == "confirm_details"
    say(e, "no, make it 10 am")
    assert e.state.awaiting == "confirm_details"
    reply = " ".join(e._reply)
    first = reply.split(".")[0] + "."
    e.note_heard(first, interrupted=True)
    assert e.state.awaiting is None, "the confirmation question was never heard"
    say(e, "yes")
    assert not any(n == "book_appointment" for n, _ in tools.calls)


# ---- outcomes --------------------------------------------------------------------------------

def test_a_promise_the_caller_hung_up_on_is_a_callback_not_taken():
    e, _ = insurance()
    say(e, "What does the gold plan cover?")
    e.note_spoken("Our team will call you back with the details.")
    assert e.state.callback_promised and e.outcome() == "callback_not_taken"


def test_a_callback_asked_for_then_refused_is_handled():
    e, _ = insurance()
    say(e, "please call me back about the gold plan")
    assert e.state.goal == GOAL_LEAD
    say(e, "actually don't call me")
    assert e.outcome() == "handled"


def test_a_promise_after_a_finished_booking_is_not_a_callback_owed():
    tools = FakeTools()
    e = make_engine("en-IN", tools=tools)
    say(e, "book a root canal tomorrow at 5 pm, I'm Ravi, 9848012345")
    say(e, "yes")
    assert e.state.completed
    e.follow_up_line("promise", post_hoc=True)
    e.note_spoken("The clinic will call you to confirm the day before.")
    assert not e.state.callback_promised


# ---- goodbyes and thanks at offers --------------------------------------------------------------

def test_okay_thanks_to_a_callback_offer_is_taken_as_yes():
    e, _ = insurance()
    say(e, "What does the gold plan cover?")
    offered(e)
    say(e, "okay thanks")
    assert e.state.goal == GOAL_LEAD and e.state.awaiting == "customer_name"


def test_okay_bye_to_a_callback_offer_is_a_goodbye():
    e, _ = insurance()
    say(e, "What does the gold plan cover?")
    offered(e)
    say(e, "okay bye")
    assert e.state.goal != GOAL_LEAD and e.state.closed


def test_thanks_while_the_callback_number_is_confirmed_asks_for_it_again():
    e, tools = insurance()
    e.preload_customer(phone="9848012345")
    say(e, "please call me back about the gold plan")
    say(e, "Ravi")
    assert e.state.awaiting == "confirm_callback_number"
    line = say(e, "thank you")
    assert e.state.awaiting == "confirm_callback_number" and "2345" in line.replace(" ", "")
    assert not recorded(tools)


# ---- a yes to the model's own question is answered ---------------------------------------------

@pytest.mark.parametrize("ack", ["haan", "సరే", "okay"])
def test_a_yes_to_the_models_own_question_goes_back_to_the_model(ack):
    e, _ = insurance()
    say(e, "What plans do you have for my parents?")
    e.note_spoken("We have the Senior Care plan. Would you like to hear what it covers?")
    say(e, ack)
    assert e.decision.kind == "llm"


def test_hmm_after_the_models_question_is_still_thinking():
    e, _ = insurance()
    say(e, "What plans do you have for my parents?")
    e.note_spoken("We have the Senior Care plan. Would you like to hear what it covers?")
    assert say(e, "hmm") == "" and e.decision.kind == "say"


# ---- which one, and the list ---------------------------------------------------------------------

def test_wanting_the_one_named_after_which_one_is_offered_the_next_step():
    e, _ = insurance()
    say(e, "What services do you offer?")
    assert e.state.awaiting == "which_service"
    say(e, "I want health insurance")
    assert e.state.awaiting == "offer_message" or e.state.goal == GOAL_LEAD


@pytest.mark.parametrize("text", ["Your service is bad!", "The treatment was painful.", "service was slow?"])
def test_complaints_with_punctuation_are_not_list_requests(text):
    e, _ = insurance()
    say(e, text)
    assert not e.state.catalogue_said


def test_tell_me_about_your_service_lists_them():
    e, _ = insurance()
    say(e, "Tell me about your service")
    assert e.state.catalogue_said


# ---- the name before a request, never the topic after it ---------------------------------------

def test_the_topic_after_take_my_details_is_not_taken_as_the_name():
    e, _ = insurance()
    say(e, "please call me back about the gold plan")
    assert e.state.awaiting == "customer_name"
    say(e, "take my details, it's about the gold plan")
    assert "customer_name" not in e.state.slots and e.state.awaiting == "customer_name"


def test_the_name_before_take_my_details_is_kept():
    e, _ = insurance("te-IN")
    say(e, "నాకు కాల్ బ్యాక్ కావాలి")
    assert e.state.awaiting == "customer_name"
    say(e, "సాత్విక్ అండి, నా డీటెయిల్స్ తీసుకోండి")
    assert e.state.slots.get("customer_name") == "సాత్విక్"


def test_split_at_request():
    assert RQ.split_at_request("Satwik, take my details please") == ("satwik", "please")
    assert RQ.split_at_request("what is the premium") == ("what is the premium", "")


# ---- lexicon -----------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Did you note my number?", "have you saved my details?", "I'll call you back later.", "we will call back",
    "let me call you tomorrow", "कल मैं फोन करूँगा", "बाद में कॉल कर लूँगा", "తర్వాత ఫోన్ చేస్తాను",
])
def test_the_caller_calling_back_or_checking_is_not_a_request(text):
    assert classify_intent(text)[0] != INTENT_LEAD


@pytest.mark.parametrize("text", ["I'll wait for your call back.", "I will wait for your callback, please call me."])
def test_waiting_for_our_call_is_a_request(text):
    assert classify_intent(text)[0] == INTENT_LEAD


def test_no_more_in_telugu_script_is_no_more():
    assert to_english("నో మోర్ డౌట్స్ అండి").startswith("no ")
    assert RQ.wants_more("ఐ వాంట్ టు నో మోర్ అబౌట్ ది సిల్వర్ ప్లాన్")


@pytest.mark.parametrize("text", ["నో మోర్ డౌట్స్ అండి", "నో మోర్ క్వశ్చన్స్"])
def test_no_more_questions_ends_the_call_at_anything_else(text):
    e, _ = insurance("te-IN")
    say(e, "ఓపెనింగ్ టైమింగ్స్ ఏంటి?")
    e.state.awaiting = "anything_else"
    say(e, text)
    assert e.state.closed


# ---- found by replaying the stored calls with fragments joined ----------------------------------

def test_a_number_said_with_repeat_my_number_is_kept_and_read_back():
    tools = FakeTools()
    e = make_engine("te-IN", tools=tools)
    say(e, "రూట్ కెనాల్ అపాయింట్మెంట్ రేపు సాయంత్రం 5 గంటలకు")
    say(e, "సాత్విక్")
    assert e.state.awaiting == "phone_number"
    line = say(e, "ఎయిట్ టూ ఫోర్ డబల్ సెవెన్ టూ వన్ ఫోర్ జీరో ఫోర్ నా నెంబర్ రిపీట్ చేయరా ఒకసారి?")
    assert e.state.slots.get("phone_number") == "8247721404"
    assert "82477 21404" in line and e.state.awaiting == "confirm_details"


@pytest.mark.parametrize("language, text", [
    ("te-IN", "నాకు ఒక ఇన్సూరెన్స్ బుక్ చేసుకోవాలని ఉంది, లైక్ స్టార్ట్ చేయాలని ఉంది, ఏమైనా సజెస్ట్ చేస్తారా?"),
    ("en-IN", "I want to book a health policy, which one would you suggest?"),
])
def test_an_advice_question_at_an_insurer_is_answered_with_the_offer_after(language, text):
    e, _ = insurance(language)
    say(e, text)
    assert e.state.goal != GOAL_LEAD and e.decision.kind == "llm" and e.decision.offer_after


def test_a_plain_appointment_request_at_an_insurer_still_takes_details():
    e, _ = insurance()
    say(e, "I want to book an appointment for health insurance")
    assert e.state.goal == GOAL_LEAD


def test_interest_shown_earlier_brings_the_offer_on_the_next_answer():
    e, _ = insurance("te-IN")
    say(e, "నేను హెల్త్ ఇన్సూరెన్స్ తీసుకుందాం అనుకుంటున్నాను")
    assert e.state.interest_shown
    e.note_spoken("మా దగ్గర Silver, Gold ప్లాన్స్ ఉన్నాయి.")
    say(e, "సిల్వర్ గురించి చెప్తారా?")
    assert e.decision.offer_after


def test_a_bare_no_after_take_my_details_does_not_cancel_the_callback():
    """The insurance call: a person asked for, then "నా డీటెయిల్స్ తీసుకోండి" - then "లేదండి"."""
    e, tools = insurance("te-IN")
    say(e, "రియర్ పర్సన్ కనెక్టివిటీ ఇస్తా అన్నారు.")
    say(e, "గోల్డ్ లైఫ్ ఇన్సూరెన్స్ గురించి తెలుసుకోవాలి కాబట్టి. దాని నుంచి కాల్ అంటే నా డీటెయిల్స్ తీసుకోండి.")
    assert e.state.awaiting == "customer_name"
    say(e, "లేదండి.")
    assert e.state.goal == GOAL_LEAD and e.state.active, "the callback they asked for is still being taken"
    say(e, "సాత్విక్")
    say(e, "82477 21404")
    assert recorded(tools)


def test_a_bare_no_to_a_person_hand_over_still_declines_it():
    e, tools = insurance()
    say(e, "can I talk to a real person")
    assert e.state.goal == GOAL_LEAD
    say(e, "no")
    assert not e.state.active and not recorded(tools)
