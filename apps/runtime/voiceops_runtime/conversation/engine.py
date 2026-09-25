"""Deterministic conversation engine: the receptionist's state machine.

Every caller turn goes through the routing hierarchy below, and the language model is used
only where rules cannot decide (open questions, phrasing a knowledge answer):

1. deterministic reply       greeting, thanks, goodbye, repeat, yes/no, static facts
2. state transition          a slot was captured -> ask for the next missing one
3. tool action               availability, booking, reschedule, cancel, message, transfer
4. intent / slot extraction  (rules here; a small-model fallback is the worker's job)
5. knowledge answer          FAQ intents only, bounded passages, phrased by the model
6. conversational model      whatever is left, with the task state in the prompt

The engine never invents availability, prices or bookings: those come from tools or from the
tenant's configured facts. It asks one question per turn, never re-asks a filled slot, confirms
before every write, bounds retries, and escalates to a person when it is stuck.

``ConversationEngine.turn`` is an async generator so the worker can start speaking (an
acknowledgement, a confirmation) while a tool is still running.
"""
from __future__ import annotations

import asyncio
import copy
import datetime as dt
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field

from voiceops_runtime.conversation import caller_requests as RQ
from voiceops_runtime.conversation import grounding as G
from voiceops_runtime.conversation import phrases as P
from voiceops_runtime.conversation import promises as PR
from voiceops_runtime.conversation import slots as S
from voiceops_runtime.conversation import typed_slots as T
from voiceops_runtime.conversation.goals import GOAL_BOOK, GOAL_CANCEL, GOAL_FAQ, GOAL_LEAD, GOAL_RESCHEDULE, Workflow
from voiceops_runtime.conversation.loanwords import to_english

ToolRunner = Callable[[str, dict], Awaitable[dict]]
KnowledgeSearch = Callable[[str], Awaitable[list[str]]]

# ---- intents ------------------------------------------------------------------
INTENT_BOOK, INTENT_RESCHEDULE, INTENT_CANCEL = "book_appointment", "reschedule_appointment", "cancel_appointment"
INTENT_FAQ, INTENT_HUMAN, INTENT_LEAD = "faq", "human_transfer", "lead_qualification"
INTENT_GREETING, INTENT_THANKS, INTENT_BYE = "greeting", "thanks", "bye"
INTENT_REPEAT, INTENT_UNKNOWN = "repeat", "unknown"
INTENT_ACK = "ack"   # a bare "okay" / "hmm" / "సరే": the caller is listening, not asking

# Lower-cased substrings; native script and romanised forms for Hindi and Telugu.
_KEYWORDS: dict[str, tuple[str, ...]] = {
    INTENT_CANCEL: ("cancel", "रद्द", "radd", "రద్దు", "cancle"),
    INTENT_RESCHEDULE: ("reschedule", "postpone", "prepone", "change my appointment", "change the appointment",
                        "move my appointment", "shift my appointment", "another day", "badal", "बदल", "మార్చ",
                        "marchali", "marchandi", "vere roju", "different time", "change the time", "change the date"),
    INTENT_HUMAN: ("human", "real person", "talk to someone", "speak to someone", "speak with someone",
                   "talk to a person", "speak to a person", "talk to the doctor", "speak to the doctor",
                   "talk to a human", " staff", "receptionist", "operator", "representative", "doctor se baat",
                   "baat karni", "baat karna", "kisi se baat", "इंसान", "किसी से बात", "व्यक्ति से", "manishi",
                   "evaraina", "మనిషి", "మాట్లాడాలి", "డాక్టర్‌తో", "transfer me", "transfer the call",
                   "connect me", "connect to someone", "someone from the team", "team member"),
                   # More ways of asking for a person, with their vetoes: caller_requests.asks_for_person.
    INTENT_BOOK: (" book", "appointment", "appoint", " slot", "schedule", " visit", "consultation", "consult",
                  "checkup", "check-up", "milna", "lena hai", "अपॉइंटमेंट", "बुक", "मिलना", "అపాయింట్", "బుక్", "kalavali",
                  "come in", "see the doctor", "పాయింట్", "పాయింట", "ఆపాయింట్", "अपाइंटमेंट", "अपॉइन्टमेंट", "apointment",
                  "appoinment"),
    INTENT_LEAD: ("call me back", "callback", "call back", "interested in", "enquiry", "inquiry", "quote",
                  "details about", "wapas call", "వాపస్ కాల్", "కాల్ బ్యాక్", "take a message", "leave a message",
                  "message for", "sandesh", "संदेश", "मैसेज", "మెసేజ్",
                  # "ఒకసారి మీ టీమ్ తో కాల్ చెప్పండి" (get your team to call me) from a real call matched none
                  # of the above, so the model improvised the callback and nothing was recorded.
                  "give me a call", "get back to me", "have someone call", "ask them to call",
                  "have the team call", "team to call",
                  "కాల్ చెప్పండి", "కాల్ చేయమని", "కాల్ చేయండి", "కాల్ చేయించండి", "ఫోన్ చేయమని", "ఫోన్ చేయండి",
                  "call చేయండి", "call చెప్పండి", "call చేయమని",
                  "कॉल करवा", "कॉल कर दीजिए", "कॉल कर दो", "कॉल कीजिए", "मुझे कॉल", "फ़ोन करवा", "फोन करवा",
                  "फोन कर दीजिए"),
                  # More ways of asking to be called, with their vetoes: caller_requests.asks_to_be_contacted.
    INTENT_FAQ: ("open", "close", "timing", "hours", "what time do you", "price", "cost", "fee", "charge", "how much",
                 "kitna", "kitne", "कितना", "कितने", "ఎంత", "where", "address", "location", "located", "kaha", "kahan",
                 "कहाँ", "ఎక్కడ", "అడ్రస్", "అడ్రెస్", "पता", "एड्रेस", "insurance", "accept", "which services",
                 "what services", "do you offer", "do you have",
                 "parking", "emergency", "policy", "referral", "children", "doctor available", "available doctors",
                 "timings", "samay kya", "kab khulta", "kab tak", "ఎప్పుడు", "కబ్", "क्या आप",
                 # general questions about the business: services, name, what it is
                 "services", "treatments", "what do you", "what all", "which clinic", "clinic name", "who are you",
                 "what is this", "tell me about", "about your", "about the clinic", "explain", "specialit",
                 "सेवा", "सर्विस", "सुविधा", "इलाज", "कौन सी क्लिनिक", "किस क्लिनिक", "के बारे में", "ke bare",
                 "batao", "bataiye", "kaun si", "सर्विसेस", "సర్వీస", "సేవల", "ఏ క్లినిక్", "క్లినిక్ పేరు",
                 "గురించి", "ఎక్స్‌ప్లెయిన్", "ఎక్స్ప్లెయిన్", "ఏం ఏం", "ట్రీట్‌మెంట్", "ట్రీట్మెంట్"),
    INTENT_GREETING: (" hello", " hi ", " hey ", "namaste", "namaskar", "నమస్కారం", "नमस्ते", "good morning",
                      "good afternoon", "good evening"),
    INTENT_THANKS: ("thank", "dhanyavad", "dhanyawad", "shukriya", "धन्यवाद", "शुक्रिया", "ధన్యవాదాలు", "ధన్యవాదములు"),
    INTENT_BYE: (" bye", "goodbye", "that's all", "that is all", "thats all", "nothing else", "no thanks", "no, thanks",
                 "alvida", "अलविदा", "bas itna", " बस ", "ఇంకేమీ", "అంతే", " chalo", "ok done", "i'm done", "im done"),
    INTENT_REPEAT: ("repeat", "say that again", "pardon", "come again", "phir se", "dobara", "फिर से", "दोबारा",
                    "మళ్ళీ", "malli", "didn't hear", "did not hear", "sorry?", "what?", "రిపీట్", "रिपीट", "दोहरा",
                    "ఇంకోసారి", "మరోసారి", "malli cheppu", "firse bolo"),
}
# Thinking noises: an acknowledgement that answers nothing, even a question.
_THINKING = frozenset(("hmm", "hm", "mm", "mhm", "hmmm", "ఉమ్", "ఉం", "हम्म", "हूँ", "हूं"))
# Whole-utterance acknowledgements (after punctuation is stripped). "okay" mid-sentence is not one.
_ACK_WORDS = frozenset((
    "ok", "okay", "okey", "k", "hmm", "hm", "mm", "mhm", "uh huh", "right", "alright", "fine", "got it", "i see",
    "ఓకే", "ఒకే", "సరే", "అలాగే", "హా", "ఊ", "ఆ", "sare", "alage", "ha", "haan", "hmm ok", "ok ok", "okay okay",
    "ठीक", "ठीक है", "अच्छा", "हाँ", "हां", "जी", "theek", "theek hai", "achha", "accha", "ji",
    # Thinking noises as speech recognition writes them in Devanagari and Telugu script.
    "हम्म", "हूँ", "हूं", "ఉమ్", "ఉం", "hmmm",
))
# Forms of "is that all?" that contain a goodbye word ("అంతే" = that's all).
_NOT_LEAVING = ("అంతేనా", "అంతే నా")
# A bare "hello?" while a question is open means "are you there?" (the line went quiet).
_HELLO_ONLY = frozenset((
    "hello", "hello hello", "hello hello hello", "hi", "hey", "are you there", "you there", "anyone there",
    "hello are you there", "hello sir", "hello madam", "hello andi", "hello అండి", "hello जी", "hello ji",
))
# "Nothing" / "I'm good" in reply to "anything else?": a no in all but name. Whole utterances only,
# so "nothing, but what are your hours" is still a question.
_NOTHING_MORE = frozenset((
    "nothing", "nothing much", "nothing sir", "nothing madam", "nothing ma'am", "no nothing", "nope nothing",
    "i'm good", "im good", "i am good", "all good", "i'm fine", "im fine", "i am fine",
    "that's it", "thats it", "that is it", "that's it thanks", "that's it thank you",
    "done", "all done", "that's done", "done thanks", "done thank you",
))
# Words that turn "no, ..." into a question ("no, is parking free").
_QUESTION_WORDS = frozenset((
    "what", "when", "where", "how", "which", "who", "why", "is", "are", "do", "does", "can", "could", "will",
    "would", "kya", "kab", "kahan", "kaha", "kaise", "kitna", "kitne", "kaun", "क्या", "कब", "कहाँ", "कहां",
    "कैसे", "कितना", "कितने", "कौन", "ఏమి", "ఏంటి", "ఎప్పుడు", "ఎక్కడ", "ఎలా", "ఎంత", "ఎవరు", "ఉందా",
    "ఉన్నాయా", "చేస్తారా",
))
# "No ... one more thing": the caller is not done ("ఆ లేదండి ... కాల్ చేశాను ఇంకొకటి").
_MORE_TO_SAY = ("one more", "another thing", "ఇంకొకటి", "ఇంకో విషయం", "ఇంకొక విషయం", "एक और", "और एक",
                "एक बात और")
# Call-back offers per call: offered twice and declined, the caller is not asked a third time.
_MAX_OFFERS = 2
# "Call me again" is a request, not "say that again": REPEAT words with a call verb after them.
_CALL_VERB = re.compile(r"కాల్ చే|ఫోన్ చే|call చే|कॉल क|फोन क|फ़ोन क|कॉल न|फोन न|कॉल मत|फोन मत|call kar|call chey|"
                        r"phone kar|phone chey|call me|call ?back")
# Questions answered yes or no. Cut off before the caller heard them, they wait for nothing.
_CONSENT_AWAITS = frozenset(("offer_booking", "offer_message", "confirm_details", "confirm_slot",
                             "confirm_callback_number", "anything_else"))
# Accepting an offer in the words of an instruction: "take it", "తీసుకోండి" (take it), "ले लीजिए".
_ACCEPTS_OFFER = ("తీసుకోండి", "తీసుకో", "చేయించండి", "చేయమనండి", "ले लीजिए", "ले लो", "करवा दीजिए", "कर दो",
                  "कर दीजिए", "take it", "go ahead", "why not", "that's fine")
# A service-list trigger word that is narrowed to one thing is not a request for the list: "that
# service", "customer service", "service charge", "what else", a complaint, or a fact question.
_ONE_THING = (
    "that service", "this service", "that insurance", "this plan", "that plan", "in it", "in this", "in that",
    "these", "those", "what else", "service charge", "service tax", "customer service", "service center",
    "service centre",
    "ఆ సర్వీస్", "ఈ సర్వీస్", "ఆ ఇన్సూరెన్స్", "ఆ ప్లాన్", "ఈ ప్లాన్", "వీళ్ళలో", "వాటిలో", "వీటిలో", "ఇందులో",
    "దీంట్లో", "అందులో", "ఇంకేమి", "ఇంకేమేమి", "సర్వీస్ ఛార్జ్", "కస్టమర్ సర్వీస్", "బాగాలేదు",
    "బాగోలేదు", "इसमें", "उसमें", "इस सर्विस", "उस सर्विस", "और क्या", "सर्विस चार्ज", "कस्टमर सर्विस", "खराब",
    # complaints and recommendations are about one service, not the list
    " bad ", " slow ", " poor ", " worst ", "terrible", "painful", "complaint", "problem", "responsible",
    " best ", "recommend", "బ్యాడ్", "ప్రాబ్లమ్", "కంప్లైంట్", "कंप्लेंट", "शिकायत", "प्रॉब्लम",
)
_FACT_WORDS = ("price", "cost", "fee", "charge", "how much", "open", "close", "timing", "hours", "where",
               "address", "ఎంత", "ధర", "ఎప్పుడు", "ఎక్కడ", "कितना", "कितने", "कब", "कहाँ", "कहां")
# Declining an offer in other words ("not interested", "later", "అక్కర్లేదు", "रहने दीजिए").
_OFFER_DECLINES = (" not interested", " not needed", " maybe later", " later ", " not now", " no need", "అక్కర్లేదు",
                   " తర్వాత", "వద్దులే", "बाद में", "रहने दीजिए", "रहने दो")
# Accepting in one word or two ("యా చేసేయండి", "తప్పకుండా", "please", "कर दो").
# ("sure" and "కావాలి" are not here: the yes/no extractor takes them whole, and "not sure" / "టైం
# కావాలి" - I need time - were being counted as yes.)
_ACCEPT_WORDS = frozenset(("చేసేయండి", "చేసెయ్యండి", "చెసెయ్యండి", "చేయండి", "చెయ్యండి", "కావాలండి", "తప్పకుండా",
                           "తీసుకోండి", "చేయించండి", "చేయమనండి", "ఇచ్చేయండి", "please", "ज़रूर", "जरूर"))
# Words that may sit around an accepting word ("యా చేసేయండి అండి", "please ji").
_ACCEPT_FILLERS = frozenset(("అండి", "andi", "ji", "जी", "yes", "ya", "yeah", "ok", "okay", "హా", "ha", "యా", "ఆ",
                             "ఆఁ", "హాం", "aa", "haa", "సరే", "అవును", "హా", "हाँ", "हां", "ठीक", "है", "haan"))
# Waiting or hesitating is never a yes, whatever else is in the line ("please wait", "one minute please").
_NOT_ACCEPTING = re.compile(r"\b(?:not|wait|minute|second|hold|don't|dont)\b|నిమిషం|ఆగండి|రుకో|मिनट|रुक|सेकंड")
# A time for the call ("later in the evening", "సాయంత్రం ఆరు తర్వాత") is not a decline; these are.
_TIME_DECLINES = (" later ", " తర్వాత", "बाद में")
_DAY_PARTS = ("morning", "afternoon", "evening", "night", "సాయంత్రం", "ఉదయం", "మధ్యాహ్నం", "రాత్రి", "शाम", "सुबह",
              "दोपहर", "रात")
# Services named in one answer; the rest are there if the caller asks about them.
_MAX_SPOKEN_SERVICES = 5
# The most a reply to "anything else?" can be and still carry no request of its own ("yes please").
_BARE_REPLY_WORDS = 4
# An acknowledgement this sure of itself is a yes ("haan", "हाँ", "avunu"), not "okay, I'm listening".
_SURE_YES = 0.9
_PHONE_WORDS = ("number", "నంబర్", "నెంబర్", "नंबर", "phone", "ఫోన్", "फोन", "mobile", "మొబైల్")
# Order matters: a question about prices beats the word "consultation" inside it, a cancel beats
# the word "appointment" inside it, and "no thanks" is a goodbye before it is a thank-you.
# Words that carry no message content in a "call me back" request.
_LEAD_FILLERS = frozenset((
    "please", "can", "could", "would", "you", "someone", "somebody", "me", "i", "i'm", "im", "am", "is", "it",
    "want", "need", "to", "a", "an", "the", "my", "for", "about", "just", "kindly", "back", "later", "today",
    "and", "or", "so", "hi", "hello", "yes", "ok", "okay", "thanks", "thank", "get", "have", "let", "them",
))
_CONTROL_ORDER = (INTENT_REPEAT, INTENT_HUMAN, INTENT_CANCEL, INTENT_RESCHEDULE, INTENT_LEAD, INTENT_FAQ, INTENT_BOOK,
                  INTENT_BYE, INTENT_THANKS, INTENT_GREETING)
