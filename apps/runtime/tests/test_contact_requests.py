"""A caller who asks to be contacted is contacted: the SecureShield insurance call of 2026-09-25.

The caller said "నా డీటెయిల్స్ తీసుకోండి" (take my details), "మీ వాళ్ళు ... కాంటాక్ట్ అయితే" (your people
can contact me) and "రియర్ పర్సన్ కనెక్టివిటీ" (speech recognition's "real person"). None matched, the
model promised a call back three times, and nothing was recorded. These tests hold the engine to:
recognising those requests (and not ordinary questions that look like them), taking name and number,
telling the team what it was about, and never treating a question or an unheard offer as consent.
"""
from __future__ import annotations

import pytest

from tests.test_callbacks import engine, recorded
from tests.test_engine import FakeTools, make_engine, say
from voiceops_runtime.conversation import caller_requests as RQ
from voiceops_runtime.conversation import phrases as P
from voiceops_runtime.conversation import promises as PR
from voiceops_runtime.conversation.engine import INTENT_HUMAN, INTENT_LEAD, classify_intent
from voiceops_runtime.conversation.goals import GOAL_BOOK, GOAL_LEAD, Workflow

PROFILE = "SecureShield Insurance. Health, motor, travel and term life insurance."


def insurance(language: str, next_step: str = "callback"):
    tools = FakeTools()
    wf = Workflow(services=["health insurance", "motor insurance"], profile=PROFILE, next_step=next_step)
    return make_engine(language, tools=tools, workflow=wf), tools


def asks_name(language: str, line: str) -> bool:
    return any(v in line for v in P.variants(language, "ask_customer_name"))


# ---- 1. the lines from the call -----------------------------------------------------------------

def test_take_my_details_from_the_real_call_takes_name_number_and_records_it():
    e, tools = insurance("te-IN")
    say(e, "గోల్డ్ గురించి చెప్పండి.")
    e.note_spoken("మా Gold Health Plan లో మీకు up to 10 lakh రూపాయల coverage వస్తుంది.")
    line = say(e, "గోల్డ్ లైఫ్ ఇన్సూరెన్స్ గురించి తెలుసుకోవాలి కాబట్టి. దాని నుంచి కాల్ అంటే నా డీటెయిల్స్ తీసుకోండి.")
    assert e.state.goal == GOAL_LEAD and asks_name("te-IN", line)
    say(e, "నా పేరు సాత్విక్")
    say(e, "82477 21404")
    saved = recorded(tools)
    assert saved and saved[0]["phone"] == "8247721404" and saved[0]["caller_name"] == "సాత్విక్"
    assert "గోల్డ్ లైఫ్" in saved[0]["message"], "the team must know it was about Gold life insurance"


def test_your_people_contacting_me_is_a_callback_request():
    e, tools = insurance("te-IN")
    say(e, "గోల్డ్ లైఫ్ ఇన్సూరెన్స్ గురించి తెలుసుకోవాలని చెప్పాను కదా, మీరు చెప్పారు.")
    e.note_spoken("మా దగ్గర Gold Health Plan ఉంది.")
    line = say(e, "అప్పుడు మీ వాళ్ళు తన కాంటాక్ట్ అయితే.")
    assert e.state.goal == GOAL_LEAD and asks_name("te-IN", line)


def test_real_person_in_telugu_script_takes_the_callback_and_the_topic_reaches_the_team():
    e, tools = insurance("te-IN")
    say(e, "గోల్డ్ లైఫ్ ఇన్సూరెన్స్ గురించి తెలుసుకోవాలని చెప్పాను కదా, మీరు చెప్పారు.")
    e.note_spoken("మా దగ్గర Gold Health Plan ఉంది.")
    line = say(e, "రియర్ పర్సన్ కనెక్టివిటీ ఇస్తా అన్నారు.")
    assert e.state.goal == GOAL_LEAD and line.startswith(P.phrase("te-IN", "handover_person"))
    line = say(e, "గోల్డ్ లైఫ్ ఇన్సూరెన్స్ గురించి తెలుసుకోవాలి కాబట్టి. దాని నుంచి కాల్ అంటే నా డీటెయిల్స్ తీసుకోండి.")
    assert asks_name("te-IN", line) and "క్షమించండి" not in line, "a request is not a failed answer"
    say(e, "నా పేరు సాత్విక్")
    say(e, "82477 21404")
    assert "గోల్డ్ లైఫ్" in recorded(tools)[0]["message"]


