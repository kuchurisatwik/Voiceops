"""The three calls of 2026-09-25 (21fd9a, 45747a, aa4ac3), fixed as general rules for every business.

Each test names the shape of the failure, not the demo it was found in: a caller asking why their
number is wanted, a caller saying they already said it, a number read back that nothing waited for,
a lead job nobody asked for and nobody could decline, a "what?" inside a question, a word inside
another word, a name made of a verb phrase, a finished sentence waited on for 1.4 s.
"""
from __future__ import annotations

import asyncio
import datetime as dt

import pytest

from voiceops_runtime.conversation import phrases as P
from voiceops_runtime.conversation import slots as S
from voiceops_runtime.conversation.engine import (
    INTENT_FAQ,
    INTENT_HUMAN,
    INTENT_LEAD,
    INTENT_REPEAT,
    ConversationEngine,
    classify_intent,
)
from voiceops_runtime.conversation.goals import workflow_from_config
from voiceops_runtime.turn_detector import RuleTurnDetector

TODAY = dt.date(2026, 9, 25)

CAPTURE_LEAD = {
    "name": "capture_lead",
    "intents": ["interested in", "enquiry", "enquire", "price list", "quotation", "जानकारी चाहिए", "पूछताछ",
                "వివరాలు కావాలి", "ఎంక్వైరీ"],
    "confirm_before_action": False,
    "slots": [
        {"name": "interest", "type": "text",
         "question": {"en-IN": "What are you interested in?", "hi-IN": "आपको किस चीज़ में दिलचस्पी है?",
                      "te-IN": "మీకు దేని గురించి ఆసక్తి ఉంది?"}},
        {"name": "customer_name", "type": "name"},
        {"name": "phone", "type": "phone"},
    ],
    "action": {"tool": "create_lead",
               "args": {"name": "{customer_name}", "phone": "{phone}", "interest": "{interest}"}},
    "success": {"en-IN": "Thank you {customer_name}. Someone from the team will call you on {phone} shortly.",
                "hi-IN": "धन्यवाद {customer_name}। टीम से कोई आपको {phone} पर जल्द कॉल करेगा।",
                "te-IN": "ధన్యవాదాలు {customer_name}. టీమ్ నుంచి ఎవరైనా త్వరలో {phone}కి కాల్ చేస్తారు."},
}
CONSULTANCY = {
    "goal": "capture_lead",
    "profile": "An overseas education consultancy: university and course selection, SOPs, visa preparation.",
    "services": ["university selection", "visa preparation", "IELTS coaching"],
    "next_step": "callback",
    "goals": [CAPTURE_LEAD],
}


class Tools:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def __call__(self, name, args):
        self.calls.append((name, dict(args)))
        return {"status": "succeeded", "output": {"ok": True, "reference": "L1"}}

    def named(self, tool: str) -> list[dict]:
        return [a for n, a in self.calls if n == tool]


def consultancy(language: str = "en-IN"):
    tools = Tools()
    e = ConversationEngine(workflow_from_config(CONSULTANCY), language=language, today=TODAY, run_tool=tools,
                           search=None, ack_after_ms=50)
    return e, tools


def say(e, text: str) -> str:
    async def run():
        return " ".join([piece async for piece in e.turn(text)])
    return P.undecorate(asyncio.run(run()))


def a_saved_lead(language: str = "en-IN"):
    e, tools = consultancy(language)
    say(e, "I am interested in data science")
    say(e, "Ravi Kumar")
    say(e, "9848012345")
    assert tools.named("create_lead") and e.state.completed and e.state.callback_saved
    return e, tools


def variants(language: str, key: str) -> list[str]:
    return [P.undecorate(v) for v in P.variants(language, key)]


# ---- words are words ------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "I need a sofa and a coffee table", "my son needs a costume for the play",
    "after my discharge I need a follow-up", "I want to give some feedback",
])
def test_an_english_keyword_inside_another_word_is_not_a_question(text):
    assert classify_intent(text)[0] != INTENT_FAQ


@pytest.mark.parametrize("text", [
    "Do you have humanities courses?", "Is your staff experienced with visa interviews?",
    "Are you a tour operator?", "What is the fee for a human resources MBA?",
])
def test_a_person_noun_without_a_request_is_not_a_request_for_a_person(text):
    assert classify_intent(text)[0] != INTENT_HUMAN


