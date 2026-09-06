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
import datetime as dt
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field

from voiceops_runtime.conversation import phrases as P
from voiceops_runtime.conversation import slots as S
from voiceops_runtime.conversation import typed_slots as T
from voiceops_runtime.conversation.goals import GOAL_BOOK, GOAL_CANCEL, GOAL_FAQ, GOAL_LEAD, GOAL_RESCHEDULE, Workflow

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
    INTENT_BOOK: (" book", "appointment", "appoint", " slot", "schedule", " visit", "consultation", "consult",
                  "checkup", "check-up", "milna", "lena hai", "अपॉइंटमेंट", "बुक", "मिलना", "అపాయింట్", "బుక్", "kalavali",
                  "come in", "see the doctor", "పాయింట్", "పాయింట", "ఆపాయింట్", "अपाइंटमेंट", "अपॉइन्टमेंट", "apointment",
                  "appoinment"),
    INTENT_LEAD: ("call me back", "callback", "call back", "interested in", "enquiry", "inquiry", "quote",
                  "details about", "wapas call", "వాపస్ కాల్", "కాల్ బ్యాక్", "take a message", "leave a message",
                  "message for", "sandesh", "संदेश", "मैसेज", "మెసేజ్"),
    INTENT_FAQ: ("open", "close", "timing", "hours", "what time do you", "price", "cost", "fee", "charge", "how much",
                 "kitna", "kitne", "कितना", "कितने", "ఎంత", "where", "address", "location", "located", "kaha", "kahan",
                 "कहाँ", "ఎక్కడ", "అడ్రస్", "అడ్రెస్", "पता", "एड्रेस", "insurance", "accept", "which services",
                 "what services", "do you offer", "do you have",
                 "parking", "emergency", "policy", "referral", "children", "doctor available", "available doctors",
                 "timings", "samay kya", "kab khulta", "kab tak", "ఎప్పుడు", "కబ్", "क्या आप", "మీరు",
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
# Whole-utterance acknowledgements (after punctuation is stripped). "okay" mid-sentence is not one.
_ACK_WORDS = frozenset((
    "ok", "okay", "okey", "k", "hmm", "hm", "mm", "mhm", "uh huh", "right", "alright", "fine", "got it", "i see",
    "ఓకే", "ఒకే", "సరే", "అలాగే", "హా", "ఊ", "ఆ", "sare", "alage", "ha", "haan", "hmm ok", "ok ok", "okay okay",
    "ठीक", "ठीक है", "अच्छा", "हाँ", "हां", "जी", "theek", "theek hai", "achha", "accha", "ji",
))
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


def is_acknowledgement(text: str) -> bool:
    """True for a bare "okay" / "hmm" / "సరే" (the whole utterance, punctuation aside)."""
    bare = re.sub(r"[\s\.,!?।]+", " ", text.lower()).strip()
    return bool(bare) and bare in _ACK_WORDS


def classify_intent(text: str) -> tuple[str, float]:
    """Rule-based intent: the first control intent whose keyword appears, else unknown."""
    if is_acknowledgement(text):
        return INTENT_ACK, 0.9
    low = " " + text.lower().strip() + " "
    for intent in _CONTROL_ORDER:
        for kw in _KEYWORDS[intent]:
            if kw in low:
                return intent, 0.9
    if "?" in text and len(text) > 8:
        return INTENT_FAQ, 0.5
    return INTENT_UNKNOWN, 0.0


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
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?\u0964])\s+|\n+")
_PLACEHOLDER_RE = re.compile(r"\{([a-z0-9_]+)\}", re.IGNORECASE)
_TOKEN = re.compile(r"[a-z0-9\u20b9][a-z0-9.\u20b9-]*")


def search_query(text: str) -> str:
    """The retrieval query: English topic words for what the caller asked, then their own words."""
    low = text.lower()
    terms = [q for triggers, q in _TOPIC_QUERIES.items() if any(t in low for t in triggers)]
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
    order = 0
    for passage in passages:
        cleaned = re.sub(r"(?i)\b(?:q|question|a|answer)\s*:\s*", "", passage)
        for sentence in _SENTENCE_SPLIT.split(cleaned):
            sentence = sentence.strip()
            order += 1
            if len(sentence) < 8 or sentence.endswith("?"):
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
    intent: str | None = None
    strategy: str | None = None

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
    resume_question: str | None = None   # appended by the worker after a model answer
    tools_used: list[str] = field(default_factory=list)
    end_call: bool = False


