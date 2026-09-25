"""Rule-based end-of-turn detector: wait longer when the caller is clearly mid-sentence.

LiveKit commits the caller's turn after ``min_endpointing_delay`` of silence; when a turn detector
says the utterance is unlikely to be finished, it waits ``max_endpointing_delay`` instead. The
on-device model rates most Sarvam transcripts as unfinished (measured 2026-09-05), so this
detector applies the receptionist's own rules instead:

* a transcript that ends in a dangling word ("and", "for", "at", "अंड", "కి"...) or a comma is not
  finished;
* while a phone number is expected, fewer than ten digits so far is not finished;
* a very short utterance that does not answer the pending question ("I want", "book a") is not
  finished; a short one that does ("tomorrow", "yes", "root canal") is.

Everything else commits at the short delay, so ordinary replies stay fast.
"""
from __future__ import annotations

import re
from collections.abc import Callable

from voiceops_runtime.conversation import slots as S

# Words that leave a sentence hanging when they are the last thing said.
_DANGLING = frozenset((
    # English
    "and", "or", "but", "for", "at", "to", "on", "in", "with", "the", "a", "an", "my", "is", "so", "um", "uh",
    "like", "of", "about", "also", "then", "because", "if", "want", "need", "book", "from", "by", "some",
    "it", "does", "do", "can", "could", "would", "should", "will", "have", "has", "had", "be", "been", "are",
    "am", "was", "were", "you", "your", "i", "we", "they", "he", "she", "our", "their", "this", "that", "these",
    "those", "which", "what", "when", "where", "how", "who", "much", "many", "get", "got", "please",
    # Hindi and Telugu put the verb last and end phrases with postpositions ("5 PM కి", "मुझे ... के लिए"),
    # so only conjunctions and "that is" fillers count as unfinished there. Not "ya": in Indian English
    # it is "yes", and "Ya." waited the long delay.
    "और", "aur", "या", "फिर", "phir", "तो", "toh", "matlab", "मतलब", "और फिर",
    "అండ్", "మరియు", "లేదా", "ఇంకా", "ఇంకో", "అంటే", "inka", "leda", "mariyu", "ante",
))
# Of those, conjunctions and fillers leave the sentence open even when speech recognition put a full
# stop after them. The rest (pronouns, question words, "please") end a finished sentence when it is
# punctuated: "for what?", "No, thank you.", "Where are you?" and "Yes please" waited 1.4 s (21fd9a).
_ALWAYS_DANGLING = frozenset((
    "and", "or", "but", "so", "um", "uh", "like", "because", "also", "then", "if",
    "और", "aur", "या", "फिर", "phir", "तो", "toh", "matlab", "मतलब", "అండ్", "మరియు", "లేదా", "ఇంకో", "అంటే",
    "leda", "mariyu", "ante",
))
# Tag questions end in a conjunction: "...today or?", "...అవుతుంది లేదా?" (isn't it?).
_TAG_QUESTION = frozenset(("or", "లేదా", "या", "leda"))
_ENDS_A_SENTENCE = frozenset(("you", "it", "this", "that", "these", "those", "do", "does", "is", "are", "am",
                              "what", "which", "where", "how", "who", "much", "many", "please", "in", "with"))
_CLOSING_PHRASES = ("thank you", "thanks", "thank you so much", "yes please", "no please", "do it", "that's it",
                    "that is it", "that's all", "that is all")