# "What do you treat?" asked in the three languages, plus the transliterations speech recognition
# produces. Deliberately narrow: it must not swallow "do you do root canals?", which is a question
# about ONE service and belongs to the catalogue matcher.
# Asking for the list, as opposed to mentioning one service.
_LIST_WORDS = ("services", "treatments", "what do you offer", "what do you provide", "what all do you",
               "sarvices", "सेवाएं", "सेवाएँ", "सर्विसेस", "क्या क्या", "సర్వీసెస్", "సేవలు", "సేవల")
_ONE_SERVICE_WORDS = ("service", "treatment", "सर्विस", "సర్వీస్", "ట్రీట్‌మెంట్")
_LIST_QUESTION = (" what ", " which ", " tell ", " explain ", " ఏం ", " ఏమి ", " ఏ ", "చెప్", " क्या ", " कौन ",
                  "बताइए", "बताओ", "बताएं")

_FACT_KEYS = {
    "hours": ("open", "close", "timing", "hours", "kab khulta", "kab tak", "samay", "ఎప్పుడు", "కబ్", "time do you"),
    "address": ("where", "address", "location", "located", "kaha", "kahan", "कहाँ", "ఎక్కడ", "reach", "directions"),
    "prices": ("price", "cost", "fee", "charge", "how much", "kitna", "kitne", "कितना", "कितने", "ఎంత", "rate"),
}
_SLOT_QUESTION = {"service": "ask_service", "date": "ask_date", "time": "ask_time",
                  "customer_name": "ask_customer_name", "phone_number": "ask_phone_number",
                  "booking_id": "ask_booking_id", "need": "ask_need"}
STATE_IDENTIFY, STATE_COLLECT, STATE_CHECK, STATE_CONFIRM, STATE_ACT, STATE_DONE, STATE_CLOSE, STATE_ESCALATE = (
    "IDENTIFY_INTENT", "COLLECT_SLOTS", "CHECK_AVAILABILITY", "CONFIRM_DETAILS", "ACT", "CONFIRM_SUCCESS", "CLOSE",
    "ESCALATE")


def _asks_something(text: str, intent: str, hits: dict) -> bool:
    """True when a reply carries a question or a request of its own: "No, do you have parking on
    Sundays?" is not a goodbye just because it starts with "no"."""
    if "?" in text or intent not in (INTENT_UNKNOWN, INTENT_ACK) or set(hits) - {"yes_no"}:
        return True
    words = re.findall(r"[\w'\u0900-\u097F\u0C00-\u0C7F]+", text.lower())
    return any(w in _QUESTION_WORDS for w in words[1:])


def _bare(text: str) -> str:
    return re.sub(r"[\s\.,!?।]+", " ", text.lower()).strip()


def _says_nothing_more(text: str) -> bool:
    bare = re.sub(r"[\s\.,!।]+", " ", text.lower()).strip()
    return "?" not in text and bare in _NOTHING_MORE


def is_acknowledgement(text: str) -> bool:
    """True for a bare "okay" / "hmm" / "సరే" (the whole utterance, punctuation aside)."""
    text = to_english(text)
    bare = re.sub(r"[\s\.,!?।]+", " ", text.lower()).strip()
    return bool(bare) and bare in _ACK_WORDS


# "What happens if I cancel?" asks about the rules; it is not a request to cancel. The cancel keyword
# is checked before any question, so this used to START the cancellation - a caller asking what
# they would lose was asked for their phone number, in all three languages. A cancel or reschedule
# word together with one of these is a question for the knowledge base. Mis-sending a request here
# costs one turn ("please cancel it" then works); the other mistake cancels someone's appointment.
_ABOUT_THE_RULES = (
    "policy", "policies", "what happens", "happens if", "what if", "refund", "money back", "charge",
    "fee", "penalty", "for free", "is it free", "free of cost", "notice", "deduct", "lose my",
    "advance", "deposit", "rules", "allowed", "how late", "how many hours", "how many days",
    "पॉलिसी", "नियम", "रिफंड", "पैसे", "वापस", "चार्ज", "फीस", "करने पर", "तो क्या", "क्या होगा",
    "పాలసీ", "రూల్", "రిఫండ్", "డబ్బు", "తిరిగి", "ఛార్జ్", "ఫీజు", "చేస్తే", "ఏమవుతుంది",
)


# FAQ keywords that name what an insurer sells. "Services"/"tell me about" stay questions: "book me,
# and tell me your services first" wants the list (replayed call 02ec694b).
_FAQ_TOPIC_NOUNS = frozenset(("insurance", "policy"))
_STRONG_BOOK = (" book", "appointment", "అపాయింట్", "బుక్", "अपॉइंटमेंट", "बुक")
# Asking for advice about what to take: answered before anything is taken down.
_ADVICE_QUESTION = (" suggest", " recommend", " which ", " what ", "సజెస్ట్", "సూచించ", " ఏది", "ఏంటి", "ఏమిటి",
                    "सुझाव", "सजेस्ट", "कौन सा", "कौनसा")
_QUESTION_SHAPED = re.compile(r"\b(?:what|when|where|how|which|who|why|do you|does|is there|are there|can i|"
                              r"kya|kab|kitna|kitne)\b|क्या|कब|कितना|ఏమిటి|ఎప్పుడు|ఎంత|ఉందా|ఉన్నాయా")


# Intents a request for a person or a call back outranks: "take my details, it's about the gold
# plan" names a topic too, and the topic is not what the caller is asking for.
_BELOW_PERSON = frozenset((INTENT_LEAD, INTENT_FAQ, INTENT_BOOK, INTENT_BYE, INTENT_THANKS, INTENT_GREETING,
                           INTENT_UNKNOWN))


def classify_intent(text: str) -> tuple[str, float]:
    """Rule-based intent, then the request checks in requests.py (person, call back, refusals)."""
    intent, confidence = _keyword_intent(text)
    if intent == INTENT_CANCEL and RQ.cancels_callback(text):
        return INTENT_UNKNOWN, 0.0           # "no, cancel the callback" turns the call back down
    if intent in _BELOW_PERSON and RQ.asks_for_person(text):
        return INTENT_HUMAN, 0.9
    if intent == INTENT_LEAD:
        if RQ.refuses_contact(text) or ((RQ.calls_back_themselves(text) or RQ.about_being_contacted(text))
                                        and not RQ.asks_to_be_contacted(text)):
            # "please don't call me back", "not interested"; "I'll call back later" is the caller's plan
            return INTENT_UNKNOWN, 0.0
        if RQ.asks_our_contact(text):
            return INTENT_FAQ, 0.8           # "how do I contact you" is a question about us
    if intent in _BELOW_PERSON - {INTENT_LEAD} and RQ.asks_to_be_contacted(text):
        return INTENT_LEAD, 0.9
    return intent, confidence


def _keyword_intent(text: str) -> tuple[str, float]:
    """The first control intent whose keyword appears, else unknown."""
    text = to_english(text)
    if is_acknowledgement(text):
        return INTENT_ACK, 0.9
    low = " " + text.lower().strip() + " "
    # "అంతేనా?" / "is that all?" asks; it does not leave. A question is never a goodbye.
    asking = "?" in low or any(q in low for q in _NOT_LEAVING)
    for intent in _CONTROL_ORDER:
        if intent == INTENT_BYE and asking:
            continue
        if intent == INTENT_REPEAT and _CALL_VERB.search(low):
            continue                          # "మళ్ళీ కాల్ చేయండి" / "मुझे फिर से कॉल कीजिए": call me again
        for kw in _KEYWORDS[intent]:
            if kw in low:
                if intent in (INTENT_CANCEL, INTENT_RESCHEDULE) and any(w in low for w in _ABOUT_THE_RULES):
                    return INTENT_FAQ, 0.8
                if (intent == INTENT_FAQ and kw in _FAQ_TOPIC_NOUNS and not asking
                        and any(b in low for b in _STRONG_BOOK) and not _QUESTION_SHAPED.search(low)):
                    # "Book an appointment for health insurance": the business's product is not a
                    # question about it. At an insurer nearly every request says "insurance".
                    return INTENT_BOOK, 0.85
                return intent, 0.9
    if "?" in text and len(text) > 8:
        return INTENT_FAQ, 0.5
    return INTENT_UNKNOWN, 0.0


_NAME_WORDS = ("name", "పేరు", "नाम")


def _contact_asked(sentences: list[str]) -> str | None:
    """Which of the caller's details a request for them names first: the name or the number."""
    for sentence in sentences:
        low = sentence.lower()
        if any(w in low for w in _NAME_WORDS):
            return "customer_name"
        if any(w in low for w in _PHONE_WORDS):
            return "phone_number"
    return None


def _slot_to_tool_time(hhmm: str) -> str:
    """'16:00' -> '4:00 PM', the format the calendar tools use."""
    try:
        h, m = (int(x) for x in hhmm.split(":"))
    except (AttributeError, ValueError):
        return str(hhmm)
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def _tool_time_to_hhmm(slot: str) -> str | None:
    m = re.match(r"^\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*$", str(slot).strip(), re.I)
    if not m:
        return None
    h, mm, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    return f"{h:02d}:{mm:02d}"


# Question words that carry no topic; the rest of the question must appear in the answer sentence.
_QUESTION_STOP = frozenset((
    "what", "are", "your", "the", "is", "a", "an", "do", "you", "have", "does", "it", "how", "much", "where", "when",
    "can", "i", "my", "me", "for", "of", "to", "in", "on", "at", "and", "or", "with", "about", "please", "tell",
    "there", "any", "this", "that", "clinic", "there's", "will", "be", "which", "who", "we", "us", "get", "would",
))
# A question topic and the words an answer sentence about it tends to contain.
_TOPIC_WORDS = {
    ("open", "close", "hours", "timing", "timings", "time", "when", "days", "sunday", "saturday", "weekend"):
        ("open", "opening", "close", "closed", "closing", "timing", "timings", "hours", "am", "pm", "monday",
         "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "weekday", "weekdays", "weekend"),
    ("cost", "costs", "price", "prices", "much", "fee", "fees", "charge", "charges", "rate", "rates"):
        ("cost", "costs", "price", "prices", "priced", "fee", "fees", "charge", "charges", "rs", "rs.", "rupees",
         "inr", "\u20b9", "starts", "starting", "from"),
    ("where", "address", "located", "location", "reach", "directions", "landmark"):
        ("address", "located", "location", "situated", "near", "road", "street", "floor", "opposite", "landmark",
         "nagar", "colony", "lane", "building", "beside", "behind", "next"),
    ("insurance", "insured", "cashless", "policy"): ("insurance", "insured", "cashless", "tpa", "policy", "policies"),
    ("parking",): ("parking", "park"),
    ("emergency", "emergencies", "urgent"): ("emergency", "emergencies", "urgent", "same-day", "walk-in"),
    ("children", "kids", "child", "pediatric"): ("children", "kids", "child", "pediatric", "paediatric", "age"),
    ("referral",): ("referral", "referrals", "refer"),
    ("services", "service", "treatments", "treatment", "offer", "provide", "do"):
        ("offer", "offers", "provide", "provides", "services", "treatments", "specialise", "specialize", "specialises",
         "specializes", "dentistry", "cleaning", "cleanings", "canal", "canals", "implants", "braces", "crowns",
         "fillings", "extraction", "whitening", "consultations"),
    ("clinic", "name", "who", "this"): ("clinic", "hospital", "centre", "center", "located", "is"),
}
# Question topic words (any language) -> English words the knowledge base is likely to contain.
# Retrieval is lexical for most tenants, so a Telugu question must be asked in the base's words.
_TOPIC_QUERIES = {
    ("services", "service", "treatment", "सेवा", "सर्विस", "सुविधा", "इलाज", "సర్వీస", "సేవల", "ట్రీట్"):
        "services offered treatments provide offer",
    ("open", "close", "hours", "timing", "समय", "खुल", "बंद", "ఎప్పుడు", "టైమ", "గంటల", "తెరు", "మూసి"):
        "opening hours open close timings",
    ("where", "address", "location", "located", "कहाँ", "पता", "ఎక్కడ", "అడ్రస"): "address location located near",
    ("price", "cost", "fee", "charge", "much", "कितना", "कीमत", "फीस", "ఎంత", "ధర", "ఫీజ"):
        "price cost fee charges rupees consultation",
    ("insurance", "बीमा", "ఇన్స్యూరెన్స్", "ఇన్సూరెన్స్", "cashless"): "insurance accept cashless",
    ("clinic", "hospital", "क्लिनिक", "అస్పత్రి", "క్లినిక్", "name", "who are you", "పేరు", "नाम"):
        "clinic name about the clinic",
    ("doctor", "डॉक्टर", "డాక్టర", "dentist", "specialist"): "doctor doctors dentist specialist",
    ("parking", "पार्किंग", "పార్కింగ్"): "parking",
    ("children", "kids", "child", "बच्चे", "పిల్లల"): "children kids age",
}
# An offer to take a message or have the team call back, in any language the agent speaks. Said
# by the engine ("Can I take a message?") or by the model; a "yes" to it must start taking one.
_OFFERS_MESSAGE = ("take a message", "leave a message", "pass a message", "call you back", "callback",
                   "call back", "మెసేజ్", "message", "కాల్ బ్యాక్", "మళ్ళీ call", "మళ్ళీ కాల్", "కాల్ వచ్చేలా",
                   "call వచ్చేలా", "संदेश", "मैसेज", "कॉल बैक", "वापस कॉल")
# "Anything else?" as the model asks it, in the three languages.
_ANYTHING_ELSE_Q = ("anything else", "any other", "ఇంకేమైనా", "ఇంకా ఏమైనా", "ఇంకేదైనా", "और कुछ", "कुछ और")
# The caller's own name or number being asked for. Specific on purpose: "for this number" in a
# failed lookup is not a request for the caller's details.
_ASKS_CONTACT = ("your name", "your number", "your phone", "your mobile", "your contact",
                 "మీ పేరు", "మీ ఫోన్", "మీ నెంబర్", "మీ నంబర్", "మీ మొబైల్",
                 "आपका नाम", "आपका नंबर", "आपका फ़ोन", "आपका फोन", "अपना नाम", "अपना नंबर")
# Asking to be told about something is a request for knowledge, even with no question word.
_INFO_REQUEST = ("tell me", "explain", "i want to know", "information on", "details of",
                 "చెప్పండి", "చెప్తారా", "తెలుసుకోవాల", "వివరాలు", "बताइए", "बताओ", "बता दीजिए", "जानना",
                 "जानकारी", "డీటెయిల్స్", "డిటైల్స్", "డీటైల్స్", "ఇన్ఫర్మేషన్", "डिटेल्स", "डीटेल्स", "details",
                 "information", "know more")
# Asking for a service rather than about it.
_WANTS = ("can i get", "can i have", "can i book", "can i take", "could i get", "could i have",
          "i want", "i need", "i'd like", "i would like", "looking for")
# What the team sees for a callback detail the assistant could not catch. Not empty: an empty slot
# counts as missing, and the caller would be asked for it yet again.
_NOT_GIVEN = "not given"
_ASKED_FOR_PERSON = "caller asked for a person"
# While these are awaited, the caller is being asked for callback details.
_LEAD_AWAITS = ("customer_name", "phone_number", "confirm_callback_number", "need")
# Declining a callback, in the words callers use.
# Matched after loanwords.to_english: "నో థాంక్యూ" arrives here as "no thank you".
_DECLINE = ("no thanks", "no thank you", "no need", "not needed",
            "leave it", "forget it", "never mind", "nevermind", "i'm fine", "వద్దు", "అవసరం లేదు",
            "లేదు thank", "no thank", "नहीं चाहिए", "ज़रूरत नहीं", "जरूरत नहीं", "रहने दो", "रहने दीजिए",
            "नहीं thank", "nahi thank")
# Turning the call back itself down, whatever was asked: these cancel even after a number was given.
_DONT_CALL = ("don't call", "dont call", "do not call", "no need to call", "don't need a call",
              "కాల్ వద్దు", "కాల్ చేయకండి", "కాల్ చేయొద్దు", "call vaddu", "कॉल मत", "call mat",
              "कॉल की ज़रूरत नहीं", "कॉल की जरूरत नहीं", "फोन मत")
# Turns past max_turns a callback being taken may still use before the call closes honestly.
_CALLBACK_GRACE_TURNS = 8
# A question that leans on the one before it ("what about implants?") answers a clarification too.
_FOLLOW_ON = ("what about", "how about", "and ", "and,", "also ", "for a ", "for the ", "in case",
              "మరి", "और ")
# A spoken yes/no question starts with its verb; speech recognition gives no question mark.
_YES_NO_OPENER = re.compile(r"^(?:is|are|am|was|were|do|does|did|can|could|will|would|should|shall|may|"
                            r"might|have|has)\b")
# Telugu marks a yes/no question on the verb ("ఉందా" is there?, "వస్తాయా" will it come back?).
_INDIC_YES_NO = ("ఉందా", "ఉన్నాయా", "వస్తాయా", "వస్తుందా", "ఇస్తారా", "చేస్తారా", "రావచ్చా", "చేయొచ్చా",
                 "मिलेगा", "मिलेंगे", "होगा क्या", "सकते हैं क्या")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?\u0964])\s+|\n+")