def test_the_call_that_wanted_a_callback_and_got_none_is_not_reported_handled():
    e, _ = insurance("te-IN")
    say(e, "రియర్ పర్సన్ కనెక్టివిటీ ఇస్తా అన్నారు.")
    say(e, "బాయ్")
    say(e, "బాయ్")
    assert e.outcome() == "callback_not_taken"


# ---- 2. the ways callers ask to be contacted, and look-alikes that are not ---------------------

@pytest.mark.parametrize("text", [
    "నా నంబర్ తీసుకోండి", "నా నెంబర్ నోట్ చేసుకోండి", "నా వివరాలు తీసుకోండి", "మీ వాళ్ళని నాకు కాల్ చేయమనండి",
    "మీ టీమ్ నన్ను కాంటాక్ట్ చేస్తారా", "నన్ను కాంటాక్ట్ చేయండి", "ఎవరైనా నాకు కాల్ చేస్తారా", "నాకు కొటేషన్ కావాలి",
    "యు కెన్ టేక్ మై నెంబర్. టు కాల్ మీ", "ప్లీజ్ కాల్ మీ బ్యాక్", "టేక్ మై డీటెయిల్స్",
    "मेरा नंबर ले लीजिए", "मेरी डिटेल्स ले लीजिए", "कोई मुझसे संपर्क कर ले", "बाद में कॉल कर लेना",
    "मुझे कॉन्टैक्ट कीजिए", "mera number le lo aur call kar dena", "meri details le lijiye", "koi contact kar lena",
    "can someone contact me", "please note my number", "just take my details", "get your advisor to call me",
])
def test_the_ways_callers_ask_to_be_contacted(text):
    assert classify_intent(text)[0] == INTENT_LEAD


@pytest.mark.parametrize("text", [
    "How can someone reach your clinic from the bus stand?", "क्या कोई कॉल चार्ज है?", "koi phone number hai aapka?",
    "I'm calling on behalf of someone else", "ఎవరైనా కాల్ చేస్తే ఫీజు ఉంటుందా?", "what is your contact number",
    "మీ కాంటాక్ట్ నంబర్ ఏంటి", "आपका कॉन्टैक्ट नंबर क्या है", "what are the call charges",
    "please don't call me back", "no need to call me back", "मुझे कॉल मत कीजिए", "కాల్ వద్దు అండి",
    "mujhe call karne ki zaroorat nahi hai", "I'm not interested in any plan",
])
def test_questions_and_refusals_that_look_like_requests_start_no_callback(text):
    assert classify_intent(text)[0] != INTENT_LEAD
    e, _ = engine("en-IN")
    say(e, text)
    # Not taken as the caller asking to be called. (With nothing known about the business, the
    # engine may OFFER its team for a question it cannot answer - an offer, not a request.)
    assert not e.state.callback_asked
    assert e.state.goal != GOAL_LEAD or e.state.handover_pending


@pytest.mark.parametrize("text", [
    "రియర్ పర్సన్ కనెక్టివిటీ ఇస్తా అన్నారు.", "కస్టమర్ కేర్ కి కనెక్ట్ చేయండి", "ఏజెంట్ తో మాట్లాడించండి",
    "కెన్ యు ప్లీజ్ గెట్ మీ ఎ రియల్ పర్సన్", "మీరేమన్నా కాల్ ట్రాన్స్ఫర్ చేయగలుగుతారా మీ టీంకి",
    "कस्टमर केयर से कनेक्ट कर दीजिए", "I want to talk to an agent",
])
def test_asking_for_a_person(text):
    assert classify_intent(text)[0] == INTENT_HUMAN


@pytest.mark.parametrize("text", ["How much is the buffet for a person?", "What is the premium for a person aged 40?"])
def test_a_person_in_a_price_question_is_not_a_person_request(text):
    assert classify_intent(text)[0] != INTENT_HUMAN


# ---- 3. polite Telugu yes/no, and "know" is not "no" ---------------------------------------------

