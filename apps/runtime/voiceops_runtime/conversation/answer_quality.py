"""Did a model answer actually tell the caller anything?

On 2026-09-25 a caller asked an insurer "tell me about travel insurance" twice and heard "we have travel
insurance - do you want more details?" twice: the knowledge base only named the product. The model never
said "I don't have that", so nothing offered the caller someone who knew, and they left. These checks
catch that shape of reply, conservatively (measured over every stored call: 7 of 223 replies to open
questions flagged, 6 of them real non-answers), so the engine can hand the caller to its team instead.

* ``is_details_offer`` - a closing "do you want more details / information?" question: an offer of
  information the model usually does not have;
* ``thin`` - a reply to an open question that says nothing beyond the product's name, the business's
  name, the question's own words and filler;
* ``repeats`` - a reply that says what the previous answer said.
"""
from __future__ import annotations

import re

from voiceops_runtime.conversation import promises as PR
from voiceops_runtime.conversation import slots as S
from voiceops_runtime.conversation.loanwords import to_english

# Devanagari letters without the danda: "है।" read as a content word made "हमारे यहाँ रूट कैनाल होता है।"
# (yes, we do root canal) look like an answer, and a Hindi caller got no hand-off (review of 2026-09-25).
_TOK = re.compile(r"[a-z0-9]+|[ఀ-౿]+|[ऀ-ॣ०-ॿ]+")
# Words that carry no information about what was asked, in the three languages.
_GENERIC = frozenset("""
we our us have has had offer offers offering provide provides providing available is are was were do does yes
sure the a an and or of for in on to with about it its this that these those you your can also service
services detail details information info more any other help helps assist assists assistance options option
plan plans product products type types various different kind kinds range like would want know tell will get
here there at all as by from be being been okay ok right so great good definitely certainly absolutely course
clinic
మా మేము మనం దగ్గర ఉంది ఉన్నాయి అందుబాటులో అందిస్తాము అందిస్తాం ఇస్తాము ఇస్తాం చేస్తాము చేస్తాం సహాయం కూడా
మరియు లేదా దీని దాని గురించి మీకు మీరు మీ వివరాలు ఇంకా ఏమైనా కావాలా అవును సరే ఈ ఆ వాటి వీటి రకాల వివిధ పాలసీలు
ప్లాన్స్ సేవలు కోసం తో లో కి కు ని ను అండి తప్పకుండా ఇక్కడ క్లినిక్ हमारे हम पास है हैं उपलब्ध देते करते प्रदान सेवा
सेवाएं सेवाएँ की का के में और या भी यह वह इस उस आप आपको जानकारी बारे चाहेंगे क्या जी हाँ तरह विभिन्न प्लान पॉलिसी
सुविधा हमारी हमारा को से यहाँ यहां वहाँ वहां होता होती होते मिलता मिलती मिलते सकते सकती सकता लिए इसके इसकी इसका
आपकी आपका आपके होगा होगी हां बिल्कुल ज़रूर जरूर करती कराते कराती जाता जाती जाते रहे रही रहा अपने क्लिनिक
""".split())

_DETAILS_OFFER = re.compile(
    r"(?:more|further|full|any other|additional)\s+(?:details|information|info)\b|\bknow more\b|"
    r"(?:ఇంకా|మరిన్ని|ఇంకేమైనా|పూర్తి|ఎక్కువ|వేరే)[^.?!]*(?:వివరాలు|డీటెయిల్స్|details|సమాచారం)|"
    r"(?:और|ज़्यादा|ज्यादा|पूरी)[^.?!।]*(?:जानकारी|डिटेल्स|details|जानना)", re.IGNORECASE)
_WANT_Q = re.compile(r"would you like|do you want|want to know|like to know|interested|కావాలా|తెలుసుకోవాలా|కావాలంటే|"
                     r"चाहिए|चाहेंगे|चाहते|जानना", re.IGNORECASE)