_PLACEHOLDER_RE = re.compile(r"\{([a-z0-9_]+)\}", re.IGNORECASE)
_TOKEN = re.compile(r"[a-z0-9\u20b9][a-z0-9.\u20b9-]*")


# "How much TIME does delivery take" is neither a price question nor one about opening hours.
# "डिलीवरी में कितना समय लगता है" matched "कितना" and "समय" and was sent to retrieval as "price cost
# fee charges rupees ... opening hours open close timings", which found the price list every time.
# It passed on the old retrieval probe only because that probe sent the raw question; the runtime
# never did. A duration phrase keeps the caller's own words and lets the embedding decide.
_DURATION = ("how long", "how much time", "how many days", "how many hours", "कितना समय", "कितने समय",
             "कितने दिन", "कितने घंटे", "ఎంత సమయం", "ఎన్ని రోజులు", "ఎన్ని గంటలు", "ఎంత టైమ్")
_NOT_FOR_DURATION = ("price cost fee charges rupees consultation", "opening hours open close timings")


def search_query(text: str) -> str:
    """The retrieval query: English topic words for what the caller asked, then their own words."""
    low = text.lower()
    duration = any(p in low for p in _DURATION)
    terms = [q for triggers, q in _TOPIC_QUERIES.items() if any(t in low for t in triggers)
             and not (duration and q in _NOT_FOR_DURATION)]
    return (" ".join(terms) + " " + text).strip() if terms else text


def _stem(word: str) -> str:
    word = word.strip(".,;:")
    return word[:5] if len(word) > 5 else word