# "ఇంకా" is "and" before more words, but "yet" after a finished verb: "ఏం అనుకోలేదు ఇంకా." (I haven't
# decided yet) waited 1.4 s (45747a).
_STILL = frozenset(("ఇంకా", "inka"))
_FINITE_VERB = re.compile(r"(?:లేదు|లేను|లేదండి|లేరు|లేవు|ాను|ాము|ాం|ారు|ింది|ుంది|ాడు|ాను అండి)$")
# A lone "to me" / "my" is the start of a sentence: "నాకు" alone was answered, and talked over (aa4ac3).
_LONE_PRONOUNS = frozenset(("నాకు", "మాకు", "నా", "మా", "మీకు", "मुझे", "हमें", "मेरा", "मेरी", "हमारा", "me", "my"))
# English said by a Telugu or Hindi caller comes back in their script, so the same hanging words
# arrive as "దెన్" (then), "లైక్" (like), "सो" (so). None matched, and a caller pausing after
# "...అనుకుంటున్నానండి లైక్." was answered with a 21 s services list they then talked over.
_SCRIPT_DANGLING = frozenset((
    "దెన్", "లైక్", "సో", "బట్", "ఆర్", "ఫర్", "విత్", "ఇఫ్", "బికాజ్", "దట్", "ద", "అ", "ఉమ్", "అమ్", "టు", "ఆఫ్",
    "మై", "लाइक", "एंड", "सो", "बट", "देन", "फॉर", "द", "टू", "ऑफ", "माय",
))
# A bare "you" / "I" / "we" with nothing after it and no full stop is the start of a sentence
# ("మీరు" was committed as a turn of its own and sent to the knowledge base). Not "నాకు"/"మీకు"
# (to me / to you): those close complete Telugu sentences ("థర్స్డే కావాలి నాకు").
_OPEN_PRONOUNS = frozenset(("మీరు", "నేను", "మేము", "मैं", "आप", "हम"))
_TRAILING_PUNCT = re.compile(r"[\s\.।!?]+$")


class RuleTurnDetector:
    """Implements LiveKit's turn-detector protocol without a model."""

    def __init__(self, awaiting: Callable[[], str | None], *, language: Callable[[], str] | None = None,
                 today=None, catalogue: list[str] | None = None) -> None:
        self._awaiting = awaiting
        self._language = language or (lambda: "en-IN")
        self._today = today
        self._catalogue = catalogue or []

    @property
    def model(self) -> str:
        return "voiceops-rules"

    @property
    def provider(self) -> str:
        return "voiceops"

    async def unlikely_threshold(self, language=None) -> float | None:
        return 0.5

    async def supports_language(self, language=None) -> bool:
        return True

    async def predict_end_of_turn(self, chat_ctx, *, timeout: float | None = None) -> float:
        text = ""
        for item in reversed(list(getattr(chat_ctx, "items", []) or [])):
            if getattr(item, "role", None) == "user":
                text = (getattr(item, "text_content", None) or "").strip()
                break
        return self.probability(text)

    def probability(self, text: str) -> float:
        """1.0 = finished (commit at the short delay), 0.0 = keep listening (long delay)."""
        text = (text or "").strip()
        if not text:
            return 1.0
        awaiting = self._awaiting() or None
        if text.endswith(","):
            return 0.0
        body = _TRAILING_PUNCT.sub("", text)
        words_so_far = body.rsplit(maxsplit=2)
        last = words_so_far[-1].lower().strip("\"'")
        punctuated = text.rstrip().endswith((".", "?", "!", "।"))
        asked = text.rstrip().endswith("?")
        if body.lower().endswith(_CLOSING_PHRASES):
            return 1.0                   # "thank you", "no, thank you", "yes please": nothing follows
        if last in _STILL:
            before = words_so_far[-2] if len(words_so_far) >= 2 else ""
            return 1.0 if punctuated and _FINITE_VERB.search(before) else 0.0
        if last in _ALWAYS_DANGLING or last in _SCRIPT_DANGLING:
            return 1.0 if asked and last in _TAG_QUESTION else 0.0
        if last in _DANGLING and not (asked or (punctuated and last in _ENDS_A_SENTENCE)):
            return 0.0
        if len(body.split()) == 1 and not punctuated and last in _LONE_PRONOUNS:
            return 0.0
        if last in _OPEN_PRONOUNS and not punctuated:
            return 0.0
        if awaiting == "phone_number":
            digits = S.digits_from_words(text, self._language())
            digits = re.sub(r"\D", "", digits or "")
            if 0 < len(digits) < 10 and not text.rstrip().endswith(("?", ".")):
                return 0.0
        words = text.split()
        if len(words) <= 2 and not text.endswith(("?", "!", ".", "।")):
            # A two-word fragment is an answer only when it fills the pending slot or is a yes/no.
            try:
                hits = S.extract_all(text, today=self._today, catalogue=self._catalogue, language=self._language(),
                                     expecting=awaiting if awaiting in ("service", "date", "time", "customer_name",
                                                                        "phone_number", "booking_id") else None)
            except Exception:  # noqa: BLE001 - never let a heuristic break turn taking
                hits = {}
            if hits:
                return 1.0
            return 0.4 if awaiting else 0.7
        return 1.0
