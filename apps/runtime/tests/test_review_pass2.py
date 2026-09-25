"""Regressions for the second adversarial review of 2026-09-25 (26 findings, all reproduced).

The same rules as before, found broken in new places: a goodbye, a hesitation or a refusal is never
consent; a caller who asks to be called - or asks to stop being called - is taken at their word; a
question the caller never heard is asked again whole; the name is the caller's, never the topic.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tests.test_callbacks import recorded
from tests.test_engine import FakeTools, make_engine, say
from voiceops_runtime.conversation import caller_requests as RQ
from voiceops_runtime.conversation import phrases as P
from voiceops_runtime.conversation import promises as PR
from voiceops_runtime.conversation import slots as S
from voiceops_runtime.conversation.engine import INTENT_BYE, INTENT_LEAD, INTENT_REPEAT, classify_intent
from voiceops_runtime.conversation.goals import GOAL_BOOK, GOAL_LEAD, Workflow
from voiceops_runtime.conversation.loanwords import to_english

PROFILE = "SecureShield Insurance. Health, motor, travel and term life insurance."


def insurance(language: str = "en-IN"):
    tools = FakeTools()
    wf = Workflow(services=["health insurance", "motor insurance"], profile=PROFILE, next_step="callback")
    return make_engine(language, tools=tools, workflow=wf), tools


def offered(e) -> None:
    line = e.follow_up_line("no_info", post_hoc=True)
    assert line and e.state.awaiting == "offer_message"
    e.note_spoken(line, from_model=False)


def asks_name(language: str, line: str) -> bool:
    return any(v in line for v in P.variants(language, "ask_customer_name"))


# ---- a goodbye at any offer, the "before you go" ones included ----------------------------------

def _interest_goodbye_offer(language):
    e, tools = insurance(language)
    say(e, "I want to know more about the gold plan")
    e.note_spoken("The gold plan covers hospitalisation up to 10 lakh.")
    say(e, "bye")
    assert e.state.awaiting == "offer_message" and e.state.bye_offer_need
    return e, tools


def _promise_goodbye_offer(language):
    e, tools = insurance(language)
    say(e, "What does the gold plan cover?")
    e.note_spoken("Our team will call you back with the details.")
    say(e, "bye")
    assert e.state.awaiting == "offer_message" and e.state.bye_offer_need
    return e, tools


def _unfinished_booking_offer(language):
    tools = FakeTools()
    e = make_engine(language, tools=tools)
    say(e, "book a root canal, my number is 9848012345")
    say(e, "bye")
    assert e.state.awaiting == "offer_message" and e.state.bye_offer_need
    return e, tools


@pytest.mark.parametrize("setup", [_interest_goodbye_offer, _promise_goodbye_offer, _unfinished_booking_offer])
@pytest.mark.parametrize("language, bye", [("en-IN", "okay bye"), ("hi-IN", "ठीक है, अलविदा"),
                                           ("te-IN", "సరే, బై")])
def test_okay_bye_at_a_goodbye_offer_closes_and_takes_nothing(setup, language, bye):
    e, tools = setup(language)
    say(e, bye)
    assert e.state.closed and e.state.goal != GOAL_LEAD and not recorded(tools)
    assert e.outcome() != "callback_not_taken"


@pytest.mark.parametrize("setup", [_interest_goodbye_offer, _promise_goodbye_offer])
def test_yes_please_at_a_goodbye_offer_still_takes_the_callback(setup):
    e, _ = setup("en-IN")
    say(e, "yes please")
    assert e.state.goal == GOAL_LEAD and e.state.awaiting == "customer_name"


def test_okay_bye_to_a_booking_offer_is_a_goodbye_too():
    e = make_engine("en-IN", tools=FakeTools())
    say(e, "root canal")
    assert e.state.awaiting == "offer_booking"
    say(e, "okay bye")
    assert e.state.closed and e.state.goal != GOAL_BOOK


# ---- a read-back cut off is read again whole, and stays owed --------------------------------------

def _cut_off_confirmation(language="en-IN"):
    tools = FakeTools()
    e = make_engine(language, tools=tools)
    say(e, "book a root canal tomorrow at 5 pm, I'm Ravi, 9848012345")
    assert e.state.awaiting == "confirm_details"
    full = e.state.last_spoken
    e.note_heard(full[:10], interrupted=True)
    assert e.state.awaiting is None
    return e, tools


def test_a_cut_off_read_back_is_read_again_with_its_details():
    e, tools = _cut_off_confirmation()
    line = say(e, "okay")
    assert P.speak_time("17:00", "en-IN") in line and e.state.awaiting == "confirm_details"
    say(e, "yes")
    assert any(n == "book_appointment" for n, _ in tools.calls)


def test_a_question_after_a_cut_off_read_back_comes_back_to_it():
    e, tools = _cut_off_confirmation()
    line = say(e, "how much does a root canal cost?")
    pending = line + " " + (e.decision.resume_question or "")
    assert P.speak_time("17:00", "en-IN") in pending and e.state.awaiting == "confirm_details"
    say(e, "yes")
    assert any(n == "book_appointment" for n, _ in tools.calls)


# ---- a model question is a booking offer only when it offers a booking ----------------------------

@pytest.mark.parametrize("language, question, reply, yes", [
    ("en-IN", "Is there parking?",
     "Yes, there is free parking, and you can walk in without an appointment. Anything else?", "yes"),
    ("hi-IN", "पार्किंग है क्या?", "हाँ, फ्री पार्किंग है, बिना अपॉइंटमेंट भी आ सकते हैं। और कुछ?", "हाँ जी"),
    ("te-IN", "పార్కింగ్ ఉందా?", "అవును, ఫ్రీ పార్కింగ్ ఉంది, అపాయింట్‌మెంట్ లేకుండా కూడా రావచ్చు. ఇంకేమైనా?", "అవును"),
    ("en-IN", "What is the cancellation policy for an appointment?", "It is free up to a day before. "
     "Do you have dental insurance with you?", "yes"),
])
def test_an_unrelated_model_question_is_not_a_booking_offer(language, question, reply, yes):
    e = make_engine(language, tools=FakeTools())
    say(e, question)
    e.note_spoken(reply)
    assert e.state.awaiting != "offer_booking"
    say(e, yes)
    assert e.state.goal != GOAL_BOOK


def test_the_models_own_booking_offer_still_books():
    e = make_engine("en-IN", tools=FakeTools())
    e._last_text = "Do you do root canals?"          # the model answered this turn
    e.note_spoken("Yes, we do root canal treatment. Shall I book it for you?")
    assert e.state.awaiting == "offer_booking"
    say(e, "yes")
    assert e.state.goal == GOAL_BOOK


# ---- hesitating, waiting or "not today" is not a yes ----------------------------------------------

@pytest.mark.parametrize("language, reply", [
    ("en-IN", "not sure"), ("en-IN", "I'm not sure"), ("en-IN", "not so sure"), ("en-IN", "please wait"),
    ("en-IN", "one minute please"), ("te-IN", "ఒక్క నిమిషం please"), ("te-IN", "టైం కావాలి"),
    ("te-IN", "ఆలోచించాలి, టైం కావాలి"),
])
def test_hesitating_at_a_callback_offer_is_not_consent(language, reply):
    e, tools = insurance(language)
    say(e, "What does the gold plan cover?")
    offered(e)
    say(e, reply)
    assert e.state.goal != GOAL_LEAD and not recorded(tools)


@pytest.mark.parametrize("language, reply", [("en-IN", "no, not today"), ("hi-IN", "नहीं, आज नहीं"),
                                             ("te-IN", "వద్దు, ఈరోజు కాదు"), ("en-IN", "not tomorrow, no")])
def test_no_not_today_to_a_booking_offer_starts_nothing(language, reply):
    e = make_engine(language, tools=FakeTools())
    say(e, "root canal")
    assert e.state.awaiting == "offer_booking"
    say(e, reply)
    assert e.state.goal != GOAL_BOOK and "date" not in e.state.slots


def test_not_sure_to_a_read_back_books_nothing():
    tools = FakeTools()
    e = make_engine("en-IN", tools=tools)
    say(e, "book a root canal tomorrow at 5 pm, I'm Ravi, 9848012345")
    say(e, "I'm not sure")
    assert not any(n == "book_appointment" for n, _ in tools.calls)


@pytest.mark.parametrize("text", ["not sure", "I'm not sure", "టైం కావాలి", "please wait", "एक मिनट रुकिए"])
def test_undecided_is_neither_yes_nor_no(text):
    assert S.extract_yes_no(text) is None


@pytest.mark.parametrize("text", ["sure", "yes sure", "కావాలి", "అవును కావాలి"])
def test_sure_and_want_are_still_yes(text):
    hit = S.extract_yes_no(text)
    assert hit is not None and hit.value == "yes"


# ---- refusals are honoured the first time ----------------------------------------------------------

def test_i_dont_want_the_callback_anymore_cancels_it():
    e, tools = insurance()
    say(e, "please call me back about the gold plan")
    assert e.state.goal == GOAL_LEAD
    say(e, "no, I don't want the callback anymore")
    assert not e.state.active and e.state.awaiting == "anything_else" and not recorded(tools)


@pytest.mark.parametrize("language, no", [("en-IN", "no thanks"), ("hi-IN", "नहीं, रहने दीजिए"),
                                          ("te-IN", "వద్దు అండి")])
def test_no_thanks_to_the_models_own_request_for_details_cancels_it(language, no):
    e, tools = insurance(language)
    say(e, "What does the gold plan cover?")
    e.note_spoken("I don't have the full details. Please share your name and number.")
    assert e.state.goal == GOAL_LEAD
    say(e, no)
    assert not e.state.active and not recorded(tools)


def test_after_dont_call_me_there_is_no_goodbye_offer():
    e, _ = insurance()
    say(e, "I want to buy the gold plan, please call me back")
    say(e, "actually don't call me")
    line = say(e, "no")
    assert e.state.closed and "call" not in line.lower().replace("calling", "")


def test_cancel_the_callback_is_not_cancelling_an_appointment():
    e, tools = insurance()
    say(e, "please call me back about the gold plan")
    say(e, "no, cancel the callback")
    assert not e.state.active and e.state.goal != "cancel_appointment" and not recorded(tools)


# ---- "call me again" is a request, "say it again" is a repeat ---------------------------------------

@pytest.mark.parametrize("text", ["నాకు మళ్ళీ కాల్ చేయండి", "మళ్ళీ కాల్ చేయండి", "మళ్ళీ ఫోన్ చేయండి",
                                  "ఇంకోసారి కాల్ చేయండి", "मुझे फिर से कॉल कीजिए", "मुझे दोबारा कॉल कर दीजिए",
                                  "phir se call karo", "please call me again"])
def test_call_me_again_is_a_callback_request(text):
    assert classify_intent(text)[0] == INTENT_LEAD


@pytest.mark.parametrize("text", ["మళ్ళీ చెప్పండి", "फिर से बोलिए", "can you repeat my number"])
def test_say_it_again_is_still_a_repeat(text):
    assert classify_intent(text)[0] == INTENT_REPEAT


# ---- a buyer is never left without a way forward ---------------------------------------------------

@pytest.mark.parametrize("language, buy", [("en-IN", "I want to buy the gold plan"),
                                           ("te-IN", "నేను గోల్డ్ ప్లాన్ కొనాలనుకుంటున్నాను")])
def test_wanting_to_buy_after_offers_passed_over_starts_the_callback(language, buy):
    e, tools = insurance(language)
    for question in ("What is the claim settlement ratio?", "What about the waiting period?"):
        say(e, question)
        e.note_spoken("I don't have that detail with me right now. " + e.model_follow_up(
            "I don't have that detail with me right now."))
    assert e.state.offers_made == 2
    line = say(e, buy)
    assert e.state.goal == GOAL_LEAD and asks_name(language, line)
    assert "customer_name" not in e.state.slots, "the purchase sentence is not the caller's name"


# ---- the name is the caller's ----------------------------------------------------------------------

@pytest.mark.parametrize("language, line", [
    ("hi-IN", "सर मेरी डिटेल्स ले लीजिए"), ("hi-IN", "मैडम मेरा नंबर ले लीजिए"), ("hi-IN", "तो मेरा नंबर ले लीजिए"),
    ("te-IN", "సార్, నా నంబర్ తీసుకోండి"), ("te-IN", "మేడం నా డీటెయిల్స్ తీసుకోండి"), ("te-IN", "అన్నా నా నంబర్ తీసుకో"),
    ("en-IN", "Gold plan, take my details"), ("te-IN", "హెల్త్ ఇన్సూరెన్స్ గురించి, నా డీటెయిల్స్ తీసుకోండి"),
    ("hi-IN", "हेल्थ इंश्योरेंस, मेरी डिटेल्स ले लीजिए"),
])
def test_an_honorific_or_a_topic_before_take_my_details_is_not_the_name(language, line):
    e, _ = insurance(language)
    say(e, "please call me back about the gold plan" if language == "en-IN" else "నాకు కాల్ బ్యాక్ కావాలి"
        if language == "te-IN" else "मुझे कॉल बैक चाहिए")
    if e.state.awaiting == "need":
        say(e, "gold plan")
    assert e.state.awaiting == "customer_name"
    say(e, line)
    assert "customer_name" not in e.state.slots and e.state.awaiting == "customer_name"


@pytest.mark.parametrize("language, buy, name", [
    ("te-IN", "నేను గోల్డ్ ప్లాన్ కొనాలనుకుంటున్నాను", "సాత్విక్"),
    ("hi-IN", "मैं गोल्ड प्लान लेना चाहता हूँ", "रवि"),
])
def test_a_purchase_sentence_is_never_saved_as_the_name(language, buy, name):
    e, tools = insurance(language)
    say(e, buy)
    say(e, name)
    say(e, "98480 12345")
    saved = recorded(tools)
    assert saved and saved[0]["caller_name"] == name


# ---- "stop calling me" ----------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "मुझे कॉल करना बंद करो", "మీ వాళ్ళు నాకు కాల్ చేయడం ఆపండి", "आपके लोग मुझे बार बार कॉल करते हैं, बंद करो",
    "మీ వాళ్ళని నాకు కాల్ చేయొద్దని చెప్పండి", "నా నంబర్ తీసుకోకండి", "Please stop asking your team to contact me",
    "मुझे दोबारा कॉल न करें",
])
def test_stop_calling_me_is_a_refusal(text):
    assert classify_intent(text)[0] != INTENT_LEAD and RQ.refuses_contact(text)


def test_stop_calling_me_is_not_answered_with_a_name_question():
    e, _ = insurance("hi-IN")
    line = say(e, "मुझे कॉल करना बंद करो")
    assert not asks_name("hi-IN", line) and not e.state.contact_requested
    assert e.outcome() == "handled"


# ---- requests with a past callback in them --------------------------------------------------------

@pytest.mark.parametrize("language, text", [
    ("en-IN", "I didn't get a call back last time so please call me back"),
    ("hi-IN", "पिछली बार कॉल बैक नहीं आया, इस बार कॉल कर दीजिए"),
    ("hi-IN", "कॉल कर दीजिए नहीं तो मैं किसी और से ले लूंगा"),
    ("en-IN", "I never got a call back from your team please call me"),
])
def test_a_request_that_mentions_a_missed_callback_is_taken(language, text):
    assert classify_intent(text)[0] == INTENT_LEAD and not RQ.refuses_contact(text)
    e, _ = insurance(language)
    say(e, "What does the gold plan cover?")
    offered(e)
    say(e, text)
    assert e.state.goal == GOAL_LEAD and e.state.awaiting == "customer_name"


# ---- when to call is a yes --------------------------------------------------------------------------

@pytest.mark.parametrize("language, when", [
    ("en-IN", "Later in the evening is better"), ("en-IN", "After 6 pm is better"),
    ("te-IN", "సాయంత్రం ఆరు తర్వాత"), ("hi-IN", "शाम छह बजे के बाद में"),
])
def test_a_preferred_time_at_the_offer_takes_the_callback(language, when):
    e, _ = insurance(language)
    say(e, "What does the gold plan cover?")
    offered(e)
    say(e, when)
    assert e.state.goal == GOAL_LEAD and e.state.awaiting == "customer_name"
    assert when in e.state.slots.get("need", "")


@pytest.mark.parametrize("language, later", [("en-IN", "maybe later"), ("te-IN", "తర్వాత చూద్దాం")])
def test_maybe_later_still_declines(language, later):
    e, _ = insurance(language)
    say(e, "What does the gold plan cover?")
    offered(e)
    say(e, later)
    assert e.state.goal != GOAL_LEAD


# ---- the model's promises and offers, in more words --------------------------------------------------

@pytest.mark.parametrize("text, kind", [
    ("You will be contacted by our claims team shortly.", "promise"),
    ("I'll make sure someone calls you back today.", "promise"),
    ("Our team will reach you shortly.", "promise"),
    ("Our team will give you a call.", "promise"),
    ("మా క్లెయిమ్స్ టీమ్ మిమ్మల్ని త్వరలో సంప్రదిస్తుంది.", "promise"),
    ("हमारी क्लेम टीम जल्द ही आपसे बात करेगी।", "promise"),
    ("Would you like a call from our advisor?", "offer"),
    ("మా టీమ్ మీకు కాల్ చేయాలా?", "offer"),
    ("क्या हमारी टीम आपको कॉल करे?", "offer"),
    ("Shall I pass your details to our team?", "offer"),
    ("మీ వివరాలు టీమ్ కి పంపనా?", "offer"),
    ("Could you share your details like age and family size?", None),
    ("The gold plan will give you cover of 10 lakh.", None),
    ("you can call us", None),
    ("our call centre is open 24 hours", None),
    ("దయచేసి మీ వివరాలు చెప్పగలరా?", "asks_contact"),
])
def test_promises_and_offers_in_more_words(text, kind):
    assert PR.classify(text) == kind


def test_a_model_promise_in_new_words_brings_the_offer_and_is_owed():
    e, _ = insurance()
    say(e, "My claim is still pending")
    reply = "You will be contacted by our claims team shortly."
    follow = e.model_follow_up(reply)
    assert follow == P.phrase("en-IN", "offer_callback")
    e.note_spoken(reply + " " + follow)
    assert e.outcome() == "callback_not_taken", "hanging up here leaves the promise unkept"
    line = say(e, "No, that's all")
    # Turned down after the model promised: the caller is told plainly that nobody will call.
    assert any(v in line for v in P.variants("en-IN", "callback_declined"))
    assert e.outcome() == "handled"


def test_okay_to_the_models_pass_your_details_offer_asks_the_name():
    e, _ = insurance()
    say(e, "What does the gold plan cover?")
    e.note_spoken("The Gold plan covers hospitalisation up to 10 lakh. Shall I pass your details to our team?")
    assert e.state.awaiting == "offer_message"
    line = say(e, "Okay")
    assert e.state.goal == GOAL_LEAD and asks_name("en-IN", line)


# ---- buy is not bye ----------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["నాకు హెల్త్ పాలసీ బై చేయాలి", "मुझे हेल्थ पॉलिसी बाय करनी है", "బై వన్ గెట్ వన్"])
def test_buy_in_script_is_not_goodbye(text):
    assert "bye" not in to_english(text) and classify_intent(text)[0] != INTENT_BYE


@pytest.mark.parametrize("text", ["థాంక్యూ బై", "चलो बाय"])
def test_bye_in_script_is_still_goodbye(text):
    assert classify_intent(text)[0] == INTENT_BYE


def test_a_telugu_buyer_is_not_hung_up_on():
    e, _ = insurance("te-IN")
    say(e, "నాకు హెల్త్ పాలసీ బై చేయాలి")
    assert not e.state.closed


# ---- merges: the model's own question survives a restore ----------------------------------------------

def test_a_restored_turn_remembers_the_models_question():
    e, _ = insurance()
    e.note_spoken("We have metal braces and clear aligners. Would you like to hear the prices?")
    snap = e.snapshot()
    say(e, "ok")
    assert e.decision.kind == "llm"
    e.note_spoken("Metal braces cost 35,000 to 60,000 rupees.")
    e.restore(snap)
    say(e, "ok")
    assert e.decision.kind == "llm"


def test_today_is_fixed_for_these_tests():
    assert isinstance(make_engine("en-IN").today, dt.date)


@pytest.mark.parametrize("language, yes", [("te-IN", "ఆ చేసేయండి అండి."), ("te-IN", "యా చేసేయండి"), ("hi-IN", "हाँ ज़रूर")])
def test_do_it_with_fillers_still_accepts_a_booking_offer(language, yes):
    e = make_engine(language, tools=FakeTools())
    say(e, "root canal")
    assert e.state.awaiting == "offer_booking"
    say(e, yes)
    assert e.state.goal == GOAL_BOOK


def test_never_more_than_two_callback_offers_with_the_goodbye_one():
    e, _ = insurance()
    say(e, "Tell me about family health insurance")
    for question in ("What is the claim ratio?", "What about the waiting period?"):
        say(e, question)
        e.note_spoken("I don't have that detail. " + e.model_follow_up("I don't have that detail."))
    assert e.state.offers_made == 2
    say(e, "And the no claim bonus?")          # passed over, not declined
    say(e, "bye")
    assert e.state.closed, "no third offer at goodbye"