@pytest.mark.parametrize("text", [
    "Can I talk to a human?", "Connect me to a representative", "Human please",
    "Can you transfer the call to humans", "I want to speak to your staff",
])
def test_asking_for_a_person_still_is(text):
    assert classify_intent(text)[0] == INTENT_HUMAN


@pytest.mark.parametrize("text", [
    "Four number for what?", "I mean you are asking about IELTS mark sheet or what?",
    "2025 స్టార్టింగ్లో చెప్పానా మళ్ళీ ఎందుకు అడుగుతున్నారు?", "मैंने पहले ही बताया था, फिर से क्यों पूछ रहे हो?",
    "I already told you that, why are you asking again?",
])
def test_a_question_or_a_complaint_with_what_or_again_is_not_say_that_again(text):
    assert classify_intent(text)[0] != INTENT_REPEAT


@pytest.mark.parametrize("text", ["What?", "Sorry?", "sorry, what?", "మళ్ళీ చెప్పండి", "మళ్ళీ", "फिर से बोलिए",
                                  "Can you repeat that?"])
def test_asking_to_hear_it_again_still_is(text):
    assert classify_intent(text)[0] == INTENT_REPEAT


def test_stating_an_interest_is_not_asking_to_be_called():
    assert classify_intent("I'm interested in braces")[0] != INTENT_LEAD


@pytest.mark.parametrize("text", ["నేను ఇంకా టోఫెల్ ఎగ్జామ్స్ ఎప్పుడు ప్రిపేర్ కాలేను.", "అంటే ఎప్పుడు అటెండ్ చేయలేను."])
def test_telugu_never_is_not_a_when_question(text):
    assert classify_intent(text)[0] != INTENT_FAQ


def test_telugu_when_is_still_a_question():
    assert classify_intent("మీరు ఎప్పుడు తెరుస్తారు")[0] == INTENT_FAQ


# ---- names -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["I am choosing universities", "this is urgent", "I'm shortlisting colleges",
                                  "మీ క్లినిక్ పేరు చెప్పగలరా?"])
def test_a_self_description_is_not_a_name_the_engine_keeps_unasked(text):
    hit = S.extract_all(text, today=TODAY).get("customer_name")
    assert hit is None or hit.confidence < 0.7


@pytest.mark.parametrize("text", ["My name is Ravi", "I am Ravi", "this is Priya", "నా పేరు రవి", "मेरा नाम रवि है"])
def test_a_stated_name_is_kept(text):
    hit = S.extract_all(text, today=TODAY).get("customer_name")
    assert hit is not None and hit.confidence >= 0.8


def test_a_lower_case_name_counts_when_it_was_asked_for():
    hit = S.extract_all("i am ravi", today=TODAY, expecting="customer_name").get("customer_name")
    assert hit is not None and hit.value.lower() == "ravi" and hit.confidence >= 0.5


def test_a_verb_phrase_is_never_thanked_as_the_callers_name():
    e, tools = consultancy()
    say(e, "I am interested in data science")
    say(e, "I am choosing universities")
    assert "customer_name" not in e.state.slots or "Choosing" not in e.state.slots["customer_name"]


# ---- a job the caller did not ask for by name --------------------------------------------------------------

@pytest.mark.parametrize("language, text, topic", [
    ("en-IN", "I am interested in data science", "data science"),
    ("te-IN", "హెల్త్ ఇన్సూరెన్స్ వివరాలు కావాలి", "హెల్త్ ఇన్సూరెన్స్"),
    ("hi-IN", "हेल्थ इंश्योरेंस की जानकारी चाहिए", "हेल्थ इंश्योरेंस"),
])
def test_a_lead_job_says_what_it_is_for_and_never_asks_the_interest_again(language, text, topic):
    e, _ = consultancy(language)
    line = say(e, text)
    assert e.state.slots.get("interest") == topic
    intro = P.undecorate(P.phrase(language, "intro_callback_topic", topic=topic))
    assert line.startswith(intro)
    assert not line.startswith(tuple(variants(language, "ask_phone_plain")))