def answer_from_passages(question: str, passages: list[str], max_chars: int = 220) -> str | None:
    """The FAQ sentence that answers ``question``, spoken as-is, or None when the model is needed.

    Scores every sentence of the retrieved passages by content-word overlap with the question
    plus topic vocabulary (hours, prices, address...). Question-shaped sentences ("Do you...?")
    from FAQ documents are skipped so the answer, not the prompt, is read out.
    """
    q_words = _TOKEN.findall(question.lower())
    q_stems = {_stem(t) for t in q_words if t not in _QUESTION_STOP}
    topic_vocab: set[str] = set()
    for triggers, vocab in _TOPIC_WORDS.items():
        if any(t.strip(".,") in triggers for t in q_words):
            topic_vocab.update(vocab)
    scored: list[tuple[float, int, str, frozenset[str]]] = []   # (score, order, sentence, matched stems)
    branches: set[str] = set()      # sentences that are one case of a rule with several
    order = 0
    for passage in passages:
        cleaned = re.sub(r"(?i)\b(?:q|question|a|answer)\s*:\s*", "", passage)
        branches.update(G.conditional_rules(G.strip_headings(cleaned)))
        # Undo PDF line wraps and drop section headings first: both used to be read out as the
        # answer ("Appointment, cancellation and refund policy"; "Rescheduling a surgical procedure").
        for sentence in G.sentences(G.strip_headings(cleaned)):
            order += 1
            if len(sentence) < 8 or sentence.endswith("?") or len(sentence.split()) < 4:
                continue
            tokens = _TOKEN.findall(sentence.lower())
            matched = frozenset({_stem(t) for t in tokens} & q_stems)
            topical = sum(1 for t in tokens if t.strip(".,") in topic_vocab)
            score = len(matched) + min(topical, 2) * 0.75
            if (matched or topical) and score >= 1.0:
                scored.append((score, order, sentence, matched))
    if not scored:
        return None
    scored.sort(key=lambda item: (-item[0], item[1]))
    best = scored[0]
    # Several sentences answering the same thing, each under its own condition, are branches of one
    # rule. Reading the first aloud as "the answer" is how "more than 24 hours: full refund" would
    # be told to a caller cancelling surgery. Those go to the model, which is told to ask.
    tied = [c for c in scored if c[3] == best[3] and c[0] >= best[0] - 0.75]
    if best[2] in branches or sum(1 for c in tied if G.CONDITION.search(c[2])) >= 2:
        return None
    chosen = [best]
    # A two-part question ("do you treat children, and do I need a referral?") deserves the second
    # sentence too, when it answers a different part of the question and stays short.
    for cand in scored[1:]:
        if cand[3] - best[3] and len(best[2]) + len(cand[2]) + 1 <= max_chars + 60:
            chosen.append(cand)
            break
    chosen.sort(key=lambda item: item[1])
    text = " ".join(item[2] for item in chosen)
    if len(text) > max_chars + 60:
        cut = text[:max_chars]
        text = cut[:max(cut.rfind(","), cut.rfind(";"), max_chars // 2)].rstrip(",; ") + "."
    return text


@dataclass
class TaskState:
    goal: str | None = None
    state: str = STATE_IDENTIFY
    slots: dict[str, str] = field(default_factory=dict)
    asked: dict[str, int] = field(default_factory=dict)
    awaiting: str | None = None          # a slot name, or confirm_details / confirm_slot / anything_else / fix_detail
    offered: list[str] = field(default_factory=list)   # alternative times offered (HH:MM)
    checked_key: str | None = None       # (date,time) already confirmed available
    failed_attempts: int = 0
    turns: int = 0
    llm_turns: int = 0
    completed: bool = False
    transferred: bool = False
    closed: bool = False                 # goodbye / hand-over spoken; later turns are ignored
    booking_id: str | None = None
    found: dict = field(default_factory=dict)  # the existing booking a cancel/reschedule acts on
    last_spoken: str = ""
    # The last line that actually told the caller something. "Say that again" replays this, not an
    # apology that happened to be the most recent thing said - a caller who asks twice is asking
    # for the answer, and replaying "I didn't catch that" is how they end up asking a third time.
    last_answer: str = ""
    intent: str | None = None
    strategy: str | None = None
    # The receptionist asked the caller which case of a conditional rule applies. Their next line
    # is the answer to that, so it is taken back to the same rules; one turn only.
    clarifying: dict | None = None
    # A caller leaving a callback without a number is asked for it once before the call closes.
    number_asked_at_bye: bool = False
    # The callback number came from caller ID and the caller has said it is the right one (or gave
    # a number themselves). A number nobody confirmed is a callback that may never reach them.
    callback_number_confirmed: bool = False
    # The receptionist offered this callback (a hand-over); the caller never asked for it, so a plain
    # "no" declines it.
    callback_offered: bool = False
    # The note for the team when a caller leaving mid-task is offered a callback ("" once offered).
    bye_offer_need: str | None = None
    # What the caller was asking about when the engine offered to have someone call back.
    offer_need: str | None = None
    # The model said the team would call back, but asked something else: nothing is recorded yet.
    # Owed until the caller takes or turns down the offer; a call ending with it owed is reported as
    # a callback not taken.
    callback_promised: bool = False
    # The caller asked for a person or a call back, or accepted one: a call that ends without
    # take_message is reported as a callback not taken, never as "handled". An offer the caller
    # turned down, or never heard, is not this.
    callback_asked: bool = False
    # The caller asked to be called or to leave their details ("take my details") - not only for a
    # person. Such a callback is never cancelled by a bare "no" to the name question.
    contact_requested: bool = False
    # The caller asked about a product the way a buyer does ("the Platinum plan's premium?"): at a
    # business whose next step is a call from the team, they are offered one before they leave.
    interest_shown: bool = False
    callback_reminded: bool = False      # "the team already has your request" said once after a save
    # A yes/no question cut off before the caller heard it: (what it awaited, the question).
    unheard: tuple | None = None
    offers_made: int = 0                 # call-back offers the engine made; at most _MAX_OFFERS
    offers_declined: int = 0             # offers the caller turned down (a question is not a no)
    model_asked: bool = False            # the last reply was the model's and ended on a question
    # The read-back before a booking ("So that's root canal for Ravi, tomorrow at 5 PM. Shall I
    # confirm?"): said again whole when it was cut off, never "Shall I confirm?" alone.
    confirm_line: str = ""
    catalogue_said: bool = False         # the services list is read once per call
    last_question: str = ""              # the caller's last question, for the team's note

    @property
    def active(self) -> bool:
        return self.goal not in (None, GOAL_FAQ) and not self.completed and not self.transferred

    def summary(self, language: str) -> str:
        """Compact task state for the model's prompt (never the transcript)."""
        parts = [f"language={language}", f"state={self.state}"]
        if self.goal:
            parts.append(f"goal={self.goal}")
        if self.slots:
            parts.append("collected=" + ", ".join(f"{k}={v}" for k, v in self.slots.items()))
        if self.awaiting:
            parts.append(f"awaiting={self.awaiting}")
        return "; ".join(parts)


@dataclass
class Decision:
    """What the worker should do after ``turn`` finishes yielding deterministic text."""

    kind: str = "say"                    # say | llm | end | transfer
    strategy: str = "deterministic"      # deterministic | state | tool | knowledge | fast_llm
    intent: str | None = None
    state: str = STATE_IDENTIFY
    llm_task: str | None = None          # faq_answer | chat
    knowledge: list[str] = field(default_factory=list)
    # The passages hold a rule with branches ("more than 24 hours" / "less than 4 hours"): the
    # model must find out which applies before it answers, never pick one.
    conditional: bool = False
    # This turn is the caller's reply to that question: answer it now, do not ask again.
    followup: bool = False
    resume_question: str | None = None   # appended by the worker after a model answer
    tools_used: list[str] = field(default_factory=list)
    end_call: bool = False
    language: str | None = None          # set when the caller asked to be answered in another one
    # The caller showed interest ("I want to know more", "కొనాలని"): after the model's answer the
    # worker appends the engine's offer (follow_up_line), unless the model ended on a question.
    offer_after: bool = False


class ConversationEngine:
    def __init__(self, workflow: Workflow, *, language: str, today: dt.date, run_tool: ToolRunner,
                 search: KnowledgeSearch | None = None, ack_after_ms: int = 400) -> None:
        self.wf = workflow
        self.language = P.lang_key(language)
        # Set once the caller names a language; stops the transcriber's
        # configured language from silently undoing their choice.
        self._language_chosen = False
        self.today = today
        self.run_tool = run_tool
        self.search = search
        self.ack_after_ms = ack_after_ms
        self.state = TaskState()
        self.decision = Decision()
        self._last_text: str | None = None
        self._interrupted = False
        self._reply: list[str] = []          # everything said this turn (note_heard compares with it)
        self.customer: dict = {}         # known facts about the caller (name, phone) from memory

    # ---- public helpers ----------------------------------------------------------
    def preload_customer(self, name: str | None = None, phone: str | None = None) -> None:
        """Facts known before the first turn (repeat caller): never ask for these again."""
        if name:
            self.customer["customer_name"] = name
        if phone:
            self.customer["phone_number"] = phone

    def note_spoken(self, text: str, *, answer: bool = True, from_model: bool = True) -> None:
        """Record what was just said. ``answer`` marks it as something worth repeating.

        The worker calls this for model-generated replies, which are answers; the engine calls it
        for its own lines and passes answer=False for apologies and re-asks, and from_model=False:
        the engine sets its own awaiting states. Reading its own "Our team will call you back ...
        Is there anything else?" as an offer started a second callback on "okay".
        """
        if text.strip():
            self.state.last_spoken = text.strip()
            self._reply.append(text.strip())
            self.state.model_asked = from_model and text.rstrip().endswith("?")
            if answer:
                self.state.last_answer = text.strip()
            if from_model:
                self._follow_the_offer(text.strip())

    def _follow_the_offer(self, text: str) -> None:
        """Keep the workflow in step with what was actually said to the caller.

        The model is told to offer to take a message when it cannot answer, and it has asked for a
        name and number itself. Neither reached the engine: a "yes" to the offer met silence, and
        the details a caller gave the model were never recorded. On a real call the agent took the
        name, said "I'll send your details to the team", and closed without the number.
        """
        st = self.state
        if st.active or st.closed or st.awaiting:
            return
        sentences = PR.sentences(text)
        last = sentences[-1] if sentences else ""
        said = [PR.classify(s) for s in sentences]
        last_kind = said[-1] if said else None
        # At a business that books, "shall I book it?" / "to book, may I have your name?" from the
        # model is the booking - not a message for the team (a "yes" used to record a callback).
        booking = self.wf.next_step == "book" and any(
            b in f" {line.lower()} " for line in (text, self._last_text or "") for b in _STRONG_BOOK)
        if "asks_contact" in said:
            # The details are being asked for: collect them properly and record them.
            if booking:
                self._start_goal(GOAL_BOOK)
            else:
                self._start_goal(GOAL_LEAD)
                st.callback_offered = True       # offered, not asked for: "no thanks" turns it down
                topic = self._offer_topic()
                if topic:
                    st.slots["need"] = topic
            missing = [s for s in self._goal().missing(st.slots) if s != "need"]
            # The detail the model asked for is the one the caller is about to give.
            asked = _contact_asked([s for s, k in zip(sentences, said, strict=True) if k == "asks_contact"])
            st.awaiting = asked if asked in missing else (missing[0] if missing else None)
            return
        # A booking offer only when the closing question itself offers one ("shall I book it?"):
        # "...walk in without an appointment. Anything else?" is not one (review of 2026-09-25).
        books_here = (self.wf.next_step == "book" and last.endswith("?") and bool(PR.OFFER_ASK.search(last))
                      and any(b in f" {last.lower()} " for b in _STRONG_BOOK)
                      and not any(m in last.lower() for m in _ANYTHING_ELSE_Q))
        if last_kind == "offer" or books_here:
            # Only an offer the caller was left answering arms it, and every one counts. One
            # past the cap is still armed: the caller heard it, and their yes must not be lost.
            st.offers_made += 1
            st.awaiting = "offer_message" if last_kind == "offer" else "offer_booking"
            st.offer_need = self._offer_topic()
            return
        if "promise" in said and not st.completed:
            # "I'll pass a message so the team calls you" - and nothing was recorded. Ask before the
            # call ends (and the worker offers straight after it; see follow_up_line).
            st.callback_promised = True
        if last.endswith("?") and any(m in last.lower() for m in _ANYTHING_ELSE_Q):
            st.awaiting = "anything_else"

    def model_follow_up(self, reply: str, *, offer_after: bool = False) -> str:
        """The engine's line after a model reply that did not end on a question: the offer after a
        promise or "I don't have that", or after an answer to a caller who wants more. Nothing
        when the model asked for the caller's details itself - note_spoken arms that request, and
        an offer on top of it used to take the caller's name as a yes to something else."""
        if reply.rstrip().endswith("?"):
            return ""
        said = PR.kinds(reply)
        if "asks_contact" in said:
            return ""
        kind = ("promise" if "promise" in said else "no_info" if "no_info" in said
                else "interest" if offer_after else None)
        return self.follow_up_line(kind, post_hoc=True) if kind else ""

    def _offer_topic(self) -> str:
        """What an offer is about, for the team's note: the caller's question and the line the model
        just answered, when different - never a bare yes or okay."""
        st, last = self.state, (self._last_text or "")
        bare = is_acknowledgement(last) or (S.extract_yes_no(last) is not None and len(last.split()) <= 2)
        parts = [p for p in (st.last_question, "" if bare else last) if p]
        return " / ".join(dict.fromkeys(parts))

    def follow_up_line(self, kind: str, *, post_hoc: bool = False) -> str:
        """The engine's own line after a model reply that promised, offered, said it had no answer,
        or answered someone who wants more ("interest"). It arms what it asks, so a yes is kept.

        A task being collected gets its own next question, never a new goal; a completed callback
        is said to be taken; otherwise a call back is offered (a booking, for a caller interested in
        a clinic's service), at most _MAX_OFFERS times a call. With ``post_hoc`` (appended after a
        reply that already said its piece) nothing is added once the offers are used up.
        """
        st = self.state
        if st.closed:
            return ""
        if st.active:
            return self._pending_question() or ""
        if st.goal == GOAL_LEAD and st.completed:
            # Said once: every later "I don't have that" repeating the number implied new questions
            # had reached the team, and they had not.
            if post_hoc and st.callback_reminded:
                return ""
            st.callback_reminded = True
            return P.phrase(self.language, "callback_already_taken",
                            phone=P.speak_phone(st.slots.get("phone_number", "")))
        if kind == "promise" and not st.completed:
            st.callback_promised = True        # owed until the caller takes or turns down the offer
        if st.completed and kind != "interest":
            return ""
        if st.offers_made >= _MAX_OFFERS:
            return "" if post_hoc else P.phrase(self.language, "no_info_plain")
        st.offers_made += 1
        st.offer_need = self._offer_topic()
        if kind == "interest" and self.wf.next_step == "book":
            st.awaiting = "offer_booking"
            return P.phrase(self.language, "offer_booking_plain")
        st.awaiting = "offer_message"
        return P.phrase(self.language, "offer_callback")

    def note_heard(self, text: str, *, interrupted: bool, said: str | None = None) -> None:
        """What the caller actually heard of the last reply, as the voice pipeline reports it.

        The engine plans a reply before it is played; a reply cut short by the caller was recorded
        whole. A question the caller never heard is not waiting for an answer: an interrupted "...we
        offer X, Y and Z. Shall I book?" armed an offer, and the caller's next "yes, and the price?"
        would have been taken as consent to it. ``said`` is the reply as it was sent to the voice
        (the worker rewrites currency), which is what ``text`` is a prefix of.
        """
        st = self.state
        full = " ".join((said or " ".join(self._reply) or st.last_spoken or "").split())
        if not interrupted or not full:
            return
        heard = " ".join((text or "").split())
        if heard and not full.startswith(heard[:24]):
            return                                  # not the reply this engine last gave
        question = (PR.sentences(full) or [full])[-1]
        if len(heard) >= len(full) - int(0.3 * len(question)):
            return                                  # the closing question was heard
        if st.awaiting in _CONSENT_AWAITS:
            # A yes/no question the caller did not hear waits for nothing; if they say "okay" or
            # "yes" anyway, it is asked again (st.unheard). A slot question ("your name?") stays
            # open: the answer to it is still the answer. A read-back is asked again whole - "Shall
            # I confirm?" alone asks consent to details the caller never heard - and so is a reply
            # that never played at all ("Done, your appointment is confirmed. Anything else?").
            if st.awaiting == "confirm_details" and st.confirm_line:
                question = st.confirm_line
            elif st.awaiting == "confirm_slot" or not heard:
                question = full
            st.unheard = (st.awaiting, question)
            st.awaiting = None

    def set_language(self, language: str | None, *, chosen: bool = False) -> None:
        """Follow the transcriber's language, unless the caller has asked for one by name.

        Speech recognition runs in the agent's configured language, so it reports that language for
        every turn - including turns the caller spoke in English. Letting it overwrite an explicit
        request would undo the caller's choice on their very next sentence, which is what made them
        ask three times in a row.
        """
        if not language:
            return
        if self._language_chosen and not chosen:
            return
        self.language = P.lang_key(language)
        if chosen:
            self._language_chosen = True

    def snapshot(self) -> tuple:
        """Everything a turn can change, to undo a turn the caller never heard the reply to."""
        return (copy.deepcopy(self.state), self.language, self._language_chosen, self._last_text,
                copy.deepcopy(self.customer))

    def restore(self, snap: tuple) -> None:
        """Back to ``snapshot()``: the caller spoke again before hearing any reply, so the turns
        since then are re-run as one utterance. (Phrase rotation is not rewound: the wording may
        differ from a fresh call; what is decided does not.)"""
        state, self.language, self._language_chosen, self._last_text, customer = snap
        self.state, self.customer = copy.deepcopy(state), copy.deepcopy(customer)

    def outcome(self) -> str:
        if self.state.transferred:
            return "human_transfer"
        if self.state.completed:
            return "completed"
        st = self.state
        if st.active and st.goal != GOAL_LEAD:
            return "abandoned"
        if (st.callback_asked or st.callback_promised) and not (st.goal == GOAL_LEAD and st.completed):
            # Asked for (or accepted) a call back and none was saved: not a handled call. The
            # 2026-09-25 insurance call was reported "handled" after three requests to be contacted.
            return "callback_not_taken"
        return "handled"

    def goal_result(self) -> dict | None:
        if not self.state.goal or self.state.goal == GOAL_FAQ:
            return None
        detail = {"slots": dict(self.state.slots), "booking_id": self.state.booking_id,
                  "failed_attempts": self.state.failed_attempts, "turns": self.state.turns}
        return {"goal_name": self.state.goal, "achieved": self.state.completed, "detail": detail}

    def intent_event(self) -> dict:
        d = self.decision
        return {"intent": d.intent, "routing_strategy": d.strategy, "state": d.state, "goal": self.state.goal,
                "slots_filled": sorted(self.state.slots), "awaiting": self.state.awaiting}

    # ---- the turn --------------------------------------------------------------------
    async def turn(self, utterance: str, *, language: str | None = None,
                   interrupted: bool = False) -> AsyncIterator[str]:
        """Yield the text to speak for this caller turn; ``self.decision`` explains what happened.

        ``interrupted`` means the caller started this utterance while the agent was still speaking
        its previous line: a pause in the caller's sentence split it, so a fragment that adds
        nothing is a continuation, not an unanswered question.
        """
        self.set_language(language)
        st = self.state
        st.turns += 1
        self.decision = Decision(state=st.state)
        self._interrupted = interrupted
        self._reply = []
        # A question asked back to the caller is answered on this turn or not at all.
        pending, st.clarifying = st.clarifying, None
        # English said by a Telugu or Hindi caller comes back in their script ("నో", "థాంక్యూ").
        text = to_english((utterance or "").strip())
        if st.closed:
            # Goodbye or hand-over already spoken and the room is closing: nothing more to say.
            self.decision.kind, self.decision.state = "end", st.state
            return
        if not text:
            async for piece in self._say(P.phrase(self.language, "unknown"), strategy="deterministic",
                                         answer=False):
                yield piece
            return
        if st.turns > self.wf.max_turns and st.active and (
                st.goal != GOAL_LEAD or st.turns > self.wf.max_turns + _CALLBACK_GRACE_TURNS):
            async for piece in self._hand_over("too_many_turns", "handover_trouble"):
                yield piece
            return

        # "Can you say that in English?" - answered before anything else, because a caller who has
        # to ask twice has already lost the thread. Switching here moves the deterministic phrases,
        # the model's instruction and the voice together, so the next sentence is wholly in the new
        # language rather than an English answer read out by a Hindi voice.
        requested = P.language_request(text)
        if requested and requested != self.language:
            self.set_language(requested, chosen=True)
            self.decision.language = requested
            st.clarifying = pending        # the answer can still come, now in the new language
            self._plan_chat()
            return

        intent, _ = classify_intent(text)
        if RQ.wants_more(text):
            st.interest_shown = True      # "I'm thinking of taking a policy": offered a call before they go
        custom_intent = self._custom_intent(text)
        if custom_intent and intent not in (INTENT_REPEAT, INTENT_HUMAN):
            intent = custom_intent
        expecting = self.awaiting_kind() if self.awaiting_kind() in _SLOT_QUESTION else None
        hits = S.extract_all(text, today=self.today, catalogue=self.wf.services, language=self.language,
                             expecting=expecting)
        yes_no = hits.get("yes_no")
        self.decision.intent = intent
        if intent in (INTENT_LEAD, INTENT_HUMAN):
            st.callback_asked = True
        if intent == INTENT_LEAD:
            st.contact_requested = True
        previous_text, self._last_text = self._last_text, text
        # "My dog is not well today" is not an appointment date: a lone relative-date word inside a
        # long utterance with no booking intent is small talk, never a silent slot fill.
        date_hit = hits.get("date")
        if (date_hit is not None and intent == INTENT_UNKNOWN and len(date_hit.raw.split()) == 1
                and len(text.split()) >= 6 and not (set(hits) - {"date", "yes_no"})):
            hits.pop("date")
        if st.active and st.awaiting == "need" and "need" not in hits:
            st.slots["need"] = text

        which_one = st.awaiting == "which_service"
        if which_one:
            st.awaiting = None
        unheard, st.unheard = st.unheard, None
        if unheard and (intent == INTENT_ACK or (yes_no is not None and not set(hits) - {"yes_no"}
                                                   and len(text.split()) <= _BARE_REPLY_WORDS)):
            # They answered a question they never heard (it was cut off): ask it again.
            st.awaiting = unheard[0]
            async for piece in self._say(unheard[1], strategy="state"):
                yield piece
            return

        # 0b. Declining a callback. One the caller never asked for (a hand-over) takes a plain "no";
        # one they did ask for takes an explicit "no thanks" / "don't call" / "వద్దు".
        refusal = (self._declines(text, hits.get("yes_no"))
                   if (st.goal == GOAL_LEAD and st.active and st.awaiting in _LEAD_AWAITS
                       and not any(k in hits for k in ("customer_name", "phone_number"))) else None)
        if refusal == "skip":
            # The caller gave their number and won't give this detail: take the callback without it.
            st.slots[st.awaiting] = _NOT_GIVEN
            st.awaiting = None
            async for piece in self._advance(progress=True, acknowledge=False):
                yield piece
            return
        if refusal == "cancel":
            st.goal, st.state, st.awaiting = GOAL_FAQ, STATE_IDENTIFY, "anything_else"
            st.callback_offered = st.callback_asked = st.callback_promised = st.contact_requested = False
            st.interest_shown = False          # turned down: not offered again before they go
            async for piece in self._say(P.phrase(self.language, "callback_declined"), strategy="deterministic"):
                yield piece
            return

        # 0. The caller answering the question the receptionist asked about a conditional rule.
        # "It's a root canal" on its own is an offer to book; "a regular appointment" on its own
        # starts one. As a reply to "is it a regular appointment or a procedure?", both are the
        # missing half of the policy question, and go back to the same rules.
        if pending and not (expecting and expecting in hits) and self._answers_clarification(text, intent, hits):
            await self._answer_followup(pending, text)
            return

        # 1. Control intents that override everything.
        if intent == INTENT_REPEAT and st.active and "phone_number" in hits:
            # "82477 21404 - can you repeat my number?" (two lines heard as one): the number is the
            # answer. It used to be dropped for the repeat, and the caller was asked for it again.
            self._merge_slots({"phone_number": hits["phone_number"]})
            st.callback_number_confirmed = True
            st.awaiting = None
            prefix = P.phrase(self.language, "number_is", phone=P.speak_phone(st.slots["phone_number"])) + " "
            async for piece in self._advance(prefix, progress=True, acknowledge=False):
                yield piece
            return
        if intent == INTENT_REPEAT:
            st.clarifying = pending        # "say that again" replays the question; it is still open
            low = text.lower()
            if st.slots.get("phone_number") and any(w in low for w in _PHONE_WORDS):
                # "Can you repeat my number?" -> read it back and let the caller confirm it.
                phone = st.slots["phone_number"]
                async for piece in self._say(P.phrase(self.language, "confirm_phone", phone=P.speak_phone(phone)),
                                             record=False):
                    yield piece
                return
            # "Say that again" replays the content, not the apology that happened to precede it.
            last = P.undecorate(st.last_answer or st.last_spoken)
            async for piece in self._say(P.phrase(self.language, "repeat",
                                                  last=last or P.phrase(self.language, "unknown")),
                                         record=False):
                yield piece
            return
        if (intent == INTENT_ACK and st.awaiting is None and not st.active and st.model_asked
                and _bare(text) not in _THINKING):
            # The model asked something the engine does not track ("would you like to hear about
            # the Gold plan?"): a yes goes back to it. Silence here was dead air after a question.
            self._plan_chat()
            return
        if intent == INTENT_ACK and st.active and st.awaiting is None and (
                self._goal().missing(st.slots) or (st.state == STATE_CONFIRM and st.confirm_line)):
            # A task is open and nothing is awaited (its question was cut off): ask it again, never
            # leave "okay" in silence.
            async for piece in self._advance(progress=True, acknowledge=False):
                yield piece
            return
        if (intent == INTENT_ACK and st.awaiting in _SLOT_QUESTION
                and not (st.last_spoken or "").rstrip().endswith("?")):
            # The detail is awaited but its question was never said aloud: say it.
            async for piece in self._say(self._question_for(st.awaiting), strategy="state"):
                yield piece
            return
        if intent == INTENT_ACK and (
                st.awaiting not in ("confirm_details", "confirm_slot", "anything_else", "offer_booking",
                                    "offer_message", "confirm_callback_number")
                or (st.awaiting in ("offer_booking", "offer_message") and not hits.get("yes_no"))):
            # The caller is listening ("okay", "hmm"): nothing to answer; wait for what comes next.
            self.decision.kind, self.decision.strategy, self.decision.state = "say", "deterministic", st.state
            return
        if intent == INTENT_HUMAN:
            async for piece in self._hand_over(_ASKED_FOR_PERSON, "handover_person"):
                yield piece
            return
        if intent == INTENT_GREETING and st.awaiting and _bare(text) in _HELLO_ONLY:
            # The caller heard silence and is checking the line; the question is still open.
            st.clarifying = pending
            question = P.undecorate(st.last_spoken)
            line = P.phrase(self.language, "still_here") + (" " + question if question else "")
            async for piece in self._say(line, strategy="state", record=False):
                yield piece
            return

        # 2. Pending confirmations.
        if intent == INTENT_ACK and yes_no is None:
            yes_no = S.SlotHit("yes_no", "yes", 0.7, text)
        if st.awaiting == "confirm_details":
            async for piece in self._on_confirm_details(yes_no, hits, intent):
                yield piece
            return
        if st.awaiting == "fix_detail":
            st.awaiting = None
            merged = self._merge_slots(self._custom_hits(text, hits))
            if merged or any(k in st.slots and k != "yes_no" for k in hits):
                async for piece in self._confirm_details():
                    yield piece
            else:
                st.awaiting = "fix_detail"
                async for piece in self._say(P.phrase(self.language, "reask",
                                                       question=P.phrase(self.language, "which_detail")),
                                             strategy="state"):
                    yield piece
            return
        if st.awaiting == "confirm_slot":
            async for piece in self._on_confirm_slot(yes_no, hits):
                yield piece
            return
        if st.awaiting in ("offer_booking", "offer_message") and self._asks_at_offer(text, intent):
            # "Yes - and what does the gold plan cover?", "are you open tomorrow?": a question at an
            # offer is answered; it is not consent to a booking. The yes held over from the offer and
            # the date in the question used to start one. A clear yes to a call back is kept: the
            # callback starts, and the answer carries the name question after it.
            if (st.awaiting == "offer_message" and yes_no is not None and yes_no.value == "yes"
                    and yes_no.confidence >= _SURE_YES and not st.bye_offer_need):
                self._accept_callback(text, previous_text)
                missing = [s for s in self._goal().missing(st.slots) if s != "need"]
                st.awaiting = missing[0] if missing else None   # the name, asked after the answer
            else:
                st.awaiting = None
        timed = self._names_a_time(text, hits)
        if st.awaiting in ("offer_booking", "offer_message") and yes_no is None:
            bare = _bare(text)
            words = bare.split()
            declines = [d for d in _OFFER_DECLINES
                        if d in f" {bare} " and not (timed and d in _TIME_DECLINES)]
            if RQ.refuses_contact(text) or declines:
                yes_no = S.SlotHit("yes_no", "no", 0.85, text)
            elif (words and len(words) <= 3 and not _NOT_ACCEPTING.search(bare.replace("why not", ""))
                  and (all(w in _ACCEPT_WORDS or w in _ACCEPT_FILLERS for w in words)
                       and any(w in _ACCEPT_WORDS for w in words)
                       or any(p in bare for p in _ACCEPTS_OFFER))):
                yes_no = S.SlotHit("yes_no", "yes", 0.85, text)
        if st.awaiting in ("offer_booking", "offer_message") and yes_no is None and not hits and \
                len(text.split()) <= 2 and intent in (INTENT_UNKNOWN, INTENT_FAQ):
            if self._interrupted:
                # "దెన్", "మీరు" said over the agent - a fragment carries no answer; the offer stays open.
                self.decision.kind, self.decision.strategy, self.decision.state = "say", "deterministic", st.state
                return
            # A short reply that is not an answer: the offer again, never silence. Not recorded,
            # so a second fragment still finds the offer (not the apology) to ask again.
            question = next((s for s in reversed(PR.sentences(st.last_spoken or "")) if s.endswith("?")),
                            "") or P.phrase(self.language, "anything_else")
            async for piece in self._say(P.phrase(self.language, "reask", question=question),
                                         strategy="state", record=False):
                yield piece
            return
        if st.awaiting in ("offer_message", "offer_booking") and intent == INTENT_BYE and not (
                yes_no is not None and yes_no.confidence >= _SURE_YES):
            # "Okay thanks, bye" to "shall our team call you?" is a goodbye, not consent - at every
            # offer, the "before you go" ones included - and turns the call back down; the owed
            # promise, if any, is settled. "Okay, thanks" alone is not a goodbye: in Indian English
            # it often means "yes, please".
            yes_no = None
            st.callback_promised = False
            st.offers_declined += 1
            if not st.bye_offer_need:
                st.awaiting = None
        if st.awaiting == "offer_message" and (intent in (INTENT_BOOK, INTENT_RESCHEDULE, INTENT_CANCEL)
                                               or self._custom_intent(text)):
            st.awaiting = None      # "yeah, I want to order chicken" is an order, not a yes to the offer
        if st.awaiting == "offer_booking":
            st.awaiting = None
            refused = yes_no is not None and yes_no.value == "no"       # "no, not today" names a day
            if not refused and ((yes_no and yes_no.value == "yes") or intent == INTENT_BOOK
                                or any(k in hits for k in ("date", "time"))):
                self._start_goal(GOAL_BOOK)
                self._merge_slots(hits)
                async for piece in self._advance(progress=True):
                    yield piece
                return
            if yes_no and yes_no.value == "no" and intent in (INTENT_UNKNOWN, INTENT_ACK):
                # A plain no. "No, just call me back" / "no, I want to cancel" is handled below.
                st.offers_declined += 1
                st.awaiting = "anything_else"
                async for piece in self._say(P.phrase(self.language, "anything_else"), strategy="deterministic"):
                    yield piece
                return
            # Anything else falls through and is handled on its own merits.
        if st.awaiting == "confirm_callback_number" and (
                intent not in (INTENT_BYE, INTENT_THANKS) or hits.get("yes_no") or "phone_number" in hits):
            # "No thanks" / "yes, thank you" answer the question; a bare "thanks, bye" leaves.
            # Only an explicit answer counts: "hmm" or a Telugu "ఆ" (often "huh?") is not consent to
            # call a number the caller never said.
            said = hits.get("yes_no")
            st.awaiting = None
            if "phone_number" in hits:
                self._merge_slots(hits)                 # "no, call 98480 ..." - their own number
                st.callback_number_confirmed = True
            elif said and said.value == "yes":
                st.callback_number_confirmed = True
            elif said and said.value == "no" or st.asked.get("confirm_callback_number", 0) >= 1:
                # Not that number (or still unclear after one re-ask): ask for the right one, and
                # never fall back to the caller-ID number later in the call.
                st.slots.pop("phone_number", None)
                self.customer.pop("phone_number", None)
            else:
                st.asked["confirm_callback_number"] = st.asked.get("confirm_callback_number", 0) + 1
                st.awaiting = "confirm_callback_number"
                async for piece in self._say(P.phrase(self.language, "reask",
                                                       question=self._callback_number_question()),
                                             strategy="state"):
                    yield piece
                return
            async for piece in self._advance(progress=True):
                yield piece
            return
        if st.awaiting == "offer_message":
            st.awaiting = None
            at_bye = st.bye_offer_need
            if at_bye:
                st.bye_offer_need = ""              # offered once; never again this call
            refused = yes_no is not None and yes_no.value == "no"
            if ((yes_no and yes_no.value == "yes") or intent == INTENT_LEAD
                    or any(k in hits for k in ("customer_name", "phone_number")) or (timed and not refused)):
                # A yes - or the name or number itself, given straight away, or when to call
                # ("later in the evening", "సాయంత్రం ఆరు తర్వాత"): the team is told the time.
                self._accept_callback(text, previous_text, at_bye=at_bye)
                if timed and not refused:
                    need = st.slots.get("need") or ""
                    st.slots["need"] = (need + " / " if need else "") + f'Preferred time: "{text}"'
                self._merge_slots({k: v for k, v in hits.items() if k not in ("date", "time")})
                async for piece in self._advance(progress=True):
                    yield piece
                return
            if at_bye and ((yes_no and yes_no.value == "no") or intent in (INTENT_BYE, INTENT_THANKS)):
                # "Nothing has been booked" only when a booking is still open - never after one.
                async for piece in self._close_honestly("bye_incomplete" if st.active and st.goal != GOAL_LEAD
                                                        else "bye_no_callback"):
                    yield piece
                return
            if yes_no and yes_no.value == "no":
                # After the model said the team would call, a no is answered in so many words: the
                # caller must not leave believing a call is coming.
                line = "callback_declined" if st.callback_promised else "anything_else"
                st.callback_promised, st.offer_need = False, None
                st.offers_declined += 1
                st.awaiting = "anything_else"
                async for piece in self._say(P.phrase(self.language, line), strategy="deterministic"):
                    yield piece
                return
            # Anything else falls through and is handled on its own merits.
        if st.awaiting == "anything_else":
            acknowledged = (intent == INTENT_ACK and st.asked.get("anything_else_ack", 0) >= 1
                            and not (yes_no and yes_no.confidence >= _SURE_YES))
            plain_no = (yes_no and yes_no.value == "no" and not _asks_something(text, intent, hits)
                        and not any(m in text.lower() for m in _MORE_TO_SAY))
            if (plain_no or intent in (INTENT_BYE, INTENT_THANKS)
                    or _says_nothing_more(text) or acknowledged):
                last_offer = self._offer_before_goodbye()
                if last_offer:
                    async for piece in self._say(last_offer, strategy="state"):
                        yield piece
                    return
                async for piece in self._goodbye():
                    yield piece
                return
            if (yes_no and yes_no.value == "yes" and intent in (INTENT_ACK, INTENT_UNKNOWN)
                    and not set(hits) - {"yes_no"} and len(text.split()) <= _BARE_REPLY_WORDS):
                # "Okay" usually answers the sentence before the question, so the question is asked
                # again (once); a second "okay" is a polite goodbye. A bare "yes" ("haan" too) means
                # the question is coming. Either way it stays open, so "no" still ends the call.
                listening = intent == INTENT_ACK and yes_no.confidence < _SURE_YES
                if listening:
                    st.asked["anything_else_ack"] = st.asked.get("anything_else_ack", 0) + 1
                line = P.phrase(self.language, "anything_else" if listening else "what_else")
                async for piece in self._say(line, strategy="deterministic"):
                    yield piece
                return
            st.awaiting = None
            # fall through: the caller said what else they want

        # 3. Small talk when nothing else is going on.
        if intent == INTENT_BYE:
            if st.active:
                missing = self._goal().missing(st.slots)
                unconfirmed = st.awaiting == "confirm_callback_number"
                if (st.goal == GOAL_LEAD and ("phone_number" in missing or unconfirmed)
                        and not st.number_asked_at_bye and not st.callback_offered):
                    # They asked to be called back and are leaving before saying where (or before
                    # confirming the caller-ID number): a callback nobody can place is a promise
                    # nobody keeps. Ask once; a second goodbye ends.
                    st.number_asked_at_bye = True
                    question = (self._callback_number_question() if unconfirmed
                                else self._question_for("phone_number"))
                    st.awaiting = "confirm_callback_number" if unconfirmed else "phone_number"
                    async for piece in self._say(P.phrase(self.language, "before_you_go", question=question),
                                                 strategy="state"):
                        yield piece
                    return
                if (st.goal != GOAL_LEAD and st.bye_offer_need is None and st.callback_number_confirmed
                        and st.slots.get("phone_number")):
                    # Leaving an unfinished booking after giving their own number: a receptionist
                    # would offer to have someone call back and finish it - once.
                    st.bye_offer_need = self._handover_need("left_unfinished")
                    st.awaiting = "offer_message"
                    line = P.phrase(self.language, "offer_callback_at_bye",
                                    phone=P.speak_phone(st.slots["phone_number"]))
                    async for piece in self._say(line, strategy="state"):
                        yield piece
                    return
                # The caller is leaving mid-task: never hand them over, close politely and say
                # plainly that nothing was booked - or, for a callback, that nothing was passed on.
                st.state, st.awaiting = STATE_CLOSE, None   # the goal stays: it is reported as abandoned
                if st.goal == GOAL_LEAD:
                    closing = "bye_no_number" if "phone_number" in missing else "bye_no_callback"
                else:
                    closing = "bye_incomplete"
                async for piece in self._say(P.phrase(self.language, closing), strategy="deterministic"):
                    yield piece
                self.decision.kind, self.decision.end_call = "end", True
                st.closed = True
                return
            last_offer = self._offer_before_goodbye()
            if last_offer:
                async for piece in self._say(last_offer, strategy="state"):
                    yield piece
                return
            async for piece in self._goodbye():
                yield piece
            return
        if intent == INTENT_THANKS:
            tail = (self._callback_number_question() if st.awaiting == "confirm_callback_number"
                    else self._pending_question())
            if not tail and not st.active and st.awaiting is None:
                st.awaiting = "anything_else"     # "You're welcome. Anything else?" waits for the answer
            async for piece in self._say(P.phrase(self.language, "thanks") if not tail else
                                         P.phrase(self.language, "resume", question=tail)):
                yield piece
            return
        if intent == INTENT_GREETING and not st.active and not hits:
            async for piece in self._say(P.phrase(self.language, "greeting")):
                yield piece
            return

        if (intent == INTENT_LEAD and st.goal == GOAL_LEAD and st.active
                and st.awaiting in ("customer_name", "phone_number")
                and not any(k in hits for k in ("customer_name", "phone_number"))):
            # "Take my details, it's about Gold life insurance" while the name is being asked: the
            # team hears what it was about, and the caller is asked again plainly - not "sorry, I
            # didn't catch that".
            need = st.slots.get("need") or ""
            if text not in need:
                st.slots["need"] = (need + " / " + text).strip(" /")
            before, after = RQ.split_at_request(text)
            rest = S.extract_all(before, today=self.today, catalogue=self.wf.services,
                                 language=self.language, expecting=st.awaiting) if before else {}
            name = rest.get("customer_name")
            if name is not None and name.confidence < 0.9 and ("service" in rest or RQ.names_a_topic(before)):
                rest = {}           # "Gold plan, take my details": the topic, not the caller's name
            if st.awaiting not in rest and after:
                rest = S.extract_all(after, today=self.today, catalogue=self.wf.services, language=self.language)
            if st.awaiting in rest:
                # "Satwik andi, take my details": the name is right there.
                self._merge_slots({st.awaiting: rest[st.awaiting]})
                async for piece in self._advance(progress=True):
                    yield piece
                return
            if not st.asked.get("lead_request"):
                st.asked["lead_request"] = 1
                async for piece in self._say(self._question_for(st.awaiting), strategy="state"):
                    yield piece
                return
            # Said again without the detail: the ordinary re-ask, which gives up after its limit.
            async for piece in self._advance(progress=False):
                yield piece
            return

        # 4. Goal selection and slot filling.
        if intent == INTENT_LEAD and st.active and st.goal != GOAL_LEAD and (
                (expecting and expecting in hits)
                or (("?" in text or self._is_question(text)) and _keyword_intent(text)[0] != INTENT_LEAD)):
            # "You can call me Ravi" answers "May I have your name?"; it is not a request to be
            # called back. Switching goals here threw away the booking being collected. Nor is a
            # question about it ("Did you note my number?"), unless it asks for the call itself.
            intent = INTENT_UNKNOWN
            self.decision.intent = intent
        if (intent in (INTENT_UNKNOWN, INTENT_FAQ) and self.wf.next_step == "callback" and not st.active
                and RQ.wants_to_buy(text) and "?" not in text
                and not any(w in f" {text.lower()} " for w in _ADVICE_QUESTION)):
            # "I want to buy the gold plan": the caller is ready, and an advisor calls to arrange it -
            # the same as asking for an appointment here. It used to depend on an offer being left.
            intent = INTENT_BOOK
            self.decision.intent = intent
        if (intent == INTENT_BOOK and self.wf.next_step == "callback" and not st.active
                and any(w in f" {text.lower()} " for w in _ADVICE_QUESTION)):
            # "I want to take a health policy - what would you suggest?" at an insurer: answered, with
            # the advisor's call offered after the answer - not "your name?" in reply to a question.
            st.interest_shown = True
            async for piece in self._answer_question(text, hits):
                yield piece
            return
        goal_intents = {INTENT_BOOK: GOAL_BOOK, INTENT_RESCHEDULE: GOAL_RESCHEDULE, INTENT_CANCEL: GOAL_CANCEL,
                        INTENT_LEAD: GOAL_LEAD}
        goal_intents.update({g.name: g.name for g in self.wf.goals.values() if g.custom})
        # A date or time out of the blue ("tomorrow at 4") means a booking; a bare service name does
        # not ("for a root canal" after a question about insurance is about the question).
        implicit_booking = (intent == INTENT_UNKNOWN and not st.active and self.wf.next_step == "book"
                            and any(k in hits for k in ("date", "time")))
        if intent in goal_intents or implicit_booking:
            new_goal = goal_intents.get(intent, GOAL_BOOK)
            if intent == INTENT_BOOK and self.wf.next_step == "callback" and not st.active:
                # No appointment book behind this business: an advisor calls back to arrange it.
                new_goal = GOAL_LEAD
            if new_goal == st.goal == GOAL_LEAD and st.completed:
                # "You'll get back to me, right?" once the request is saved: say so, never save twice.
                st.awaiting = "anything_else"
                line = (P.phrase(self.language, "callback_already_taken",
                                 phone=P.speak_phone(st.slots.get("phone_number", "")))
                        + " " + P.phrase(self.language, "anything_else"))
                async for piece in self._say(line, strategy="deterministic"):
                    yield piece
                return
            if new_goal != st.goal or st.completed:
                # "Book one for my wife too" after a booking is a new booking. It used to be merged
                # into the finished one and handed to free chat: nothing booked, whatever was said.
                self._start_goal(new_goal)
            if new_goal == GOAL_LEAD and not st.slots.get("need"):
                need = self._lead_need(text, previous_text)
                if need:
                    st.slots["need"] = need
            if self.wf.goals[new_goal].custom:
                self._seed_text_slot(text)
        hits = self._custom_hits(text, hits)
        if not st.active and "customer_name" in hits and hits["customer_name"].confidence < 0.8:
            # "నేను గోల్డ్ ప్లాన్ కొనాలనుకుంటున్నాను" (I want to buy the gold plan) was kept as a name
            # from "నేను" (I) and read back to the caller. Only a clear "my name is" counts unasked.
            hits = {k: v for k, v in hits.items() if k != "customer_name"}
        corrected = self._merge_slots(hits)
        if "phone_number" in hits:
            st.callback_number_confirmed = True
        if st.goal == GOAL_LEAD and st.active and any(k in hits for k in ("customer_name", "phone_number")):
            st.callback_asked = True          # giving their details is asking for the call

        if (intent == INTENT_FAQ and not st.active and "service" in hits and self._wants(text)
                and "?" not in text and not _QUESTION_SHAPED.search(text.lower())):
            # "I want health insurance" at an insurer wants it: the product's own name ("insurance")
            # made it a question, and the caller got a description instead of the next step.
            intent = INTENT_UNKNOWN
        if intent == INTENT_FAQ and not (st.active and expecting == "time" and "time" in hits):
            async for piece in self._answer_question(text, hits):
                yield piece
            return

        if (which_one and not st.active and "service" in hits and intent in (INTENT_UNKNOWN, INTENT_ACK)
                and not self._wants(text)):
            # "Sofa sets" after "which one would you like to know about?": tell them about it.
            async for piece in self._answer_question(text, {}):
                yield piece
            return
        if (not st.active and "service" in hits and intent == INTENT_UNKNOWN
                and (self._wants(text) or not self._is_knowledge_question(text))):
            # "Root canal." / "నాకు రూట్ కెనాల్" with nothing going on: a receptionist offers to book it.
            # "Can I return a sofa?" names a service too, and is a question about it - it used to be
            # met with "We do sofa sets. Would you like to book an appointment?"
            service = st.slots.get("service") or hits["service"].value
            async for piece in self._say(self._offer_next_step("offer_booking", service=service),
                                         strategy="deterministic"):
                yield piece
            return
        if not st.active:
            if self._is_knowledge_question(text):
                # A question no keyword matched ("is rescheduling free") still has its answer in
                # the knowledge base; sending it to the model alone is how an agent gets to sound
                # sure about a policy it was never shown.
                async for piece in self._answer_question(text, hits):
                    yield piece
                return
            # Nothing structured to do: let the model talk, with the state in its prompt.
            self._plan_chat()
            return
        if st.awaiting == "phone_number" and "phone_number" not in hits and not self._is_question(text):
            # While a number is being dictated the model stays out of it: a partial or garbled
            # number is asked for again, in full.
            digits = re.sub(r"\D", "", S.digits_from_words(text, self.language) or "")
            if len(digits) >= 3:
                st.asked["phone_number"] = st.asked.get("phone_number", 0) + 1
                async for piece in self._say(P.phrase(self.language, "phone_incomplete"), strategy="state"):
                    yield piece
                return
        if intent == INTENT_UNKNOWN and not (set(hits) - {"yes_no"}) and len(text.split()) >= 4 \
                and (st.awaiting != "phone_number" or self._is_question(text)):
            # Mid-task small talk ("my dog is not well today"): the model answers briefly and the
            # pending question is appended; a short unclear answer is simply asked again. A real
            # question mid-booking ("is there a charge if I move it?") is answered from knowledge.
            if self._is_knowledge_question(text):
                async for piece in self._answer_question(text, hits):
                    yield piece
                return
            self._plan_chat()
            return

        prefix = P.phrase(self.language, "corrected", value=corrected) + " " if corrected else ""
        progress = bool(corrected) or any(k in st.slots and k != "yes_no" for k in hits)
        if self._interrupted and not progress:
            # The caller talked over the agent's question with the rest of their sentence: ask the
            # pending question again plainly, without counting it against them.
            progress = True
        async for piece in self._advance(prefix, progress=progress):
            yield piece

    # ---- goal mechanics ----------------------------------------------------------------
    def _start_goal(self, goal: str) -> None:
        st = self.state
        if st.goal in (None, GOAL_FAQ) and not st.completed:
            # Nothing was booked yet: whatever the caller already mentioned ("root canal", then
            # "Friday" a turn later) belongs to this booking.
            keep = dict(st.slots)
        else:
            keep = {k: v for k, v in st.slots.items() if k in ("customer_name", "phone_number")}
        st.goal, st.state, st.slots, st.asked = goal, STATE_COLLECT, keep, {}
        st.awaiting, st.offered, st.checked_key, st.failed_attempts = None, [], None, 0
        st.completed, st.booking_id, st.found = False, None, {}
        if goal == GOAL_LEAD:
            st.callback_promised = False
        for k, v in self.customer.items():
            st.slots.setdefault(k, v)

    def _merge_slots(self, hits: dict[str, S.SlotHit]) -> str | None:
        """Fill or correct slots from this utterance; returns a spoken value if a slot was corrected."""
        st = self.state
        corrected = None
        for slot, hit in hits.items():
            if slot in ("yes_no",):
                continue
            threshold = 0.5 if st.awaiting == slot else (0.7 if slot == "customer_name" else 0.6)
            if hit.confidence < threshold:
                continue
            old = st.slots.get(slot)
            if old and old != hit.value and st.awaiting != slot:
                corrected = self._speak_value(slot, hit.value)
            st.slots[slot] = hit.value
            if slot in ("date", "time"):
                st.checked_key = None
        return corrected

    def _accept_callback(self, text: str, previous_text: str | None, *, at_bye: str | None = None) -> None:
        """The caller took the offer of a call back: start taking it, with what it was about."""
        st = self.state
        self._start_goal(GOAL_LEAD)
        st.callback_asked = True
        if not st.slots.get("need"):
            offered_about, st.offer_need = st.offer_need, None
            need = at_bye or offered_about or self._lead_need(text, previous_text)
            if need:
                st.slots["need"] = need

    def _offer_before_goodbye(self) -> str | None:
        """The last thing before the call ends, once: a call back the caller heard promised and never
        saved, or - at a business whose next step is a call from the team - a caller who asked about
        a product like a buyer and was never offered one ("never miss a customer")."""
        st = self.state
        if st.goal == GOAL_LEAD and st.completed or st.bye_offer_need is not None:
            return None
        if st.callback_promised:
            st.callback_promised = False
            st.bye_offer_need = self._handover_need("left_unfinished_promise")
            st.awaiting = "offer_message"
            return P.phrase(self.language, "offer_callback_promised")
        if (self.wf.next_step == "callback" and st.interest_shown and st.offers_declined == 0
                and st.offers_made < _MAX_OFFERS):
            st.offers_made += 1
            st.bye_offer_need = "Interested; asked about: " + (st.last_question or self._last_text or "")
            st.awaiting = "offer_message"
            return P.phrase(self.language, "offer_callback_goodbye")
        return None

    @staticmethod
    def _names_a_time(text: str, hits: dict) -> bool:
        """"After 6 pm", "tomorrow", "సాయంత్రం": when to call, said in reply to an offer to call."""
        low = text.lower()
        return any(k in hits for k in ("date", "time")) or any(w in low for w in _DAY_PARTS)

    def _asks_at_offer(self, text: str, intent: str) -> bool:
        """A reply to an offer that is itself a question (answered first; never consent)."""
        return ("?" in text or intent == INTENT_FAQ
                or (intent not in (INTENT_BOOK, INTENT_LEAD) and self._is_knowledge_question(text)))

    @staticmethod
    def _is_question(text: str) -> bool:
        low = text.lower()
        return "?" in text or any(w in low for w in ("what", "which", "when", "where", "how", "can you", "could you",
                                                     "do you", "ఏమిటి", "ఎప్పుడు", "ఎక్కడ", "ఎలా", "క్యా", "कब", "कहाँ",
                                                     "कैसे", "क्या", "kya", "kaise", "kab"))

    @classmethod
    def _is_knowledge_question(cls, text: str) -> bool:
        """A question worth looking up, including the yes/no kind speech recognition hands over
        with no question mark ("is rescheduling free", "can my son come alone").

        Deliberately separate from ``_is_question``: that one also decides whether "can I get a
        root canal" is an offer to book, and widening it would turn booking offers into lookups.
        """
        low = text.lower().strip()
        return cls._is_question(text) or bool(_YES_NO_OPENER.match(low)) or any(
            low.endswith(w) or f"{w} " in low for w in _INDIC_YES_NO) or any(w in low for w in _INFO_REQUEST)

    @staticmethod
    def _wants(text: str) -> bool:
        """"Can I get a root canal" wants one; "can I get a refund on a sofa" asks about the rules."""
        low = f" {text.lower().strip()} "
        return any(w in low for w in _WANTS) and not any(w in low for w in _ABOUT_THE_RULES)

    @classmethod
    def _lead_need(cls, text: str, previous_text: str | None) -> str | None:
        """What the message is about: this utterance if it says more than "call me back", else the
        caller's previous utterance (typically the question we could not answer).

        When that previous line was a question, it goes in as well: "I need those details, get your
        team to call" reached the team on a real call with no word of which details - the term
        life plans the caller had asked about the line before.
        """
        stripped = text.lower()
        for kw in _KEYWORDS[INTENT_LEAD]:
            stripped = stripped.replace(kw, " ")
        content = [w for w in re.findall(r"[\w']+", stripped) if w not in _LEAD_FILLERS]
        asked = previous_text if previous_text and len(previous_text.split()) >= 3 else None
        if content:
            if asked and asked != text and cls._is_knowledge_question(asked):
                return f"{asked} / {text}"
            return text
        return asked

    def _speak_value(self, slot: str, value: str) -> str:
        kind = self._slot_kind(slot)
        if kind == "date":
            return P.speak_date(value, self.language, self.today)
        if kind == "time":
            return P.speak_time(value, self.language)
        if kind == "phone_number":
            return P.speak_phone(value)
        return value

    # ---- declared goals ------------------------------------------------------------
    def _custom_intent(self, text: str) -> str | None:
        """The declared goal whose trigger words match this utterance; the longest match wins, so
        "where is my order" reaches order status rather than order taking."""
        low = " " + text.lower() + " "
        best: tuple[int, str] | None = None
        for goal in self.wf.goals.values():
            if not goal.custom:
                continue
            for kw in goal.intents:
                if kw in low and (best is None or len(kw) > best[0]):
                    best = (len(kw), goal.name)
        return best[1] if best else None

    _SEED_LEAD_WORDS = frozenset(("for", "of", "a", "an", "the", "some", "please", "me", "to", "my", "one", "with"))
    _SEED_TRAIL_WORDS = frozenset(("please", "back", "now", "again", "soon", "later", "today", "tomorrow", "thanks",
                                   "kindly", "asap", "urgently", "me", "us"))

    def _seed_text_slot(self, text: str) -> None:
        """"I want to order chicken biryani": what follows the trigger word already answers the first
        free-text question, so it is filled instead of asked again (English word order only)."""
        goal = self._goal()
        if self.language != P.EN:
            return
        first = next((sp for sp in goal.slots if sp.name in goal.missing(self.state.slots)), None)
        if first is None or first.type not in T.TEXT_TYPES or first.name in self.state.slots:
            return
        low = text.lower()
        starts = [low.find(kw) + len(kw) for kw in goal.intents if kw in low]
        if not starts:
            return
        tail = text[max(starts):].strip(" ,.:;!?")
        words = tail.split()
        while words and words[0].lower().strip(",.") in self._SEED_LEAD_WORDS:
            words.pop(0)
        while words and words[-1].lower().strip(",.!?") in self._SEED_TRAIL_WORDS:
            words.pop()
        cleaned = " ".join(words).strip(" ,.")
        if cleaned and any(ch.isalpha() for ch in cleaned) and len(cleaned) <= T.MAX_TEXT_CHARS:
            self.state.slots[first.name] = cleaned

    def _slot_kind(self, slot: str | None) -> str | None:
        """The built-in extractor name behind a slot ("phone_number"...), or the declared type."""
        if not slot:
            return None
        goal = self.wf.goals.get(self.state.goal or "")
        spec = goal.spec(slot) if goal and goal.custom else None
        if spec is None:
            return slot
        return T.canonical_slot_name(spec) or spec.type

    def awaiting_kind(self) -> str | None:
        """What kind of answer the agent is waiting for (used for endpointing and bare answers)."""
        aw = self.state.awaiting
        if aw in ("confirm_details", "confirm_slot", "anything_else", "fix_detail", "offer_booking"):
            return aw
        return self._slot_kind(aw)

    def _custom_hits(self, text: str, hits: dict[str, S.SlotHit]) -> dict[str, S.SlotHit]:
        """Map extractor hits onto a declared goal's slot names and add its typed-slot hits."""
        goal = self.wf.goals.get(self.state.goal or "")
        if goal is None or not goal.custom:
            return hits
        out = dict(hits)
        for spec in goal.slots:
            builtin = T.canonical_slot_name(spec)
            if builtin:
                hit = hits.get(builtin)
                if hit is not None and spec.name != builtin:
                    out[spec.name] = S.SlotHit(slot=spec.name, value=hit.value, confidence=hit.confidence, raw=hit.raw)
                continue
            if spec.type == "text" and self.state.awaiting != spec.name:
                continue
            hit = T.extract_custom(text, spec, language=self.language, awaiting=self.state.awaiting == spec.name)
            if hit is not None:
                out[spec.name] = hit
        return out

    def _question_for(self, slot: str) -> str:
        goal = self.wf.goals.get(self.state.goal or "")
        spec = goal.spec(slot) if goal and goal.custom else None
        if spec is not None:
            text = spec.question_for(self.language)
            if text:
                return text
            builtin = T.canonical_slot_name(spec)
            if builtin == "phone_number":
                return P.phrase(self.language, "ask_phone_plain")   # no "booking" wording for other roles
            if builtin in _SLOT_QUESTION:
                return P.phrase(self.language, _SLOT_QUESTION[builtin])
            return P.phrase(self.language, "ask_generic", field=slot.replace("_", " "))
        if slot == "phone_number" and self.state.goal == GOAL_LEAD:
            return P.phrase(self.language, "ask_callback_number")
        return P.phrase(self.language, _SLOT_QUESTION.get(slot, "ask_need"))

    def _render_lines(self, template: str, *, spoken: bool = True) -> str:
        """Render a spoken template, dropping any sentence whose placeholder has no value.

        A tenant writes one template for the best case ("Order {order_id} arrives in {eta} minutes")
        without knowing which fields their system returns; a sentence with a blank in it would be
        read out as a gap, so it is left unsaid instead.
        """
        out = []
        for sentence in _SENTENCE_SPLIT.split(template):
            if not sentence.strip():
                continue
            placeholders = _PLACEHOLDER_RE.findall(sentence)
            if placeholders and not all(self._slot_value(name) for name in placeholders):
                continue
            out.append(self._render(sentence, spoken=spoken))
        return " ".join(x for x in out if x).strip()

    def _slot_value(self, key: str) -> str:
        return str(self.state.slots.get(key) or self.state.found.get(key) or "")

    def _render(self, template: str, *, spoken: bool = True) -> str:
        """Fill "{slot}" placeholders with slot values (spoken form for what the caller hears, raw
        values for tool arguments); unknown placeholders become blank."""
        class _Spoken(dict):
            def __missing__(inner, key):  # noqa: N805
                value = self.state.slots.get(key) or self.state.found.get(key)
                if not value:
                    return ""
                return self._speak_value(key, str(value)) if spoken else str(value)

        try:
            return template.format_map(_Spoken()).strip()
        except (ValueError, IndexError):
            return template

    def _custom_confirm_text(self, goal) -> str:
        template = goal.confirm.get(self.language) or goal.confirm.get("en-IN")
        if template:
            rendered = self._render_lines(template)
            if rendered:
                return rendered
        details = ", ".join(f"{sp.name.replace('_', ' ')}: {self._speak_value(sp.name, self.state.slots[sp.name])}"
                            for sp in goal.slots if self.state.slots.get(sp.name))
        return P.phrase(self.language, "confirm_generic", details=details)

    def _custom_success_text(self, goal, out: dict) -> str:
        template = goal.success.get(self.language) or goal.success.get("en-IN")
        if not template:
            return P.phrase(self.language, "done_generic")
        merged = dict(self.state.slots)
        merged.update({k: str(v) for k, v in out.items() if isinstance(v, (str, int, float))})
        saved = self.state.slots
        try:
            self.state.slots = merged
            return self._render_lines(template) or P.phrase(self.language, "done_generic")
        finally:
            self.state.slots = saved

    def _pending_question(self) -> str | None:
        st = self.state
        if not st.active:
            return None
        missing = self._goal().missing(st.slots)
        if missing:
            return self._question_for(missing[0])
        if st.state == STATE_CONFIRM and st.awaiting is None and st.confirm_line:
            # The read-back was cut off and the caller asked something else: it is still owed.
            st.awaiting = "confirm_details"
            return st.confirm_line
        return None

    def _goal(self):
        return self.wf.goals[self.state.goal]

    async def _advance(self, prefix: str = "", *, progress: bool = True,
                       acknowledge: bool = True) -> AsyncIterator[str]:
        """Ask for the next missing slot, or act when everything is collected.

        ``progress`` is False when this turn filled nothing: only then does the ask count as
        unanswered (a caller who gave their name when asked for a date is not being unclear,
        and a transcript split by a pause must not burn the caller's attempts).
        """
        st = self.state
        goal = self._goal()
        missing = goal.missing(st.slots)
        if missing:
            slot = missing[0]
            st.state = STATE_COLLECT
            unanswered = st.asked.get(slot, 0)
            if not progress and unanswered >= goal.max_asks_per_slot:
                if st.goal == GOAL_LEAD and slot != "phone_number":
                    # A name or a reason we could not catch does not stop the team calling back;
                    # only a missing number does. Carry on without it rather than give up.
                    st.slots[slot] = _NOT_GIVEN if slot == "customer_name" else (self._last_text or _NOT_GIVEN)
                    # Nothing was understood, so no "Got it": just the next question.
                    async for piece in self._advance(prefix, progress=True, acknowledge=False):
                        yield piece
                    return
                async for piece in self._hand_over(f"could not collect {slot}", "handover_trouble"):
                    yield piece
                return
            question = self._question_for(slot)
            if not progress and unanswered >= 1 and not prefix:
                question = P.phrase(self.language, "reask", question=question)
            elif progress and acknowledge and not prefix and st.turns > 1:
                # The caller just told us something and is now being asked the next thing. A person
                # takes receipt of the answer before moving on; a form does not, which is most of
                # why a form sounds like a form. Only on a turn that moved forward - after a
                # mishearing, "Got it" on top of an apology would be worse than saying nothing.
                prefix = P.phrase(self.language, "got_it") + " "
            if not progress or unanswered == 0:
                st.asked[slot] = unanswered + 1
            st.awaiting = slot
            async for piece in self._say(prefix + question, strategy="state"):
                yield piece
            return
        st.awaiting = None
        if goal.lookup_tool and not st.found:
            found = False
            async for piece, found in self._lookup_booking(goal.lookup_tool, prefix):  # noqa: B007
                if piece:
                    yield piece
            if not found:
                return
            prefix = ""
        if st.goal in (GOAL_BOOK, GOAL_RESCHEDULE):
            async for piece in self._check_availability(prefix):
                yield piece
        elif st.goal == GOAL_CANCEL:
            st.state = STATE_CONFIRM
            st.awaiting = "confirm_details"
            lang = self.language
            text = P.phrase(lang, "confirm_cancel", service=st.found.get("service") or "appointment",
                            date=P.speak_date(st.found.get("date", ""), lang, self.today),
                            time=P.speak_time(st.found.get("time", ""), lang))
            st.confirm_line = text
            async for piece in self._say(prefix + text, strategy="tool"):
                yield piece
        elif st.goal == GOAL_LEAD:
            phone = st.slots.get("phone_number")
            if phone and phone == self.customer.get("phone_number") and not st.callback_number_confirmed:
                # The number came from caller ID, not from the caller.
                st.awaiting = "confirm_callback_number"
                async for piece in self._say(prefix + self._callback_number_question(), strategy="state"):
                    yield piece
                return
            async for piece in self._act(prefix):
                yield piece
        elif goal.custom:
            async for piece in self._confirm_details(prefix):
                yield piece

    async def _lookup_booking(self, tool: str, prefix: str = "") -> AsyncIterator[tuple[str, bool]]:
        """Find the booking a cancel/reschedule refers to; yields (text, found) pairs."""
        st = self.state
        st.state = STATE_CHECK
        args = {"phone": st.slots.get("phone_number", "")}
        if st.slots.get("booking_id"):
            args["booking_id"] = st.slots["booking_id"]
        result = None
        async for piece, result in self._run_with_ack(tool, args, prefix):  # noqa: B007
            if piece:
                yield piece, False
        out = (result or {}).get("output") or {}
        if (result or {}).get("status") != "succeeded":
            async for piece in self._tool_failed():
                yield piece, False
            return
        if not out.get("found") or not out.get("booking_id"):
            st.slots.pop("booking_id", None)
            st.goal, st.state, st.awaiting = GOAL_FAQ, STATE_IDENTIFY, self._offer_awaiting()
            async for piece in self._say(self._offer_line("no_upcoming"), strategy="tool"):
                yield piece, False
            return
        st.found = {"booking_id": out["booking_id"], "date": out.get("date", ""),
                    "time": _tool_time_to_hhmm(out.get("slot", "")) or out.get("slot", ""),
                    "service": out.get("service") or "", "patient_name": out.get("patient_name") or ""}
        st.slots["booking_id"] = out["booking_id"]
        st.booking_id = out["booking_id"]
        yield "", True

    async def _check_availability(self, prefix: str = "") -> AsyncIterator[str]:
        st = self.state
        date, hhmm = st.slots["date"], st.slots["time"]
        key = f"{date}|{hhmm}"
        if st.checked_key == key:
            async for piece in self._confirm_details(prefix):
                yield piece
            return
        st.state = STATE_CHECK
        result = None
        service = st.slots.get("service") or st.found.get("service", "")
        async for piece, result in self._run_with_ack("check_availability",  # noqa: B007
                                                       {"date": date, "service": service,
                                                        "slot": _slot_to_tool_time(hhmm)}, prefix):
            if piece:
                yield piece
        out = (result or {}).get("output") or {}
        if (result or {}).get("status") != "succeeded":
            async for piece in self._tool_failed():
                yield piece
            return
        free = [_tool_time_to_hhmm(s) or s for s in out.get("slots") or []]
        if out.get("available") or hhmm in free:
            st.checked_key = key
            async for piece in self._confirm_details():
                yield piece
            return
        if free:
            st.offered = free[:3]
            st.awaiting = "confirm_slot"
            spoken = [P.speak_time(t, self.language) for t in st.offered]
            async for piece in self._say(P.phrase(self.language, "slot_taken", time=P.speak_time(hhmm, self.language),
                                                   slots=P.join_list(spoken, self.language)), strategy="tool"):
                yield piece
            return
        st.slots.pop("time", None)
        st.slots.pop("date", None)
        st.awaiting = "date"
        st.asked["date"] = st.asked.get("date", 0) + 1
        spoken_date = P.speak_date(date, self.language, self.today)
        async for piece in self._say(P.phrase(self.language, "no_slots", date=spoken_date), strategy="tool"):
            yield piece

    async def _confirm_details(self, prefix: str = "") -> AsyncIterator[str]:
        st = self.state
        if st.goal == GOAL_RESCHEDULE and st.found:
            lang = self.language
            st.state, st.awaiting = STATE_CONFIRM, "confirm_details"
            text = P.phrase(lang, "confirm_move", service=st.found.get("service") or "appointment",
                            old_date=P.speak_date(st.found.get("date", ""), lang, self.today),
                            old_time=P.speak_time(st.found.get("time", ""), lang),
                            date=P.speak_date(st.slots["date"], lang, self.today),
                            time=P.speak_time(st.slots["time"], lang))
            st.confirm_line = text
            async for piece in self._say(prefix + text, strategy="state"):
                yield piece
            return
        goal = self._goal()
        if not goal.confirm_before_action:
            async for piece in self._act(prefix):
                yield piece
            return
        st.state = STATE_CONFIRM
        st.awaiting = "confirm_details"
        if goal.custom:
            st.confirm_line = self._custom_confirm_text(goal)
            async for piece in self._say(prefix + st.confirm_line, strategy="state"):
                yield piece
            return
        text = P.phrase(self.language, "confirm_details", service=st.slots.get("service", ""),
                        name=st.slots.get("customer_name", ""),
                        date=P.speak_date(st.slots["date"], self.language, self.today),
                        time=P.speak_time(st.slots["time"], self.language))
        st.confirm_line = text
        async for piece in self._say(prefix + text, strategy="state"):
            yield piece

    async def _on_confirm_details(self, yes_no, hits, intent) -> AsyncIterator[str]:
        st = self.state
        if yes_no and yes_no.value == "yes" and not any(k in hits for k in ("date", "time", "service")):
            st.awaiting = None
            async for piece in self._act():
                yield piece
            return
        corrected = self._merge_slots(hits)
        gave_details = any(k != "yes_no" for k in hits)
        if corrected or (yes_no and yes_no.value == "no" and gave_details):
            st.awaiting = None
            prefix = P.phrase(self.language, "corrected", value=corrected) + " " if corrected else ""
            async for piece in self._advance(prefix):
                yield piece
            return
        if yes_no and yes_no.value == "no" and self._goal().custom:
            st.awaiting = "fix_detail"
            async for piece in self._say(P.phrase(self.language, "which_detail"), strategy="state"):
                yield piece
            return
        if yes_no and yes_no.value == "no":
            # Which detail is wrong? Reopen the most likely one: time.
            st.awaiting = "time"
            st.slots.pop("time", None)
            st.checked_key = None
            async for piece in self._say(P.phrase(self.language, "ask_time"), strategy="state"):
                yield piece
            return
        if intent in (INTENT_BYE, INTENT_THANKS) and not st.asked.get("confirm_before_bye"):
            # "Thank you, bye" to "shall I confirm?" used to get "Thank you for calling. Goodbye!"
            # with nothing booked - a caller could hang up believing it was. Ask once more.
            st.asked["confirm_before_bye"] = 1
            question = P.undecorate(st.last_spoken)
            async for piece in self._say(P.phrase(self.language, "before_you_go", question=question),
                                         strategy="state", answer=False):
                yield piece
            return
        if intent in (INTENT_CANCEL, INTENT_BYE, INTENT_THANKS):
            async for piece in self._close_honestly("bye_incomplete"):
                yield piece
            return
        # Unwrap first: last_spoken is what was SAID, apology and all, and re-wrapping it makes
        # the apology stack up one layer per turn.
        pending = P.undecorate(st.last_spoken)
        async for piece in self._say(P.phrase(self.language, "reask", question=pending), strategy="state",
                                     answer=False):
            yield piece

    async def _on_confirm_slot(self, yes_no, hits) -> AsyncIterator[str]:
        st = self.state
        chosen = hits.get("time")
        if chosen and chosen.value in st.offered:
            st.slots["time"] = chosen.value
        elif yes_no and yes_no.value == "yes" and st.offered:
            st.slots["time"] = st.offered[0]
        elif chosen:
            st.slots["time"] = chosen.value
        else:
            if "date" in hits:
                st.slots["date"] = hits["date"].value
                st.slots.pop("time", None)
            else:
                st.slots.pop("time", None)
            st.awaiting = None
            st.offered = []
            async for piece in self._advance():
                yield piece
            return
        st.awaiting, st.offered, st.checked_key = None, [], None
        async for piece in self._check_availability():
            yield piece

    async def _act(self, prefix: str = "") -> AsyncIterator[str]:
        """Run the goal's action tool and speak the result."""
        st = self.state
        goal = self._goal()
        st.state = STATE_ACT
        lang = self.language
        if st.goal == GOAL_BOOK:
            args = {"date": st.slots["date"], "slot": _slot_to_tool_time(st.slots["time"]),
                    "patient_phone": st.slots.get("phone_number", ""),
                    "patient_name": st.slots.get("customer_name", ""), "service": st.slots.get("service", "")}
        elif st.goal == GOAL_RESCHEDULE:
            args = {"booking_id": st.slots["booking_id"], "phone": st.slots.get("phone_number", ""),
                    "new_date": st.slots["date"], "new_slot": _slot_to_tool_time(st.slots["time"])}
        elif st.goal == GOAL_CANCEL:
            args = {"booking_id": st.slots["booking_id"], "phone": st.slots.get("phone_number", "")}
        elif st.goal == GOAL_LEAD:
            name = st.slots.get("customer_name", "")
            args = {"caller_name": "" if name == _NOT_GIVEN else name, "phone": st.slots.get("phone_number", ""),
                    "message": st.slots.get("need", "")}
        elif goal.custom:
            if not goal.action_tool:
                # Nothing to call: collecting the details was the goal.
                self._complete()
                st.awaiting = "anything_else" if goal.close_after_goal else None
                st.state = STATE_DONE
                text = self._custom_success_text(goal, {}) + " " + P.phrase(lang, "anything_else")
                async for piece in self._say(text, strategy="state"):
                    yield piece
                return
            args = {k: self._render(v, spoken=False) for k, v in goal.action_args.items()} if goal.action_args else \
                {sp.name: st.slots.get(sp.name, "") for sp in goal.slots}
        else:
            return
        result = None
        async for piece, result in self._run_with_ack(goal.action_tool, args, prefix):  # noqa: B007
            if piece:
                yield piece
        out = (result or {}).get("output") or {}
        ok = (result or {}).get("status") == "succeeded"
        if st.goal == GOAL_BOOK and ok and out.get("confirmed") and out.get("booking_id"):
            st.booking_id = out["booking_id"]
            self._complete()
            text = P.phrase(lang, "booked", date=P.speak_date(st.slots["date"], lang, self.today),
                            time=P.speak_time(st.slots["time"], lang), booking_id=st.booking_id)
        elif st.goal in (GOAL_BOOK, GOAL_RESCHEDULE) and ok and out.get("reason") == "slot_taken":
            free = [_tool_time_to_hhmm(s) or s for s in out.get("slots") or []]
            st.offered, st.awaiting, st.checked_key = free[:3], "confirm_slot", None
            spoken = [P.speak_time(t, lang) for t in st.offered]
            text = P.phrase(lang, "slot_taken", time=P.speak_time(st.slots["time"], lang),
                            slots=P.join_list(spoken, lang))
            async for piece in self._say(text, strategy="tool"):
                yield piece
            return
        elif st.goal == GOAL_RESCHEDULE and ok and (out.get("rescheduled") or out.get("ok")):
            self._complete()
            text = P.phrase(lang, "rescheduled", date=P.speak_date(st.slots["date"], lang, self.today),
                            time=P.speak_time(st.slots["time"], lang))
        elif st.goal == GOAL_CANCEL and ok and (out.get("cancelled") or out.get("ok")):
            self._complete()
            text = P.phrase(lang, "cancelled", date=P.speak_date(st.found.get("date", ""), lang, self.today),
                            time=P.speak_time(st.found.get("time", ""), lang))
        elif st.goal in (GOAL_RESCHEDULE, GOAL_CANCEL) and ok and out.get("reason") in ("not_found",
                                                                                          "booking_not_found"):
            st.slots.pop("booking_id", None)
            st.found = {}
            st.goal, st.state, st.awaiting = GOAL_FAQ, STATE_IDENTIFY, self._offer_awaiting()
            async for piece in self._say(self._offer_line("no_upcoming"), strategy="tool"):
                yield piece
            return
        elif st.goal == GOAL_LEAD and ok and out.get("ok") is not False and not out.get("error"):
            # A tenant's own take_message can answer 200 with {"ok": false}: that is not a saved
            # callback, and the caller must not be told anyone will call.
            self._complete()
            name = (st.slots.get("customer_name") or "").strip()
            name = "" if name == _NOT_GIVEN else name
            text = P.phrase(lang, "lead_taken" if name else "lead_taken_anon", name=name,
                            phone=P.speak_phone(st.slots.get("phone_number", "")))
        elif goal.custom and ok and out.get("ok") is not False and not out.get("error"):
            self._complete()
            text = self._custom_success_text(goal, out)
        else:
            async for piece in self._tool_failed():
                yield piece
            return
        st.awaiting = "anything_else" if goal.close_after_goal else None
        st.state = STATE_DONE
        async for piece in self._say(text + " " + P.phrase(lang, "anything_else"), strategy="tool"):
            yield piece

    def _complete(self) -> None:
        self.state.completed = True
        self.state.callback_promised = False

    async def _tool_failed(self) -> AsyncIterator[str]:
        """The action failed twice (one automatic retry): say so and hand over, never loop."""
        self.state.checked_key = None
        if self.wf.live_transfer:
            async for piece in self._say(P.phrase(self.language, "booking_failed"), strategy="tool",
                                         record=False):
                yield piece
            async for piece in self._transfer("tool_failures"):
                yield piece
            return
        if self.state.goal == GOAL_LEAD:
            async for piece in self._close_honestly("message_failed"):
                yield piece
            return
        async for piece in self._hand_over("tool_failures", "handover_failed_action"):
            yield piece

    def _declines(self, text: str, said) -> str | None:
        """"cancel" when the caller turns the callback down, "skip" when they only won't give the
        detail being asked for, None when this is not a refusal at all.

        Losing a callback the caller wanted costs the business a customer; taking one they did not
        costs one phone call. So once they have given their own number, only an explicit "don't
        call" cancels, and a callback they asked for themselves takes more than a bare "no".
        """
        st = self.state
        low = f" {text.lower().strip()} "
        if any(w in low for w in _DONT_CALL) or RQ.refuses_contact(text) or RQ.cancels_callback(text):
            return "cancel"          # "I don't want the callback anymore", "cancel the callback"
        if st.awaiting == "confirm_callback_number":
            return None          # "no" / "no thanks" to "that number?" is "not that number"
        explicit = any(w in low for w in _DECLINE)
        bare_no = said is not None and said.value == "no"
        if not (explicit or bare_no):
            return None
        if st.slots.get("phone_number") and st.callback_number_confirmed:
            return "skip" if st.awaiting in ("customer_name", "need") else None
        if not st.callback_offered and st.awaiting in ("customer_name", "need"):
            return "skip" if explicit else None    # they asked for the call; "no thanks" is about the name
        # A hand-over the caller never asked for takes a plain "no"; one they asked for in so many
        # words ("take my details") takes "no thanks" or "don't call".
        return "cancel" if explicit or (st.callback_offered and not st.contact_requested) else None

    def _callback_number_question(self) -> str:
        digits = "".join(ch for ch in str(self.state.slots.get("phone_number") or "") if ch.isdigit())
        return P.phrase(self.language, "confirm_callback_number", last4=" ".join(digits[-4:]))

    async def _hand_over(self, reason: str, line: str) -> AsyncIterator[str]:
        """Pass the caller to a person: live, if this business can transfer calls, otherwise by
        taking a callback request the team will see.

        There is no live transfer yet (no SIP REFER). "I'll connect you to a team member, please
        hold" followed by the call ending cut 13 of 144 replayed calls off with nothing recorded.
        A person at the desk would promise a call back instead - and here it is promised only
        once the request is saved (take_message returns a reference).
        """
        st = self.state
        if st.goal == GOAL_LEAD and reason == _ASKED_FOR_PERSON and not self.wf.live_transfer:
            if st.completed:
                # Already saved: say so. It used to answer "I couldn't save your details" and hang up.
                st.awaiting = "anything_else"
                text = (P.phrase(self.language, "callback_already_taken",
                                 phone=P.speak_phone(st.slots.get("phone_number", "")))
                        + " " + P.phrase(self.language, "anything_else"))
                async for piece in self._say(text, strategy="deterministic"):
                    yield piece
                return
            # Still being taken: a person calling back is exactly what it is for - carry on.
            async for piece in self._advance(self._handover_line(line) + " ", progress=True,
                                             acknowledge=False):
                yield piece
            return
        if self.wf.live_transfer:
            if line != "handover_person":
                async for piece in self._say(P.phrase(self.language, "escalate"), strategy="deterministic",
                                             record=False):
                    yield piece
            async for piece in self._transfer(reason):
                yield piece
            return
        if st.goal == GOAL_LEAD:
            # Taking the message is itself not working (too long, or a detail we cannot catch). Save
            # what we have if the number is one the caller gave or confirmed; otherwise close honestly.
            if st.slots.get("phone_number") and st.callback_number_confirmed:
                for slot in self._goal().missing(st.slots):
                    st.slots[slot] = _NOT_GIVEN
                async for piece in self._act():
                    yield piece
                return
            async for piece in self._close_honestly("bye_no_number" if not st.slots.get("phone_number")
                                                    else "bye_no_callback"):
                yield piece
            return
        need = self._handover_need(reason)
        self._start_goal(GOAL_LEAD)
        st.slots["need"] = need
        st.callback_offered = True
        async for piece in self._advance(self._handover_line(line) + " ", progress=True):
            yield piece

    def _handover_line(self, line: str) -> str:
        """The hand-over line; without "if you give me your details" when there is nothing to give."""
        known = not self._goal().missing(self.state.slots)
        return P.phrase(self.language, f"{line}_known" if known else line)

    def _handover_need(self, reason: str) -> str:
        """What the team is told the call was about - in English, for the business to read."""
        st = self.state
        why = {"caller asked for a person": "Asked to speak to a person",
               "too_many_turns": "The call ran long without finishing",
               "tool_failures": "It could not be completed automatically",
               "left_unfinished": "Left before it was finished and asked to be called back",
               "left_unfinished_promise": "Was told the team would call back"}.get(
                   reason, reason.replace("could not collect", "The assistant could not get the")
                                 .replace("_", " "))
        parts = [why]
        if st.goal and st.goal not in (GOAL_FAQ, GOAL_LEAD):
            known = ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in st.slots.items()
                              if k in ("service", "date", "time", "booking_id") and v)
            parts.append(f"Was trying to {st.goal.replace('_', ' ')}" + (f" ({known})" if known else ""))
        if st.last_question and st.last_question != self._last_text:
            parts.append(f'asked about: "{st.last_question}"')
        if self._last_text:
            parts.append(f'last said: "{self._last_text}"')
        return ". ".join(parts)

    def _offer_line(self, key: str) -> str:
        """An offer the business can keep: "or connect you to someone" only where a call can be put
        through; otherwise a message the team will act on."""
        return P.phrase(self.language, key if self.wf.live_transfer else f"{key}_msg")

    def _offer_awaiting(self) -> str | None:
        return None if self.wf.live_transfer else "offer_message"

    async def _close_honestly(self, key: str) -> AsyncIterator[str]:
        st = self.state
        st.state, st.awaiting = STATE_CLOSE, None
        async for piece in self._say(P.phrase(self.language, key), strategy="deterministic"):
            yield piece
        self.decision.kind, self.decision.end_call = "end", True
        st.closed = True

    async def _run_with_ack(self, tool: str, args: dict, prefix: str = ""):
        """Run a tool (one retry on failure); if it is slow, yield an acknowledgement first.

        Yields ``(text, None)`` for things to say while waiting and finally ``("", result)``.
        """
        self.decision.tools_used.append(tool)
        spoken_prefix = False
        result: dict | None = None
        for attempt in (1, 2):
            task = asyncio.ensure_future(self.run_tool(tool, args))
            try:
                result = await asyncio.wait_for(asyncio.shield(task), timeout=self.ack_after_ms / 1000)
            except TimeoutError:
                if not spoken_prefix:
                    ack = (prefix + " " + P.phrase(self.language, "checking")).strip()
                    self.note_spoken(ack, from_model=False)
                    spoken_prefix = True
                    yield ack, None
                try:
                    result = await task
                except Exception:  # noqa: BLE001 - reported as a failed tool below
                    result = {"status": "failed", "error": "exception"}
            except Exception:  # noqa: BLE001
                result = {"status": "failed", "error": "exception"}
            if (result or {}).get("status") == "succeeded" or attempt == 2:
                break
            self.state.failed_attempts += 1
        if prefix and not spoken_prefix:
            self._reply.append(prefix.strip())
            yield prefix.strip(), None
        yield "", result

    # ---- knowledge, chat, endings ----------------------------------------------------
    def _service_list_answer(self, text: str, hits: dict) -> str | None:
        """The catalogue, when the caller asked what we do - not when they named one service."""
        if not self.wf.services or hits.get("service"):
            return None
        low = " " + re.sub(r"[.,!?;:\u0964]", " ", text.lower()) + " "
        # List-shaped: "what services", "సర్వీసెస్ ఏంటి". A singular "service" / "treatment" only with
        # "what", "which" or "tell me": "your service is so slow" and "the treatment was painful" are
        # complaints.
        if not (any(w in low for w in _LIST_WORDS)
                or (any(w in low for w in _ONE_SERVICE_WORDS) and any(q in low for q in _LIST_QUESTION))):
            return None
        if any(w in low for w in _ONE_THING) or any(w in low for w in _FACT_WORDS):
            # "What else comes in that service?", "customer service", "how much is the treatment":
            # a question about one thing. The whole list was read again on a real call (25 s).
            return None
        if self.state.catalogue_said:
            return None                 # heard it already: the knowledge answer sees the question
        self.state.catalogue_said = True
        services = P.join_list(list(self.wf.services)[:_MAX_SPOKEN_SERVICES], self.language, joiner="and")
        tail = self._pending_question()
        if tail:
            return P.phrase(self.language, "services_list", services=services) + " " + \
                P.phrase(self.language, "resume", question=tail)
        # The line ends by offering the next step, so the answer to it must be waited for: a "yes"
        # ("చేయండి") to "shall I book?" used to reach free chat, and nothing was booked or taken.
        return self._offer_next_step("services_are", services=services)

    def _offer_next_step(self, key: str, **fields) -> str:
        """The offer that ends an answer when nothing is under way, and the state that awaits it.

        A clinic books an appointment; an insurer, a showroom or a sales line has an advisor call
        back. Offering an insurance caller "an appointment" and then not waiting for the answer is
        how a caller who said "do it" twice left with nothing taken.
        """
        st = self.state
        if self.wf.next_step == "callback":
            if key == "services_are":
                # After the list, which one - not an advisor call nobody asked for yet - and the
                # one they name is answered (st.awaiting "which_service").
                st.awaiting = "which_service"
                return P.phrase(self.language, "services_are_which", **fields)
            if st.offers_made >= _MAX_OFFERS:
                return P.phrase(self.language, "we_do", **fields)   # offered enough: just the answer
            st.offers_made += 1
            st.awaiting = "offer_message"
            st.offer_need = self._offer_topic()
            return P.phrase(self.language, f"{key}_callback", **fields)
        st.awaiting = "offer_booking"
        return P.phrase(self.language, key, **fields)

    def _static_fact(self, text: str) -> str | None:
        """A configured fact (hours, address, prices) answers without any model or retrieval."""
        low = text.lower()
        for key, words in _FACT_KEYS.items():
            if key in self.wf.facts and any(w in low for w in words):
                tail = self._pending_question()
                return self.wf.facts[key] + (" " + P.phrase(self.language, "resume", question=tail) if tail else "")
        return None

    async def _answer_question(self, text: str, hits: dict) -> AsyncIterator[str]:
        """Answer a question about the business: catalogue, configured fact, or the knowledge base."""
        if len(text.split()) >= 3:
            self.state.last_question = text
        if RQ.wants_more(text):
            self.state.interest_shown = True
        catalogue = self._service_list_answer(text, hits)
        if catalogue is not None:
            # The catalogue is structured configuration. Retrieval used to answer this, and it
            # ranked the tenant's own sentence about what a receptionist can tell you above the
            # sentence that lists the services - the caller was told, three times, that we can
            # provide information about services. Never search for what we already hold.
            async for piece in self._say(catalogue, strategy="deterministic"):
                yield piece
            return
        fact = self._static_fact(text)
        if fact is not None:
            async for piece in self._say(fact, strategy="deterministic"):
                yield piece
            return
        passages = await self._retrieve(search_query(text))
        conditional = G.is_conditional(passages)
        # Only the passage retrieval ranked first is read aloud. Scoring every passage's sentences by
        # shared words let "claim assistance is free" from the price list answer "how do I make a
        # claim", with the claims procedure sitting right there, ranked above it. The model sees all.
        answer = (answer_from_passages(text, passages[:1])
                  if self.language == P.EN and not conditional else None)
        if answer is not None:
            # The FAQ sheet already holds the sentence: read it out, no model round trip.
            tail = self._pending_question()
            if tail:
                answer += " " + P.phrase(self.language, "resume", question=tail)
            elif self.state.interest_shown and not self.state.completed and self.state.offers_made == 0:
                answer += " " + self.follow_up_line("interest", post_hoc=True)
            async for piece in self._say(answer, strategy="knowledge"):
                yield piece
            return
        if passages or self.wf.profile:
            # The model answers like a receptionist would: from the clinic profile and the
            # passages, in the caller's language; it says so when something is not there. When the
            # rules have branches, it asks which applies first.
            self._plan_knowledge_answer(passages, question=text, conditional=conditional)
            return
        # Nothing is known about the business at all (no profile, no knowledge base): say so and
        # offer a message or a person instead of letting the model guess.
        tail = self._pending_question()
        text_out = self._offer_line("no_info")
        if tail:
            text_out += " " + P.phrase(self.language, "resume", question=tail)
        elif not self.state.active:
            self.state.awaiting = self._offer_awaiting()
        async for piece in self._say(text_out, strategy="knowledge"):
            yield piece

    @classmethod
    def _answers_clarification(cls, text: str, intent: str, hits: dict) -> bool:
        """Is this line a reply to the receptionist's question, rather than something new?"""
        low = text.lower().strip()
        if cls._is_knowledge_question(text) and not low.startswith(_FOLLOW_ON):
            return False       # "what are your timings" is a new question and gets its own answer
        if intent in (INTENT_UNKNOWN, INTENT_FAQ):
            return True
        if intent == INTENT_ACK:
            return hits.get("yes_no") is not None      # "yes" / "no" answer it; "hmm" is thinking
        if intent == INTENT_BOOK:
            # "It's a regular appointment" answers it; "book me for Friday" is a request.
            return " book" not in f" {text.lower()}" and not any(k in hits for k in ("date", "time"))
        return False

    async def _answer_followup(self, pending: dict, reply: str) -> None:
        """Plan the answer to a policy question now that the caller has said which case applies.

        Retrieval runs again on the question and the reply together, because the reply usually
        names the branch ("root canal" finds the surgical rule); the rules first handed over are
        kept too, so a reply that matches nothing still gets answered from them.
        """
        question = str(pending.get("question") or "")
        fresh = await self._retrieve(search_query(f"{question} {reply}".strip()))
        passages: list[str] = []
        for passage in fresh + list(pending.get("passages") or []):
            if passage not in passages:
                passages.append(passage)
        self._plan_knowledge_answer(passages, question=question, followup=True)

    async def _retrieve(self, text: str) -> list[str]:
        """Bounded knowledge retrieval; empty when there is no KB, no match, or the lookup failed."""
        if self.search is None:
            return []
        try:
            passages = await self.search(text)
        except Exception:  # noqa: BLE001 - a failed lookup degrades to the deflection, never a crash
            return []
        return [p for p in (passages or []) if isinstance(p, str) and p.strip()]

    def _plan_knowledge_answer(self, passages: list[str], *, question: str = "",
                               conditional: bool = False, followup: bool = False) -> None:
        """The worker phrases the answer with the model from the profile and any passages."""
        self.decision.kind = "llm"
        self.decision.strategy = "knowledge" if passages else "profile"
        self.decision.llm_task = "faq_answer"
        # A reply to a clarifying question keeps one extra passage: the branch the reply named,
        # alongside the rules the question was first answered from.
        self.decision.knowledge = passages[:G.KNOWLEDGE_TOP_K + (1 if followup else 0)]
        self.decision.conditional = conditional and not followup
        self.decision.followup = followup
        self.decision.resume_question = self._pending_question()
        self.decision.state = self.state.state
        self.state.llm_turns += 1
        st = self.state
        st.interest_shown = st.interest_shown or bool(question and RQ.wants_more(question))
        self.decision.offer_after = bool(st.interest_shown and not st.active and not st.completed
                                         and st.offers_made == 0)
        # One question back to the caller at most; its answer comes back here with these rules.
        self.state.clarifying = ({"question": question, "passages": list(self.decision.knowledge)}
                                 if self.decision.conditional else None)

    def _plan_chat(self) -> None:
        """Nothing deterministic applies: the worker asks the model, with the task state (level 6)."""
        self.decision.kind, self.decision.strategy, self.decision.llm_task = "llm", "fast_llm", "chat"
        self.decision.resume_question = self._pending_question()
        self.decision.state = self.state.state
        self.state.llm_turns += 1
        st = self.state
        self.decision.offer_after = bool(st.interest_shown and not st.active and not st.completed
                                         and st.offers_made == 0)

    async def _goodbye(self) -> AsyncIterator[str]:
        self.state.state = STATE_CLOSE
        self.state.awaiting = None
        self.decision.kind, self.decision.end_call = "end", True
        self.state.closed = True
        async for piece in self._say(P.phrase(self.language, "goodbye"), strategy="deterministic"):
            yield piece

    async def _transfer(self, reason: str) -> AsyncIterator[str]:
        st = self.state
        st.state, st.transferred, st.awaiting = STATE_ESCALATE, True, None
        self.decision.kind, self.decision.end_call = "transfer", True
        self.state.closed = True
        self.decision.tools_used.append("transfer_to_human")
        try:
            await self.run_tool("transfer_to_human", {"reason": reason})
        except Exception:  # noqa: BLE001 - the spoken hand-over still happens
            pass
        async for piece in self._say(P.phrase(self.language, "transfer"), strategy="tool"):
            yield piece

    async def _escalate(self, reason: str) -> AsyncIterator[str]:
        self.decision.intent = self.decision.intent or INTENT_UNKNOWN
        async for piece in self._say(P.phrase(self.language, "escalate"), strategy="deterministic", record=False):
            yield piece
        async for piece in self._transfer(reason):
            yield piece

    async def _say(self, text: str, *, strategy: str = "deterministic", record: bool = True,
                   answer: bool = True) -> AsyncIterator[str]:
        text = " ".join(text.split())
        if record:
            self.note_spoken(text, answer=answer, from_model=False)
        self.decision.strategy = strategy
        self.decision.state = self.state.state
        if self.decision.kind not in ("end", "transfer"):
            self.decision.kind = "say"
        yield text