@pytest.mark.parametrize("yes", ["అవునండి", "సరేనండి", "తీసుకోండి"])
def test_polite_yes_to_the_offer_starts_taking_the_message(yes):
    e, _ = insurance("te-IN")
    say(e, "గోల్డ్ ప్లాన్ గురించి చెప్పండి")
    e.note_spoken("ఆ వివరాలు నా దగ్గర లేవు. మీ కోసం ఏదైనా message తీసుకోవాలా?")
    line = say(e, yes)
    assert e.state.goal == GOAL_LEAD and asks_name("te-IN", line)


def test_polite_no_to_the_offer_then_to_anything_else_ends_the_call():
    e, tools = insurance("te-IN")
    say(e, "గోల్డ్ ప్లాన్ గురించి చెప్పండి")
    e.note_spoken("ఆ వివరాలు నా దగ్గర లేవు. మీ కోసం ఏదైనా message తీసుకోవాలా?")
    line = say(e, "లేదండి")
    assert line in P.variants("te-IN", "anything_else") and e.state.awaiting == "anything_else"
    say(e, "లేదండి. నో అండి.")
    assert e.state.closed and not recorded(tools)


def test_i_want_to_know_more_in_telugu_script_is_not_a_no():
    e, _ = insurance("te-IN")
    say(e, "సిల్వర్ ప్లాన్ గురించి చెప్పండి")
    e.note_spoken("మా team మీకు call చేసి పూర్తి వివరాలు చెప్పేలా message తీసుకోమంటారా?")
    say(e, "ఐ వాంట్ టు నో మోర్ అబౌట్ ది సిల్వర్ ప్లాన్")
    assert e.state.awaiting != "anything_else" and e.decision.kind == "llm"


# ---- 4. what the model says is classified; the engine follows through ---------------------------

@pytest.mark.parametrize("promise", [
    "నేను team కి చెప్పి మీకు call back వచ్చేలా message తీసుకుంటాను.",
    "సరే, నేను ఈ వివరాలు మా టీమ్‌కి చెప్పి మీకు కాల్ చేయిస్తాను.",
    "మా team నుంచి త్వరలోనే మీకు call వస్తుంది.",
    "बाकी सभी सोफा मॉडल्स की जानकारी के लिए मैं टीम से चेक करके बताती हूँ।",
    "I will check with the team and take a message for you.",
    "I'll connect you to a team member now.",
])
def test_a_promise_is_recognised(promise):
    assert PR.classify(promise) == "promise"


@pytest.mark.parametrize("sentence", [
    "మీకు ఏ సేవ కావాలో చెబితే, దానికి సంబంధించిన వివరాలు నేను చెబుతాను.",
    "మీకు ఇందులో ఉన్న ఇతర benefits గురించి కూడా వివరాలు చెప్పమంటారా?",
    "కాల్ చేసినందుకు ధన్యవాదాలు.",
    "నేను UrbanNest Furniture కి సంబంధించిన రిసెప్షన్‌లో ఉన్నాను, కాబట్టి నేను నేరుగా కాల్ బదిలీ చేయలేను.",
    "The Silver Health Plan offers individual coverage up to INR 5 lakh.",
])
def test_an_answer_is_not_mistaken_for_a_promise(sentence):
    assert PR.classify(sentence) in (None, "no_info")


def test_a_promise_in_a_reply_is_followed_by_the_engines_offer_which_a_yes_accepts():
    e, _ = insurance("te-IN")
    say(e, "గోల్డ్ లైఫ్ ఇన్సూరెన్స్ గురించి తెలుసుకోవాలి")
    e.note_spoken("నేను team కి చెప్పి మీకు call back వచ్చేలా message తీసుకుంటాను.")
    assert e.state.callback_promised
    line = e.follow_up_line("promise", post_hoc=True)
    assert line == P.phrase("te-IN", "offer_callback") and e.state.awaiting == "offer_message"
    say(e, "అవునండి")
    assert e.state.goal == GOAL_LEAD