@pytest.mark.parametrize("language, no", [("en-IN", "No, thank you."), ("en-IN", "no"),
                                          ("te-IN", "వద్దు అండి"), ("hi-IN", "नहीं चाहिए")])
def test_a_lead_job_the_caller_never_asked_for_can_be_declined(language, no):
    e, tools = consultancy(language)
    say(e, {"en-IN": "I am interested in data science", "te-IN": "హెల్త్ ఇన్సూరెన్స్ వివరాలు కావాలి",
            "hi-IN": "हेल्थ इंश्योरेंस की जानकारी चाहिए"}[language])
    line = say(e, no)
    assert line in variants(language, "callback_declined")
    assert not tools.calls and not e.state.active


def test_leaving_a_lead_job_is_not_told_nothing_was_booked():
    e, _ = consultancy()
    say(e, "I am interested in data science")
    line = say(e, "okay bye")
    assert e.state.closed
    assert line not in variants("en-IN", "bye_incomplete")


def test_the_first_question_for_a_number_does_not_start_with_and():
    e, _ = consultancy()
    e.preload_customer(name="Ravi")                   # a repeat caller: the number is the first question
    line = say(e, "I am interested in data science")
    assert P.undecorate(P.phrase("en-IN", "ask_phone_first")) in line
    assert not any(v in line for v in variants("en-IN", "ask_phone_plain"))


# ---- why do you need my number? ------------------------------------------------------------------------------

@pytest.mark.parametrize("language, why", [
    ("en-IN", "Why do you need my number?"), ("en-IN", "You need my number for what?"),
    ("te-IN", "నా నంబర్ ఎందుకు?"), ("hi-IN", "मेरा नंबर किस लिए चाहिए?"),
])
def test_why_the_number_is_wanted_is_answered_and_the_question_asked_again(language, why):
    e, tools = consultancy(language)
    say(e, {"en-IN": "I am interested in data science", "te-IN": "హెల్త్ ఇన్సూరెన్స్ వివరాలు కావాలి",
            "hi-IN": "हेल्थ इंश्योरेंस की जानकारी चाहिए"}[language])
    awaiting = e.state.awaiting
    line = say(e, why)
    topic = e.state.slots["interest"]
    assert line.startswith(P.undecorate(P.phrase(language, "why_callback", topic=topic)))
    assert e.state.awaiting == awaiting and not tools.calls
    assert e.outcome() != "human_transfer"


def test_why_after_the_lead_is_saved_says_who_will_call_and_records_nothing_more():
    e, tools = a_saved_lead()
    line = say(e, "For what reason you took my number?")
    assert "98480" in line.replace(" ", "") or "12345" in line.replace(" ", "")
    assert len(tools.calls) == 1


def test_asking_for_a_person_after_a_saved_lead_is_not_a_second_record():
    e, tools = a_saved_lead()
    line = say(e, "Can I talk to a human?")
    assert line.startswith(P.undecorate(P.phrase("en-IN", "callback_already_taken", phone=P.speak_phone("9848012345"))))
    assert [n for n, _ in tools.calls] == ["create_lead"]


# ---- "your number is X, correct?" waits for the answer -------------------------------------------------------

def test_a_no_to_the_number_read_back_asks_for_the_right_one_and_saves_it():
    e, tools = a_saved_lead()
    say(e, "Can you repeat my number?")
    assert e.state.awaiting == "confirm_readback"
    line = say(e, "No")
    assert not e.state.closed and line in variants("en-IN", "ask_right_number")
    say(e, "9876543210")
    taken = tools.named("take_message")
    assert taken and taken[-1]["phone"] == "9876543210" and "Corrected" in taken[-1]["message"]


def test_a_yes_to_the_number_read_back_moves_on():
    e, tools = a_saved_lead()
    say(e, "Can you repeat my number?")
    line = say(e, "yes")
    assert not e.state.closed and len(tools.calls) == 1
    assert line.endswith(tuple(variants("en-IN", "anything_else")))


# ---- "I already told you" -------------------------------------------------------------------------------------

def test_already_told_with_the_answer_takes_it_and_apologises():
    e, _ = consultancy()
    say(e, "I am interested in data science")
    assert e.state.awaiting == "customer_name"
    line = say(e, "I already told you, my name is Ravi")
    assert e.state.slots.get("customer_name") == "Ravi"
    assert line.startswith(P.undecorate(P.phrase("en-IN", "sorry_you_told_me")))


