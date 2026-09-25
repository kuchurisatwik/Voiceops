"""The stock "is there anything else?" a model bolts onto every answer.

Once, at the end of a task, it is what a receptionist says. After every single reply it is the
clearest tell that a machine is talking - the caller asked one question and is being processed
rather than helped. Prompting against it works most of the time, which is not good enough, so the
last line of a model answer is checked here and dropped when it is only this.

Deliberately narrow: it matches the closing formula and nothing else. A question that carries real
content ("which colour would you like?", "anything else about the sofa?", "how many more members
should it cover?") must survive, because the agent needs the answer.
"""
from __future__ import annotations

import re
import unicodedata

# How the formula starts, in each language the receptionist speaks, including the transliterations
# Sarvam produces when an English sentence is transcribed in a Hindi or Telugu stream.
_LET_ME_KNOW = r"^let\s+me\s+know\s+if\s+you\s+(need|want|have)\b"
_PATTERNS = (
    # English: "is there anything else (I can help with)?", "can I help you with anything else?"
    r"^(is|was)\s+there\s+(anything|something)\s+else\b",
    r"^(can|may|shall|would|could)\s+i\s+(help|assist|do)\b.*\belse\b",
    r"^do\s+you\s+(need|want|have)\s+(anything|any\s+other|something)\s+else\b",
    r"^(anything|something)\s+else\b",
    _LET_ME_KNOW,
    r"^(would|do)\s+you\s+like\s+(details|information|to\s+know)\s+(on|about)\s+any\s+other\b",
    # Hindi and Telugu. These end in (?!\S) rather than \b: an Indic word often ends in a vowel
    # sign (Telugu "ా", Hindi "ी"), which is a combining mark and not a word character, so \b
    # never matches after it and every one of these patterns would silently fail.
    r"^क्या\s+आप\s+कुछ\s+और(?!\S)",
    r"^क्या\s+मैं\s+आपकी\s+कोई\s+और(?!\S)",
    r"^कुछ\s+और\s+(जानना|मदद|चाहिए)(?!\S)",
    r"^और\s+कुछ(?!\S)",
    r"^क्या\s+आपको\s+कुछ\s+और(?!\S)",
    # "anything else" itself, not "మీకు ఇంకా" alone: "మీకు ఇంకా ఏ రంగు కావాలి?" asks which other colour.
    r"^(నేను\s+)?(మీకు\s+)?(ఇంకా\s+(ఏమైనా|ఏదైనా)|ఇంకేమైనా|ఇంకేదైనా|మరేమైనా|మరేదైనా)(?!\S)",
)
_COMPILED = tuple(re.compile(unicodedata.normalize("NFC", p), re.IGNORECASE) for p in _PATTERNS)
_LET_ME_KNOW_RE = re.compile(_LET_ME_KNOW, re.IGNORECASE)

# Every word the closing formula is made of. A line that starts like the formula but carries any
# other word - a topic ("anything else about the sofa?"), a choice ("book a visit for Saturday, or
# something else?"), a request ("let me know if you want to add your parents"), a number - is a
# question the caller has to answer, not a closer. The old start-only patterns dropped all of these.
_FORMULA_WORDS = frozenset(unicodedata.normalize("NFC", w) for w in """
is was there anything something else i can could may might shall should would will do does you your with for to
today now sir madam maam mam please let me know if need want have like help assist assistance support any other
questions question queries query doubts information info details on about products services our we us in mind
that all just more further at the moment d s ll m re ve am are be or and so okay ok also ask tell share
क्या आप आपको आपकी आपका आपके मैं मुझे हम कोई कुछ और जानना जानकारी चाहते चाहती चाहेंगे चाहेंगी चाहिए है हैं हो
मदद सहायता करूँ करूं करूँगा करूंगा करूँगी करूंगी कर करें सकता सकती सकते सकूँ सकूं हूँ हूं पूछना सवाल बताइए
बताइये बताएं बताएँ बताना जी तो भी अभी आज सेवा किसी चीज़ चीज बात में लिए के की का
మీకు మీ నేను నాకు ఇంకా ఇంకేమైనా ఇంకేదైనా మరేమైనా మరేదైనా ఏమైనా ఏదైనా సహాయం సాయం హెల్ప్ కావాలా కావాలి
కావాలంటే అవసరమా అవసరం ఉందా ఉంటే ఉన్నాయా చేయగలనా చేయనా చేయాలా చెయ్యాలా చెయ్యగలనా చెయ్యనా తెలుసుకోవాలా
తెలుసుకోవాలనుకుంటున్నారా అడగాలా అడగాలనుకుంటున్నారా చెప్పండి చెప్పాలా అండి గారు సమాచారం సందేహాలు
ప్రశ్నలు విషయం విషయాలు వివరాలు
""".casefold().split())
_STRIP = " \t\n\r।?!.,;:\"'“”‘’"
_WORD_SPLIT = re.compile(r"[\s'’]+")
_WORD_EDGE = ",.;:!?।\"“”‘’()[]-–—"
# Around a line, not part of it: markdown emphasis, quotes and brackets.
_WRAP = " \t\n\r*_~\"'“”‘’()[]"
# Emoji and pictographs, with the variation selectors and joiners that glue a sequence together. A
# joiner is removed only after a pictograph: Hindi and Telugu spelling needs it everywhere else.
_PICTOGRAPH = "\u2190-\u21ff\u2300-\u23ff\u2600-\u27bf\u2b00-\u2bff\U0001f000-\U0001faff"
EMOJI = re.compile(f"[{_PICTOGRAPH}][\ufe0f\u200d{_PICTOGRAPH}]*")


def undecorated(text: str) -> str:
    """``text`` as it is said: no emoji or markdown emphasis, no quotes or brackets around it.

    "Is there anything else I can help you with? 😊" and "**Is there anything else?**" no longer
    ended in "?", so neither was recognised and the engine asked a second question after it.
    """
    return EMOJI.sub("", text or "").replace("*", "").strip(_WRAP)


def _words(line: str) -> list[str]:
    return [w for w in (t.strip(_WORD_EDGE).casefold() for t in _WORD_SPLIT.split(line)) if w]


def is_stock_closer(text: str) -> bool:
    """True when ``text`` is only the closing formula and carries nothing else."""
    said = unicodedata.normalize("NFC", undecorated(text))
    line = said.strip(_STRIP)
    if not line or len(line) > 90:      # a long sentence is carrying real content
        return False
    # It has to be a question; a statement of fact that merely mentions "else" is not a closer.
    if not said.endswith(("?", "？")) and not _LET_ME_KNOW_RE.search(line):
        return False
    return any(p.search(line) for p in _COMPILED) and all(w in _FORMULA_WORDS for w in _words(line))