@pytest.mark.parametrize("ask, first", [
    # The detail the model named is the one the caller is about to say (review of 2026-09-25).
    ("సరే, నేను మా team తో check చేసి మీకు details చెప్తాను. దయచేసి మీ contact number చెప్తారా?", "phone_number"),
    ("దయచేసి మీ వివరాలు చెప్పగలరా?", "customer_name"),
    ("I can help connect you with a team member right away. What is the best way to reach you?", "customer_name"),
    ("May I have your name, please?", "customer_name"),
])
def test_details_the_model_asks_for_in_other_words_are_collected(ask, first):
    e, _ = insurance("te-IN")
    say(e, "ట్రావెల్ ప్లాన్ గురించి చెప్పండి")
    e.note_spoken(ask)
    assert e.state.goal == GOAL_LEAD and e.state.awaiting == first


def test_a_number_given_to_the_models_number_question_is_kept_and_the_name_asked_next():
    e, tools = insurance("en-IN")
    say(e, "Tell me about the travel plan")
    e.note_spoken("Sure, our team can share the details. What's your contact number?")
    line = say(e, "9848012345")
    assert e.state.slots.get("phone_number") == "9848012345"
    assert e.state.awaiting == "customer_name" and "name" in line.lower()


def test_offers_are_limited_and_never_silence_when_asked_for():
    e, _ = insurance("te-IN")
    say(e, "గోల్డ్ ప్లాన్ గురించి చెప్పండి")
    lines = [e.follow_up_line("no_info") for _ in range(4)]
    assert lines[0] == P.phrase("te-IN", "offer_callback") and all(line.strip() for line in lines)
    assert e.follow_up_line("no_info", post_hoc=True) == "", "after the offers, nothing is appended"


# ---- 5. wanting to know more: answered, then offered once ---------------------------------------

@pytest.mark.parametrize(("language", "text"), [
    ("te-IN", "కొనాలని ఏం?"), ("te-IN", "సిల్వర్ ప్లాన్ డీటెయిల్స్ కావాలి"),
    ("hi-IN", "मुझे गोल्ड प्लान के बारे में और जानना है"), ("en-IN", "I want to know more about the gold plan"),
])
def test_wanting_to_know_more_is_answered_then_offered_a_call(language, text):
    e, _ = insurance(language)
    say(e, text)
    assert e.decision.kind == "llm" and e.decision.llm_task == "faq_answer"
    assert e.decision.offer_after


@pytest.mark.parametrize("text", ["I am not interested", "నాకు కొనాలని లేదు", "मुझे खरीदना नहीं है"])
def test_not_wanting_is_not_interest(text):
    assert not RQ.wants_more(text)


def test_a_clinic_caller_interested_in_a_service_is_offered_a_booking():
    e = make_engine("en-IN", workflow=Workflow(services=["dental implants"], profile="Apex Dental."))
    say(e, "I want to know more about dental implants")
    line = e.follow_up_line("interest", post_hoc=True)
    assert line == P.phrase("en-IN", "offer_booking_plain") and e.state.awaiting == "offer_booking"
    say(e, "yes")
    assert e.state.goal == GOAL_BOOK


# ---- 6. a question at an offer is answered; an unheard offer is not waiting --------------------

@pytest.mark.parametrize(("language", "reply"), [
    ("te-IN", "అవునండి. గోల్డ్ హెల్త్ ప్లాన్ గురించి చెప్పండి."), ("en-IN", "yeah. what does the gold plan cover?"),
    ("hi-IN", "हाँ। गोल्ड प्लान में क्या कवर होता है?"), ("en-IN", "are you open tomorrow?"),
    ("te-IN", "రేపు ఆఫీస్ ఓపెన్ ఉంటుందా?"),
])
def test_a_question_after_the_booking_offer_is_answered_not_booked(language, reply):
    e = make_engine(language)                      # a clinic: the list ends with the booking offer
    say(e, {"en-IN": "what services do you offer?", "te-IN": "మీ సర్వీసెస్ ఏంటి", "hi-IN": "आपकी सर्विसेस क्या हैं?"}[language])
    assert e.state.awaiting == "offer_booking"
    say(e, reply)
    assert e.state.goal != GOAL_BOOK


@pytest.mark.parametrize(("language", "yes"), [("en-IN", "yes"), ("te-IN", "అవునండి"), ("hi-IN", "हाँ जी")])
def test_a_plain_yes_after_the_booking_offer_still_books(language, yes):
    e = make_engine(language)
    say(e, {"en-IN": "what services do you offer?", "te-IN": "మీ సర్వీసెస్ ఏంటి", "hi-IN": "आपकी सर्विसेस क्या हैं?"}[language])
    say(e, yes)
    assert e.state.goal == GOAL_BOOK