class ConversationEngine:
    def __init__(self, workflow: Workflow, *, language: str, today: dt.date, run_tool: ToolRunner,
                 search: KnowledgeSearch | None = None, ack_after_ms: int = 400) -> None:
        self.wf = workflow
        self.language = P.lang_key(language)
        self.today = today
        self.run_tool = run_tool
        self.search = search
        self.ack_after_ms = ack_after_ms
        self.state = TaskState()
        self.decision = Decision()
        self._last_text: str | None = None
        self._interrupted = False
        self.customer: dict = {}         # known facts about the caller (name, phone) from memory

    # ---- public helpers ----------------------------------------------------------
    def preload_customer(self, name: str | None = None, phone: str | None = None) -> None:
        """Facts known before the first turn (repeat caller): never ask for these again."""
        if name:
            self.customer["customer_name"] = name
        if phone:
            self.customer["phone_number"] = phone

    def note_spoken(self, text: str) -> None:
        if text.strip():
            self.state.last_spoken = text.strip()

    def set_language(self, language: str | None) -> None:
        if language:
            self.language = P.lang_key(language)

    def outcome(self) -> str:
        if self.state.transferred:
            return "human_transfer"
        if self.state.completed:
            return "completed"
        if self.state.active:
            return "abandoned"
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
        text = (utterance or "").strip()
        if st.closed:
            # Goodbye or hand-over already spoken and the room is closing: nothing more to say.
            self.decision.kind, self.decision.state = "end", st.state
            return
        if not text:
            async for piece in self._say(P.phrase(self.language, "unknown"), strategy="deterministic"):
                yield piece
            return
        if st.turns > self.wf.max_turns and st.active:
            async for piece in self._escalate("too_many_turns"):
                yield piece
            return

        intent, _ = classify_intent(text)
        custom_intent = self._custom_intent(text)
        if custom_intent and intent not in (INTENT_REPEAT, INTENT_HUMAN):
            intent = custom_intent
        expecting = self.awaiting_kind() if self.awaiting_kind() in _SLOT_QUESTION else None
        hits = S.extract_all(text, today=self.today, catalogue=self.wf.services, language=self.language,
                             expecting=expecting)
        yes_no = hits.get("yes_no")
        self.decision.intent = intent
        previous_text, self._last_text = self._last_text, text
        # "My dog is not well today" is not an appointment date: a lone relative-date word inside a
        # long utterance with no booking intent is small talk, never a silent slot fill.
        date_hit = hits.get("date")
        if (date_hit is not None and intent == INTENT_UNKNOWN and len(date_hit.raw.split()) == 1
                and len(text.split()) >= 6 and not (set(hits) - {"date", "yes_no"})):
            hits.pop("date")
        if st.active and st.awaiting == "need" and "need" not in hits:
            st.slots["need"] = text

        # 1. Control intents that override everything.
        if intent == INTENT_REPEAT:
            low = text.lower()
            if st.slots.get("phone_number") and any(w in low for w in _PHONE_WORDS):
                # "Can you repeat my number?" -> read it back and let the caller confirm it.
                phone = st.slots["phone_number"]
                async for piece in self._say(P.phrase(self.language, "confirm_phone", phone=P.speak_phone(phone)),
                                             record=False):
                    yield piece
                return
            async for piece in self._say(P.phrase(self.language, "repeat", last=st.last_spoken or
                                                   P.phrase(self.language, "unknown")), record=False):
                yield piece
            return
        if intent == INTENT_ACK and st.awaiting not in ("confirm_details", "confirm_slot", "anything_else"):
            # The caller is listening ("okay", "hmm"): nothing to answer; wait for what comes next.
            self.decision.kind, self.decision.strategy, self.decision.state = "say", "deterministic", st.state
            return
        if intent == INTENT_HUMAN:
            async for piece in self._transfer("caller asked for a person"):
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
        if st.awaiting == "offer_booking":
            st.awaiting = None
            if (yes_no and yes_no.value == "yes") or intent == INTENT_BOOK or any(k in hits for k in ("date", "time")):
                self._start_goal(GOAL_BOOK)
                self._merge_slots(hits)
                async for piece in self._advance(progress=True):
                    yield piece
                return
            if yes_no and yes_no.value == "no":
                async for piece in self._say(P.phrase(self.language, "anything_else"), strategy="deterministic"):
                    yield piece
                return
            # Anything else falls through and is handled on its own merits.
        if st.awaiting == "anything_else":
            if (yes_no and yes_no.value == "no") or intent in (INTENT_BYE, INTENT_THANKS):
                async for piece in self._goodbye():
                    yield piece
                return
            st.awaiting = None
            if (yes_no and yes_no.value == "yes") and intent == INTENT_UNKNOWN and not hits:
                async for piece in self._say(P.phrase(self.language, "greeting")):
                    yield piece
                return
            # fall through: the caller said what else they want

        # 3. Small talk when nothing else is going on.
        if intent == INTENT_BYE:
            if st.active:
                # The caller is leaving mid-task: never hand them over, close politely and say
                # plainly that nothing was booked.
                st.state, st.awaiting = STATE_CLOSE, None   # the goal stays: it is reported as abandoned
                async for piece in self._say(P.phrase(self.language, "bye_incomplete"), strategy="deterministic"):
                    yield piece
                self.decision.kind, self.decision.end_call = "end", True
                st.closed = True
                return
            async for piece in self._goodbye():
                yield piece
            return
        if intent == INTENT_THANKS:
            tail = self._pending_question()
            async for piece in self._say(P.phrase(self.language, "thanks") if not tail else
                                         P.phrase(self.language, "resume", question=tail)):
                yield piece
            return
        if intent == INTENT_GREETING and not st.active and not hits:
            async for piece in self._say(P.phrase(self.language, "greeting")):
                yield piece
            return

        # 4. Goal selection and slot filling.
        goal_intents = {INTENT_BOOK: GOAL_BOOK, INTENT_RESCHEDULE: GOAL_RESCHEDULE, INTENT_CANCEL: GOAL_CANCEL,
                        INTENT_LEAD: GOAL_LEAD}
        goal_intents.update({g.name: g.name for g in self.wf.goals.values() if g.custom})
        # A date or time out of the blue ("tomorrow at 4") means a booking; a bare service name does
        # not ("for a root canal" after a question about insurance is about the question).
        implicit_booking = (intent == INTENT_UNKNOWN and not st.active
                            and any(k in hits for k in ("date", "time")))
        if intent in goal_intents or implicit_booking:
            new_goal = goal_intents.get(intent, GOAL_BOOK)
            if new_goal != st.goal:
                self._start_goal(new_goal)
            if new_goal == GOAL_LEAD and not st.slots.get("need"):
                need = self._lead_need(text, previous_text)
                if need:
                    st.slots["need"] = need
            if self.wf.goals[new_goal].custom:
                self._seed_text_slot(text)
        hits = self._custom_hits(text, hits)
        corrected = self._merge_slots(hits)

        if intent == INTENT_FAQ and not (st.active and expecting == "time" and "time" in hits):
            fact = self._static_fact(text)
            if fact is not None:
                async for piece in self._say(fact, strategy="deterministic"):
                    yield piece
                return
            passages = await self._retrieve(search_query(text))
            answer = answer_from_passages(text, passages) if self.language == P.EN else None
            if answer is not None:
                # The FAQ sheet already holds the sentence: read it out, no model round trip.
                tail = self._pending_question()
                if tail:
                    answer += " " + P.phrase(self.language, "resume", question=tail)
                async for piece in self._say(answer, strategy="knowledge"):
                    yield piece
                return
            if passages or self.wf.profile:
                # The model answers like a receptionist would: from the clinic profile and the
                # passages, in the caller's language; it says so when something is not there.
                self._plan_knowledge_answer(passages)
                return
            # Nothing is known about the business at all (no profile, no knowledge base): say so and
            # offer a message or a person instead of letting the model guess.
            tail = self._pending_question()
            text_out = P.phrase(self.language, "no_info")
            if tail:
                text_out += " " + P.phrase(self.language, "resume", question=tail)
            async for piece in self._say(text_out, strategy="knowledge"):
                yield piece
            return

        if not st.active and "service" in hits and intent == INTENT_UNKNOWN and not self._is_question(text):
            # "Root canal." / "నాకు రూట్ కెనాల్" with nothing going on: a receptionist offers to book it.
            st.awaiting = "offer_booking"
            service = st.slots.get("service") or hits["service"].value
            async for piece in self._say(P.phrase(self.language, "offer_booking", service=service),
                                         strategy="deterministic"):
                yield piece
            return
        if not st.active:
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
            # pending question is appended; a short unclear answer is simply asked again.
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

    @staticmethod
    def _is_question(text: str) -> bool:
        low = text.lower()
        return "?" in text or any(w in low for w in ("what", "which", "when", "where", "how", "can you", "could you",
                                                     "do you", "ఏమిటి", "ఎప్పుడు", "ఎక్కడ", "ఎలా", "క్యా", "कब", "कहाँ",
                                                     "कैसे", "क्या", "kya", "kaise", "kab"))

    @staticmethod
    def _lead_need(text: str, previous_text: str | None) -> str | None:
        """What the message is about: this utterance if it says more than "call me back", else the
        caller's previous utterance (typically the question we could not answer)."""
        stripped = text.lower()
        for kw in _KEYWORDS[INTENT_LEAD]:
            stripped = stripped.replace(kw, " ")
        content = [w for w in re.findall(r"[\w']+", stripped) if w not in _LEAD_FILLERS]
        if content:
            return text
        if previous_text and len(previous_text.split()) >= 3:
            return previous_text
        return None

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
        return None

    def _goal(self):
        return self.wf.goals[self.state.goal]

    async def _advance(self, prefix: str = "", *, progress: bool = True) -> AsyncIterator[str]:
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
                async for piece in self._escalate(f"could not collect {slot}"):
                    yield piece
                return
            question = self._question_for(slot)
            if not progress and unanswered >= 1 and not prefix:
                question = P.phrase(self.language, "reask", question=question)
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
            async for piece in self._say(prefix + text, strategy="tool"):
                yield piece
        elif st.goal == GOAL_LEAD:
            async for piece in self._act():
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
            st.goal, st.state, st.awaiting = GOAL_FAQ, STATE_IDENTIFY, None
            async for piece in self._say(P.phrase(self.language, "no_upcoming"), strategy="tool"):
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
            async for piece in self._say(prefix + self._custom_confirm_text(goal), strategy="state"):
                yield piece
            return
        text = P.phrase(self.language, "confirm_details", service=st.slots.get("service", ""),
                        name=st.slots.get("customer_name", ""),
                        date=P.speak_date(st.slots["date"], self.language, self.today),
                        time=P.speak_time(st.slots["time"], self.language))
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
        if intent in (INTENT_CANCEL, INTENT_BYE):
            st.goal, st.state, st.awaiting = None, STATE_IDENTIFY, None
            async for piece in self._goodbye():
                yield piece
            return
        async for piece in self._say(P.phrase(self.language, "reask", question=st.last_spoken), strategy="state"):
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
            args = {"caller_name": st.slots.get("customer_name", ""), "phone": st.slots.get("phone_number", ""),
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
            st.goal, st.state, st.awaiting = GOAL_FAQ, STATE_IDENTIFY, None
            async for piece in self._say(P.phrase(lang, "no_upcoming"), strategy="tool"):
                yield piece
            return
        elif st.goal == GOAL_LEAD and ok:
            self._complete()
            text = P.phrase(lang, "lead_taken", name=st.slots.get("customer_name", ""),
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

    async def _tool_failed(self) -> AsyncIterator[str]:
        """The action failed twice (one automatic retry): say so and hand over, never loop."""
        self.state.checked_key = None
        async for piece in self._say(P.phrase(self.language, "booking_failed"), strategy="tool", record=False):
            yield piece
        async for piece in self._transfer("tool_failures"):
            yield piece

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
                    self.note_spoken(ack)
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
            yield prefix.strip(), None
        yield "", result

    # ---- knowledge, chat, endings ----------------------------------------------------
    def _static_fact(self, text: str) -> str | None:
        """A configured fact (hours, address, prices) answers without any model or retrieval."""
        low = text.lower()
        for key, words in _FACT_KEYS.items():
            if key in self.wf.facts and any(w in low for w in words):
                tail = self._pending_question()
                return self.wf.facts[key] + (" " + P.phrase(self.language, "resume", question=tail) if tail else "")
        return None

    async def _retrieve(self, text: str) -> list[str]:
        """Bounded knowledge retrieval; empty when there is no KB, no match, or the lookup failed."""
        if self.search is None:
            return []
        try:
            passages = await self.search(text)
        except Exception:  # noqa: BLE001 - a failed lookup degrades to the deflection, never a crash
            return []
        return [p for p in (passages or []) if isinstance(p, str) and p.strip()]

    def _plan_knowledge_answer(self, passages: list[str]) -> None:
        """The worker phrases the answer with the model from the profile and any passages."""
        self.decision.kind = "llm"
        self.decision.strategy = "knowledge" if passages else "profile"
        self.decision.llm_task = "faq_answer"
        self.decision.knowledge = passages[:2]
        self.decision.resume_question = self._pending_question()
        self.decision.state = self.state.state
        self.state.llm_turns += 1

    def _plan_chat(self) -> None:
        """Nothing deterministic applies: the worker asks the model, with the task state (level 6)."""
        self.decision.kind, self.decision.strategy, self.decision.llm_task = "llm", "fast_llm", "chat"
        self.decision.resume_question = self._pending_question()
        self.decision.state = self.state.state
        self.state.llm_turns += 1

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

    async def _say(self, text: str, *, strategy: str = "deterministic", record: bool = True) -> AsyncIterator[str]:
        text = " ".join(text.split())
        if record:
            self.note_spoken(text)
        self.decision.strategy = strategy
        self.decision.state = self.state.state
        if self.decision.kind not in ("end", "transfer"):
            self.decision.kind = "say"
        yield text