def test_already_told_without_a_task_goes_to_the_model_with_an_apology_directive():
    e, _ = consultancy()
    say(e, "What courses do you help with?")
    say(e, "Why are you asking again? I told you")
    assert e.decision.kind == "llm" and "already told" in (e.decision.directive or "")


# ---- a success line the caller cut off -------------------------------------------------------------------------

def test_a_cut_off_success_line_is_said_again_on_okay():
    e, _ = a_saved_lead()
    full = " ".join(e._reply)
    e.note_heard("Thank you Ravi Kumar.", interrupted=True, said=full)
    line = say(e, "okay")
    assert "98480" in line.replace(" ", "") or "Someone from the team" in line


# ---- the caller keeps talking after the goodbye ------------------------------------------------------------------

def test_a_question_after_the_goodbye_reopens_the_call_and_a_bye_does_not():
    e, _ = consultancy()
    say(e, "okay bye")
    assert e.state.closed
    assert e.reopen("okay bye") is False and e.state.closed
    assert e.reopen("wait, do you help with visa interviews?") is True and not e.state.closed
    say(e, "wait, do you help with visa interviews?")
    assert e.decision.kind != "end" and not e.state.closed


# ---- finished sentences commit fast ------------------------------------------------------------------------------

@pytest.mark.parametrize("text, finished", [
    ("Four number for what?", True), ("No, thank you.", True), ("Thank you", True), ("Where are you?", True),
    ("Yes please", True), ("Ya.", True), ("Is it today or?", True),
    ("కోర్స్ అయితే టాటా సైన్స్ యూనివర్సిటీ ఏం అనుకోలేదు ఇంకా.", True),
    ("I want to", False), ("I want to.", False), ("How much does it", False), ("and.", False),
    ("నేను అనుకుంటున్నానండి లైక్.", False), ("root canal ఇంకా", False), ("నాకు", False), ("मुझे", False),
])
def test_the_turn_detector_commits_finished_sentences_and_waits_for_unfinished_ones(text, finished):
    p = RuleTurnDetector(lambda: None).probability(text)
    assert (p >= 0.5) is finished



# ---- English product names said in Telugu or Hindi script --------------------------------------------------

INSURER = ["health insurance", "motor insurance", "travel insurance", "term life insurance"]
SHOWROOM_AND_SCHOOL = ["Comfort 3-Seater Sofa", "Nordic Queen Bed", "IELTS coaching", "Canada",
                       "university selection", "visa preparation"]


@pytest.mark.parametrize("catalogue, text, entry", [
    (INSURER, "ట్రావెల్ ఇన్సూరెన్స్ గురించి చెప్పండి.", "travel insurance"),
    (INSURER, "ట్రావెల్ లో", "travel insurance"),
    (INSURER, "మోటార్ ఇన్సూరెన్స్ క్లెయిమ్", "motor insurance"),
    (INSURER, "टर्म लाइफ इंश्योरेंस के बारे में", "term life insurance"),
    (SHOWROOM_AND_SCHOOL, "నార్డిక్ బెడ్", "Nordic Queen Bed"),
    (SHOWROOM_AND_SCHOOL, "కెనడా కి వెళ్ళాలి", "Canada"),
    (SHOWROOM_AND_SCHOOL, "యూనివర్సిటీ సెలక్షన్", "university selection"),
    (SHOWROOM_AND_SCHOOL, "ఐఎల్టీఎస్ కోచింగ్", "IELTS coaching"),
])
def test_an_english_product_said_in_telugu_or_hindi_script_is_found(catalogue, text, entry):
    hit = S.extract_all(text, today=TODAY, catalogue=catalogue, language="te-IN").get("service")
    assert hit is not None and hit.value == entry


@pytest.mark.parametrize("catalogue, text", [
    (INSURER, "ఏం ప్లాన్స్ ప్రొవైడ్ చేస్తారు?"), (INSURER, "నాకు ఇన్సూరెన్స్ కావాలి"),
    (INSURER, "మాత్రం చెప్పండి"), (SHOWROOM_AND_SCHOOL, "बड़ा सोफा चाहिए"),
    (SHOWROOM_AND_SCHOOL, "నాకు చాలా బాధగా ఉంది"), (SHOWROOM_AND_SCHOOL, "మా ఇంటికి రండి"),
])
def test_native_words_and_shared_words_name_no_product(catalogue, text):
    assert S.extract_all(text, today=TODAY, catalogue=catalogue, language="te-IN").get("service") is None