def test_yes_book_it_for_tomorrow_books_with_the_date():
    e = make_engine("en-IN")
    say(e, "what services do you offer?")
    say(e, "yes, book it for tomorrow")
    assert e.state.goal == GOAL_BOOK and e.state.slots.get("date")


def test_an_offer_cut_off_before_its_question_is_not_waiting_for_an_answer():
    e = make_engine("te-IN")
    line = say(e, "మీ సర్వీసెస్ ఏంటి")
    assert e.state.awaiting == "offer_booking"
    e.note_heard(line[: line.index(",") + 1], interrupted=True)      # the caller spoke over the list
    say(e, "అవును, గోల్డ్ ప్లాన్ ఎంత")
    assert e.state.goal != GOAL_BOOK


def test_a_name_question_cut_off_is_asked_again_not_answered_by_the_next_words():
    e = make_engine("en-IN")
    say(e, "book a root canal tomorrow at 5 pm")
    assert e.state.awaiting == "customer_name"
    e.note_heard("May I", interrupted=True)
    say(e, "wait what")
    assert "customer_name" not in e.state.slots


def test_an_offer_heard_in_full_is_still_waiting():
    e = make_engine("en-IN")
    line = say(e, "what services do you offer?")
    e.note_heard(line, interrupted=True)
    assert e.state.awaiting == "offer_booking"


# ---- 7. the services list: said once, narrowed, capped --------------------------------------------

def test_the_list_is_said_once_and_a_follow_up_about_it_is_a_question():
    e, _ = insurance("te-IN")
    first = say(e, "యా నేను ఇన్సూరెన్స్ సర్వీసెస్ గురించి చూద్దాం అనుకుంటున్నానండి లైక్.")
    assert first.startswith("మేము")
    say(e, "ఆ. పదివేల పది లక్షల రూపాయల అవరేజ్ వస్తుంది అన్నారు కదా, ఇంకేమేమి వస్తాయి అసలు వీళ్ళలో? ఆ సర్వీస్ ఆ ఇన్సూరెన్స్ లో")
    assert e.decision.kind == "llm" and e.decision.llm_task == "faq_answer"


@pytest.mark.parametrize("text", ["customer service number", "is there a service tax", "నాకు సర్వీస్ బాగాలేదు"])
def test_a_narrowed_service_word_is_not_the_list(text):
    e, _ = insurance("en-IN")
    line = say(e, text)
    assert not line.startswith(P.phrase("en-IN", "services_list", services="")[:8])


def test_at_most_five_services_are_read_out():
    services = [f"service {n}" for n in range(12)]
    e = make_engine("en-IN", workflow=Workflow(services=services))
    line = say(e, "what services do you offer?")
    assert "service 4" in line and "service 5" not in line


def test_what_services_do_you_have_is_the_list_even_with_in_yours():
    """"ఏం సర్వీసెస్ ఉన్నాయి మీ దాంట్లో?" (what services are there at yours?) - "దాంట్లో" is not "in that one"."""
    e = make_engine("te-IN")
    assert say(e, "ఏం సర్వీసెస్ ఉన్నాయి మీ దాంట్లో?").startswith("మేము")


# ---- review of 2026-09-25: what the first version over- and under-matched ------------------------

@pytest.mark.parametrize("text", [
    "ఒక పర్సన్ కి ప్రీమియం ఎంత?", "ఇద్దరు పర్సన్ కి బఫెట్ ఎంత?", "నేను ఇంకో పర్సన్ తో వస్తాను",
    "What is your customer care number?", "कस्टमर केयर का नंबर क्या है?", "customer care kab tak open hai?",
    "నెట్వర్క్ కనెక్టివిటీ సరిగ్గా లేదు, వినిపించట్లేదు", "कनेक्ट करने में दिक्कत हो रही है, आवाज़ कट रही है",
    "एग्जीक्यूटिव हेल्थ चेकअप का प्राइस क्या है?", "agent se policy li thi, renewal kab hai?",
    "హ్యూమన్ పాపిలోమా వైరస్ వ్యాక్సిన్ ఉందా?",
])
def test_price_number_and_network_questions_are_not_person_requests(text):
    assert classify_intent(text)[0] != INTENT_HUMAN