_ASKS_CALLER = re.compile(r"చెప్పగలరా|చెప్తారా|చెబుతారా|share|tell me your|could you tell|बताइए|बता सकते", re.IGNORECASE)
# "Anything else you'd like to know?" is the closing question, not an offer of more on one thing:
# "क्या आप कुछ और जानना चाहते हैं?" was read as a details offer and stopped arming "anything else".
_ANYTHING_ELSE = re.compile(r"कुछ और|और कुछ|ఇంకేమైనా|ఇంకేదైనా|మరేమైనా|\b(?:anything|something) else\b|\bany other\b",
                            re.IGNORECASE)
# The caller asked to be told about something (as opposed to a yes/no or a fact question).
_DETAILS_REQUEST = re.compile(
    r"tell me about|about (?:the|your)|explain|details|what (?:does|do) .* (?:cover|include)|how does|"
    r"గురించి|వివరాలు|డీటెయిల్స్|ఎక్స్ప్లెయిన్|ఏం ప్లాన్|ఏమేమి|ఏం ఉంటాయి|కవర్|"
    r"के बारे|बताइए|बताओ|जानकारी|डिटेल्स|कवर|क्या क्या", re.IGNORECASE)
_ASKS_NAME = re.compile(r"\bname\b|who are you|which (?:clinic|company|shop)|పేరు|ఏ క్లినిక్|नाम|कौन", re.IGNORECASE)
_SENTENCE_GLUE = re.compile(r"([.?!।])(?=\S)")
# A reply this short is a fragment (cut off, or a greeting), not an answer to judge.
_MIN_BODY_CHARS = 12
# Content-word overlap at which a reply is saying the previous answer again.
_REPEAT_JACCARD = 0.6
_REPEAT_MIN_WORDS = 4


def words(text: str, exclude: frozenset[str] | set[str] = frozenset()) -> set[str]:
    """Content words: tokens longer than two characters that are not filler and not in ``exclude``."""
    return {w for w in _TOK.findall(to_english(text or "").lower())
            if len(w) > 2 and w not in _GENERIC and w not in exclude}


def is_details_offer(sentence: str) -> bool:
    """"Do you want more details about it?" - asked by the model instead of giving them."""
    s = (sentence or "").strip()
    return (s.endswith("?") and bool(_DETAILS_OFFER.search(s)) and bool(_WANT_Q.search(s))
            and not _ASKS_CALLER.search(s) and not _ANYTHING_ELSE.search(s) and PR.classify(s) != "offer")


def thin(question: str, reply: str, *, catalogue: list[str], business: str = "",
         catalogue_said: bool = False, offered_details: bool = False) -> bool:
    """True when ``reply`` tells the caller nothing they did not already know.

    Only judged when the caller asked to be told about something, the model offered "more details"
    instead of giving them, or the services list had already been read out - never for a plain fact
    question, where a short answer is the right answer. A figure is always content.
    """
    sentences = PR.sentences(_SENTENCE_GLUE.sub(r"\1 ", reply or ""))
    offered = offered_details or any(is_details_offer(s) for s in sentences)
    body = " ".join(s for s in sentences if not is_details_offer(s))
    if re.search(r"\d", body) or len(body) < _MIN_BODY_CHARS:
        return False
    names = [] if _ASKS_NAME.search(question or "") else [business]
    known = {w for item in list(catalogue) + names for w in _TOK.findall((item or "").lower())}
    # The product's name said in the caller's script ("ब्रेसेस", "రూట్ కెనాల్") is a name, not content.
    known |= {w for w in _TOK.findall(body) if not w.isascii() and S.says_catalogue_word(w, catalogue)}
    left = words(body, known) - words(question)
    if len(left) > 1:
        return False
    return bool(offered or _DETAILS_REQUEST.search(to_english(question or "")) or catalogue_said)


def repeats(reply: str, previous: str) -> bool:
    """True when ``reply`` says what ``previous`` said (content words mostly the same)."""
    a, b = words(reply), words(previous)
    return len(a) >= _REPEAT_MIN_WORDS and len(b) >= _REPEAT_MIN_WORDS and \
        len(a & b) / len(a | b) >= _REPEAT_JACCARD