def test_thinking_of_a_product_is_answered_then_offered_in_every_script():
    from voiceops_runtime.conversation.goals import Workflow

    for language, text in (("en-IN", "I am thinking of taking health insurance"),
                           ("te-IN", "నేను హెల్త్ ఇన్సూరెన్స్ తీసుకుందాం అనుకుంటున్నాను")):
        wf = Workflow(services=list(INSURER), profile="SecureShield Insurance.", next_step="callback")
        e = ConversationEngine(wf, language=language, today=TODAY, run_tool=Tools(), search=None)
        say(e, text)
        assert e.decision.kind == "llm" and e.decision.offer_after, language


# ---- what is searched for ----------------------------------------------------------------------------------------

def test_the_business_own_product_word_is_not_expanded_as_a_clinic_question():
    from voiceops_runtime.conversation.engine import search_query

    assert "cashless" in search_query("do you accept insurance")
    query = search_query("ట్రావెల్ ఇన్సూరెన్స్ గురించి చెప్పండి.", own_words={"insurance", "travel"},
                         product="travel insurance")
    assert "cashless" not in query and query.endswith("travel insurance")


def test_a_follow_on_question_is_searched_with_the_question_it_follows():
    seen: list[str] = []

    async def search(q):
        seen.append(q)
        return ["Travel insurance covers medical emergencies abroad and trip cancellation."]

    from voiceops_runtime.conversation.goals import Workflow
    wf = Workflow(services=list(INSURER), profile="SecureShield Insurance.", next_step="callback")
    e = ConversationEngine(wf, language="en-IN", today=TODAY, run_tool=Tools(), search=search)
    say(e, "What does your travel cover include?")
    say(e, "what plans?")
    assert "travel" in seen[-1]


def test_the_same_passage_twice_takes_one_slot():
    from voiceops_runtime.conversation import grounding as G

    chunks = ["We assist with university selection.", "We assist   with University selection.",
              "Visa preparation is included."]
    assert G.distinct_passages(chunks, 2) == ["We assist with university selection.", "Visa preparation is included."]


# ---- found by replaying every stored call -------------------------------------------------------------------

def test_the_list_asked_for_again_and_given_again_is_an_answer_not_a_hand_off():
    from voiceops_runtime.conversation.goals import Workflow

    wf = Workflow(services=["general dentistry", "dental cleanings", "root canals"], profile="Apex Dental.",
                  next_step="book")
    e = ConversationEngine(wf, language="en-IN", today=TODAY, run_tool=Tools(), search=None)
    say(e, "What services do you have?")
    say(e, "What services do you have?")
    assert e.decision.kind == "llm"
    follow = e.model_follow_up("We offer general dentistry, dental cleanings and root canals.")
    assert "Someone from our team" not in follow


@pytest.mark.parametrize("closer", ["क्या आप कुछ और जानना चाहते हैं?", "Would you like any other information?",
                                    "ఇంకేమైనా వివరాలు కావాలా?"])
def test_anything_else_is_the_closing_question_not_an_offer_of_details(closer):
    from voiceops_runtime.conversation import answer_quality as AQ

    assert not AQ.is_details_offer(closer)


def test_branching_rules_about_another_product_do_not_make_the_caller_choose():
    health = ("The health plans cover hospitalization. A waiting period may apply to certain treatments. "
              "The exact waiting period depends on the policy selected. If the policy is older than two years, "
              "no waiting period applies; if it is newer, a 30-day waiting period applies.")

    async def search(q):
        return [health]

    from voiceops_runtime.conversation.goals import Workflow
    wf = Workflow(services=list(INSURER), profile="SecureShield Insurance.", next_step="callback")
    e = ConversationEngine(wf, language="te-IN", today=TODAY, run_tool=Tools(), search=search)
    say(e, "ట్రావెల్ ఇన్సూరెన్స్ గురించి చెప్పండి")
    assert e.decision.kind == "llm" and not e.decision.conditional