@pytest.mark.parametrize("text", [
    "Are you offering medical insurance?", "Which bus should I take to reach Mehdipatnam branch?",
    "Is the plan covering medicines?", "What time will the delivery reach me?", "Why did you contact me?",
    "Will the courier contact me before delivery?", "నా డీటెయిల్స్ కరెక్ట్ గా ఉన్నాయా?", "मेरी डिटेल्स सही हैं ना?",
    "meri details sahi hai na?", "నా వివరాలు సేఫ్ గా ఉంటాయా?", "I'll call back later.", "मैं बाद में कॉल बैक करूँगा",
    "నేను తర్వాత కాల్ బ్యాక్ చేస్తాను", "The doctor asked me to call back on Monday for the results.",
    "I don't want a call back", "no callback please", "కాల్ బ్యాక్ వద్దు", "నాకు కాల్ బ్యాక్ అక్కర్లేదు",
    "मुझे कॉल बैक नहीं चाहिए", "कॉल बैक मत करना", "please don't take my number",
])
def test_mentions_questions_and_refusals_are_not_callback_requests(text):
    assert classify_intent(text)[0] != INTENT_LEAD


@pytest.mark.parametrize("text", [
    "No need for an appointment, just call me back.", "My contact number is 9848012345, please call me back.",
    "I missed a call from your number, can you call me back?", "अपॉइंटमेंट की ज़रूरत नहीं है, बस मुझे कॉल कर दीजिए",
    "అపాయింట్మెంట్ అవసరం లేదు, నాకు కాల్ చేయండి", "నా కాంటాక్ట్ నంబర్ 9848012345, కాల్ బ్యాక్ చేయండి",
    "I'm not interested in the silver plan but please have your advisor call me about gold.",
    "Have your advisor give me a ring.", "I want someone to phone me.", "Can you arrange a call from your side?",
    "मुझे फोन करके बताइए", "koi mujhe call kar de", "aap mujhe phone kar dijiye", "kal subah call kar lena",
    "నాకు ఒకసారి ఫోన్ చేసి చెప్పండి", "నాకు కాల్ చెయ్యండి", "కెన్ యు కాల్ మీ టుమారో", "గెట్ బ్యాక్ టు మీ",
    "ప్లీజ్ నోట్ మై నెంబర్",
])
def test_requests_with_a_refusal_or_a_number_in_them_are_still_requests(text):
    assert classify_intent(text)[0] == INTENT_LEAD


def test_a_question_about_my_details_during_a_booking_keeps_the_booking():
    e = make_engine("en-IN")
    say(e, "book a root canal tomorrow")
    say(e, "Did you note my number?")
    assert e.state.goal == GOAL_BOOK and e.state.slots.get("service")
    e = make_engine("te-IN")
    say(e, "నాకు రూట్ కెనాల్ అపాయింట్మెంట్ బుక్ చేయాలి")
    say(e, "నా డీటెయిల్స్ కరెక్ట్ గా ఉన్నాయా?")
    assert e.state.goal == GOAL_BOOK


def test_the_team_talk_line_from_a_stored_call_is_a_person_request():
    assert classify_intent("మీ టీంతో మాట్లాడిపిస్తా అన్నారు కదా.")[0] == INTENT_HUMAN


@pytest.mark.parametrize("text", ["ప్లాటినం ప్లాన్ ప్రీమియం ఎంత?", "హెల్త్ ఇన్సూరెన్స్ గురించి కొంచెం చెప్పండి",
                                  "what does the gold plan cover?", "गोल्ड प्लान का प्रीमियम कितना है?",
                                  "ఈ ప్రాసెస్ ఎలా ఉంటుంది"])
def test_questions_about_a_plan_or_the_process_show_interest(text):
    assert RQ.wants_more(text)


@pytest.mark.parametrize("text", ["I want to know more about your office timings", "మీ ఆఫీస్ టైమింగ్స్ గురించి తెలుసుకోవాలి",
                                  "मुझे जानना है कि आपका ऑफिस कहाँ है"])
def test_hours_and_directions_are_not_interest_in_buying(text):
    assert not RQ.wants_more(text)
