"""What a caller is asking for, in the words Indian callers use: to be contacted, a person, more.

The engine's intent keywords were written from English and a few Telugu and Hindi forms. On a real
insurance call (2026-09-25) the caller said "నా డీటెయిల్స్ తీసుకోండి" (take my details), "మీ వాళ్ళు ...
కాంటాక్ట్ అయితే" (your people can contact me) and "రియర్ పర్సన్ కనెక్టివిటీ" (speech recognition's "real
person"); none matched, the model promised a call back three times, and nothing was recorded.

A review of the first version (2026-09-25) found the opposite failure just as often: "ring me"
inside "offe-ring me-dical", "a person" in "the premium for a person aged 40", "my details" in "are my
details correct?", "not interested" vetoing "not interested in silver, but have your advisor call me
about gold". So the rules here are:

* phrases match at word starts (and Latin ones at word ends); Indic stems like "తీసుకో" may continue;
* a callback request needs a request, not just a mention: "my details" alone is not one, "take my
  details" is; "someone" alone is not one, "your team ... contact me" is;
* a person request needs a verb aimed at a human ("talk to", "connect", "మాట్లాడ", "बात"), and never
  comes with a price, time or number question;
* refusals are judged per clause, so "no need for an appointment, just call me back" is a request;
* the caller saying THEY will call back is not a request to be called.

Matching is on the text after loanwords.to_english, so every phrase here is written the same way.
"""
from __future__ import annotations

import re
import unicodedata

from voiceops_runtime.conversation.loanwords import to_english

_W = r"[\wऀ-ॿఀ-౿']"          # a word character in any of the three scripts


def _norm(text: str) -> str:
    return " " + unicodedata.normalize("NFC", to_english(text or "")).lower() + " "


def _rx(pattern: str) -> re.Pattern[str]:
    """A hand-written pattern (already lower-case): normalised, never lower-cased (\\S is not \\s)."""
    return re.compile(unicodedata.normalize("NFC", pattern))


def _pattern(stems: tuple[str, ...] = (), words: tuple[str, ...] = ()) -> re.Pattern[str]:
    """Stems may run on ("తీసుకో" in "తీసుకోండి"); words end where the word ends ("reach me", not
    "reach mehdipatnam"). Both must start a word ("ring me" is not in "offering medical")."""
    def norm(p: str) -> str:
        return re.escape(_norm(p).strip())
    alts = [norm(p) for p in stems] + [norm(p) + rf"(?!{_W})" for p in words]
    return re.compile(rf"(?<!{_W})(?:{'|'.join(alts)})") if alts else re.compile(r"(?!)")


# ---- the caller asks to be called, contacted, or to leave their details -------------------------
_CONTACT_ME = _pattern(
    stems=(
        # Telugu (the fused forms speech recognition writes)
        "కాల్ బ్యాక్", "కాల్బ్యాక్", "కాల్ చేయమనండి", "కాల్ చేస్తారా", "కాల్ చేయగలరా", "కాల్ చేయించగలరా", "కాల్ చెయ్యండి",
        "ఫోన్ చేయమనండి", "ఫోన్ చేయించండి", "ఫోన్ చేస్తారా", "ఫోన్ చెయ్యండి", "ఫోన్ చేసి చెప్ప",
        "నంబర్ తీసుకో", "నెంబర్ తీసుకో", "నంబరు తీసుకో", "నంబర్ నోట్", "నెంబర్ నోట్", "నంబర్ రాసుకో", "నెంబర్ రాసుకో",
        "నంబర్ ఇస్తాను", "నెంబర్ ఇస్తాను",
        "డీటెయిల్స్ తీసుకో", "డిటైల్స్ తీసుకో", "డీటైల్స్ తీసుకో", "డిటెయిల్స్ తీసుకో", "వివరాలు తీసుకో",
        "డీటెయిల్స్ ఇస్తాను", "వివరాలు ఇస్తాను", "డీటెయిల్స్ నోట్", "వివరాలు నోట్", "వివరాలు రాసుకో",
        "కాంటాక్ట్ చేయండి", "కాంటాక్ట్ చేయమని", "కాంటాక్ట్ చేయమనండి", "కాంటాక్ట్ చేస్తారా", "కాంటాక్ట్ అవ్వండి",
        "కాంటాక్ట్ చేయించండి", "సంప్రదించండి", "సంప్రదించమని", "నన్ను కాంటాక్ట్", "నాకు కాంటాక్ట్", "కొటేషన్",
        # Hindi
        "कॉल बैक", "कॉलबैक", "वापस कॉल", "नंबर ले लीजिए", "नंबर ले लो", "नंबर ले लें", "नंबर ले लीजिये", "नंबर नोट",
        "मेरा नंबर ले", "मेरी डिटेल्स ले", "मेरी डिटेल्स नोट", "डिटेल्स ले लीजिए", "डिटेल्स ले लो", "डीटेल्स ले लीजिए",
        "मेरी जानकारी ले", "मुझसे संपर्क", "संपर्क कीजिए", "संपर्क कर लीजिए", "कॉन्टैक्ट कीजिए", "कांटेक्ट कीजिए",
        "कॉन्टेक्ट कीजिए", "मुझे कॉन्टैक्ट", "कॉल कर लेना", "फोन कर लेना", "फ़ोन कर लेना", "कोटेशन", "मुझे फोन कर",
        "मुझे फ़ोन कर", "फोन करके बता", "मुझे कॉल कर", "कॉल कर दीजिए", "कॉल कीजिए", "कॉल कर दो", "कॉल करवा",
        "फोन कर दीजिए", "फ़ोन कर दीजिए", "फोन करवा", "मुझे फिर से कॉल", "मुझे दोबारा कॉल", "मळ्ळी కాల్ చేయ",
        "మళ్ళీ కాల్ చేయ", "మళ్ళీ ఫోన్ చేయ", "మళ్లీ కాల్ చేయ", "ఇంకోసారి కాల్ చేయ",
    ),
    words=(
        # English. Not a bare "call me": "you can call me Ravi" answers the name question.
        "take my number", "take my details", "take down my number", "take down my details", "note my number",
        "note down my number", "note my details", "note down my details", "contact me", "reach me",
        "reach out to me", "get in touch with me", "give me a ring", "call me later", "call me on",
        "call me tomorrow", "call me when", "call me after", "call me back", "please call me", "can you call me",
        "could you call me", "will you call me", "someone call me", "somebody call me", "someone contact me",
        "someone to call me", "someone to phone me", "phone me", "advisor to call", "advisor call",
        "want a call back", "arrange a call", "quotation", "get back to me",
        # English in Telugu script
        "టు కాల్ మీ", "కాల్ మీ", "కాల్ మీ బ్యాక్", "కాల్ మి బ్యాక్", "టేక్ మై నెంబర్", "టేక్ మై నంబర్",
        "టేక్ మై డీటెయిల్స్", "కాంటాక్ట్ మీ", "రీచ్ మీ", "గెట్ బ్యాక్ టు మీ", "నోట్ మై నెంబర్", "నోట్ మై నంబర్",
        # Hinglish
        "call kar dena", "call kar do", "call kar de", "call karwa", "call karva", "call kijiye", "phone kar do",
        "phone kar dijiye", "phone kar dena", "mujhe call karna", "number le lo", "number le lijiye",
        "number note kar", "meri details le lo", "meri details le lijiye", "details le lo", "details le lijiye",
        "contact kar lena", "contact kijiye", "call kar lena", "call karo", "call kariye", "phone karo",
        "phone kariye",
    ),
)
# "Your people" - the business's own staff - together with a way of reaching the caller.
_OUR_TEAM = _pattern(stems=(
    "మీ వాళ్ళు", "మీ వాళ్ళ", "మీ వాళ్లు", "మీ టీమ్", "మీ టీం", "మీ స్టాఫ్", "మీ ఏజెంట్", "మీ అడ్వైజర్",
    "your team", "your people", "your agent", "your advisor", "your staff", "आपकी टीम", "आपके लोग", "आपका एजेंट",
    "आपके एजेंट", "aapki team", "aapke log",
))
_REACH_ME = _pattern(stems=(
    "కాంటాక్ట్ చేయ", "కాంటాక్ట్ అయ", "కాంటాక్ట్ అవ్వ", "కాల్ చేయ", "ఫోన్ చేయ", "call me", "contact me", "reach me",
    "कॉल कर", "संपर्क कर", "फोन कर", "कॉन्टैक्ट कर",
))
# Asking for the business's own contact details, or how to reach it, is a question.
_OUR_CONTACT = _pattern(stems=(
    "your number", "your contact", "your phone", "contact number", "phone number of", "customer care number",
    "how can i contact", "how do i contact", "how to contact", "how can i reach", "how do i reach",
    "మీ నంబర్", "మీ నెంబర్", "మీ కాంటాక్ట్", "కాంటాక్ట్ నంబర్", "కాంటాక్ట్ నెంబర్", "మీ ఫోన్", "ఎలా కాంటాక్ట్",
    "కాంటాక్ట్ ఎలా", "आपका नंबर", "आपका कॉन्टैक्ट", "कॉन्टैक्ट नंबर", "संपर्क नंबर", "आपका फोन", "कैसे संपर्क",
    "संपर्क कैसे",
))
# The caller will call back themselves ("I'll call back later", "मैं बाद में कॉल बैक करूँगा"). The
# first-person verb must be the calling itself: "I'll wait for your call back" is a request.
_SELF_CALLBACK = _rx(
    r"\b(?:i'll|i will|i shall|let me|i can|we'll|we will)\s+(?:just\s+|then\s+|maybe\s+|try to\s+)?"
    r"(?:call|ring|phone)\b|\bcan i call\b|\b(?:asked|told) me to call\b|"
    r"\b(?:call|phone)\s*(?:back\s*)?(?:karunga|karungi|kar lunga|kar lungi|karta hoon|karti hoon|karta hu|karti hu)\b|"
    r"(?:कॉल|फोन|फ़ोन|call|phone)\s*(?:बैक\s*|back\s*)?(?:करूँगा|करूंगा|करूँगी|करूंगी|कर लूँगा|कर लूंगा|कर लूँगी|"
    r"कर लूंगी|करता हूँ|करता हूं|करती हूँ|करती हूं)|"
    r"(?:కాల్|ఫోన్|call|phone)\s*(?:బ్యాక్\s*|back\s*)?(?:చేస్తాను|చేస్తా|చేసుకుంటాను)(?![ఀ-౿])")
# Refusals: a negation bound to a way of being contacted, in the same clause.
_CONTACT_WORDS = r"(?:call ?backs?|calls?|contact|phone|ring|my number|my details|interested|interest)"
_INDIC_CONTACT = (r"(?:కాల్ బ్యాక్|కాల్|ఫోన్|కాంటాక్ట్|నంబర్|నెంబర్|డీటెయిల్స్|వివరాలు|कॉल बैक|कॉल|फोन|फ़ोन|संपर्क|"
                  r"कॉन्टैक्ट|नंबर|डिटेल्स|call|phone)")
# "I didn't get a call back" / "nobody called me" report what happened; they refuse nothing.
_REPORT = r"(?!(?:\s+[\w']+){0,3}\s+(?:get|got|receive|received|came|come|hear|heard)\b)"
_REFUSAL = _rx(
    rf"\b(?:don't|dont|do not|not|never|won't|wont|no need to|no need for){_REPORT}"
    rf"(?:\s+[\w']+){{0,3}}\s+{_CONTACT_WORDS}\b|"
    rf"\bno\s+(?:call ?backs?|calls?|contact)\b|\bnot interested\b|"
    rf"\bcancel\b(?:\s+[\w']+){{0,2}}\s+(?:call ?backs?|calls?|request)\b|"
    rf"{_INDIC_CONTACT}(?:\s+\S+){{0,4}}?\s*"
    # "नहीं तो" is "otherwise"; "नहीं आया / मिला" is "did not come": neither turns anything down.
    r"(?:వద్దు|వద్దండి|అక్కర్లేదు|అవసరం లేదు|नहीं(?! तो)(?! आया| आई| मिला| मिली| हुआ)|नही(?!ं)(?! तो)|मत|\bmat\b|"
    r"\bnahi\b|\bnahin\b|(?<![ऀ-ॿ])न(?= कर| करें| करो| कीजिए)|చేయకండి|తీసుకోకండి|ఇవ్వకండి|కండి(?![ఀ-౿])|"
    r"ొద్దు|ొద్దని|కూడదు)|"
    r"\bzaroorat nahi\b|\bzarurat nahi\b|ज़रूरत नहीं|जरूरत नहीं")
# "Stop calling me", "कॉल करना बंद करो", "కాల్ చేయడం ఆపండి": with any word about calling, anywhere in the
# line (the Hindi stop often comes in its own clause: "..., बंद करो").
_STOP = _rx(r"\bstop\b|बंद कर|बंद करो|बंद कीजिए|ఆపండి|ఆపేయండి|ఆపు(?![ఀ-౿])")
_ANY_CONTACT = _rx(rf"{_CONTACT_WORDS}|{_INDIC_CONTACT}|\bmy number\b|నంబర్|नंबर")
_CLAUSE = re.compile(r"[,.;!?।]+|\s(?:but|however|so|and|బట్|కానీ|लेकिन|पर|इस बार|ఈసారి)\s")


def _clauses(text: str) -> list[str]:
    return [f" {c.strip()} " for c in _CLAUSE.split(_norm(text)) if c.strip()]


# A question about being contacted, or someone else doing it: "Why did you contact me?", "Will the
# courier contact me?", "What time will the delivery reach me?".
_ABOUT_BEING_CONTACTED = _rx(
    r"\b(?:why|did|does|when|what time|how come)\b[^.?!]*\b(?:contact|reach|call|phone)\s+me\b|"
    r"\bwill (?:the|they|he|she|it)\b[^.?!]*\b(?:contact|reach|call|phone)\s+me\b|"
    # "Did you note my number?" asks whether it was taken; it does not ask for a call.
    r"\b(?:did|have|has)\s+(?:you|they|u)\b[^.?!]*\b(?:note|noted|take|took|taken|save|saved|get|got)\b"
    r"[^.?!]*\bmy\b")


# A person of the business reaching the caller: "Can a staff member call me?", "Can someone from the team
# call me?", "Please have a representative ring me" took the callback before the person words were bounded
# to request verbs, and then went to free chat (review of 2026-09-25). Not "my staff call me Ravi", and
# not turned down ("please don't have anyone call me").
_PERSON_CALLS_ME = _rx(
    r"(?<!my )\b(?:staff|team|representative|human|person|operator|receptionist|agent|executive|advisor|adviser|"
    r"manager|someone|somebody|anyone|anybody)(?:\s+members?)?(?:\s+from\s+(?:the|your)\s+(?:team|office|staff))?"
    r"\s+(?:to\s+)?(?:call|phone|ring|contact|reach|get back to)\s+(?:me|us)\b")
_NEGATED = _rx(r"\b(?:don't|dont|do not|never|no need|not)\b")


def _requests_contact(clause: str) -> bool:
    if _SELF_CALLBACK.search(clause) or _ABOUT_BEING_CONTACTED.search(clause):
        return False
    person = _PERSON_CALLS_ME.search(clause)
    return bool(_CONTACT_ME.search(clause) or (person and not _NEGATED.search(clause[:person.start()]))
                or (_OUR_TEAM.search(clause) and _REACH_ME.search(clause)))


def _stops_contact(text: str) -> bool:
    low = _norm(text)
    return bool(_STOP.search(low) and _ANY_CONTACT.search(low))


def refuses_contact(text: str) -> bool:
    """A clause turns contact down and no clause asks for it ("please don't call me back")."""
    if _stops_contact(text):
        return True
    clauses = _clauses(text)
    refused = [c for c in clauses if _REFUSAL.search(c)]
    return bool(refused) and not any(_requests_contact(c) and not _REFUSAL.search(c) for c in clauses)


def asks_our_contact(text: str) -> bool:
    """A question about the business's own number or how to reach it (and no request to be called)."""
    low = _norm(text)
    return bool(_OUR_CONTACT.search(low)) and not re.search(r"\d{5}", low) and not asks_to_be_contacted(text)


def asks_to_be_contacted(text: str) -> bool:
    """The caller wants the business to call or contact them, in some clause they did not turn down."""
    if _stops_contact(text):
        return False
    for clause in _clauses(text):
        if not _requests_contact(clause) or _REFUSAL.search(clause):
            continue
        if _OUR_CONTACT.search(clause) and not re.search(r"\d{5}", clause) and not re.search(
                r"\b(?:me|my)\b|నాకు|నన్ను|నా |मुझे|मुझसे|मेरा|mujhe", clause):
            continue
        return True
    return False


def strip_requests(text: str) -> str:
    """``text`` without its request phrases: "సాత్విక్ అండి, నా డీటెయిల్స్ తీసుకోండి" -> the name."""
    return re.sub(r"\s+", " ", _CONTACT_ME.sub(" ", _norm(text))).strip()


_POSSESSIVE_TAIL = re.compile(r"(?:\s+(?:my|mera|meri|నా|మా|मेरा|मेरी|please|ప్లీజ్))+\s*$")


def split_at_request(text: str) -> tuple[str, str]:
    """The words before the first request phrase and after it: ("సాత్విక్ అండి", "") for "సాత్విక్ అండి,
    నా డీటెయిల్స్ తీసుకోండి". Both empty-safe; a line with no request is all "before"."""
    low = _norm(text)
    m = _CONTACT_ME.search(low) or _OUR_TEAM.search(low)
    if not m:
        return low.strip(), ""
    before = _POSSESSIVE_TAIL.sub("", low[:m.start()].rstrip(" ,.")).strip(" ,.")
    return before, low[m.end():].strip(" ,.")


_CANCELS_CALLBACK = _rx(r"\bcancel\b(?:\s+[\w']+){0,2}\s+(?:call ?backs?|calls?|request)\b|"
                        r"(?:కాల్ బ్యాక్|call back|callback|कॉल बैक)\s*(?:cancel|క్యాన్సిల్|कैंसल|रद्द)")


def cancels_callback(text: str) -> bool:
    return bool(_CANCELS_CALLBACK.search(_norm(text)))


def calls_back_themselves(text: str) -> bool:
    return bool(_SELF_CALLBACK.search(_norm(text)))


def about_being_contacted(text: str) -> bool:
    """"Why did you call me back?", "will the courier contact me?" - a question, not a request."""
    return bool(_ABOUT_BEING_CONTACTED.search(_norm(text)))


# ---- a person, asked for with a verb aimed at a human --------------------------------------------
_PERSON = _pattern(stems=(
    "రియల్ పర్సన్", "రియర్ పర్సన్", "పర్సన్ తో మాట్లాడ", "పర్సన్‌తో మాట్లాడ", "పర్సన్ కి కనెక్ట్", "మనిషితో మాట్లాడ",
    "కస్టమర్ కేర్ కి కనెక్ట్", "కస్టమర్ కేర్ తో మాట్లాడ", "ఎగ్జిక్యూటివ్ తో మాట్లాడ", "ఏజెంట్ తో మాట్లాడ", "ఏజెంట్‌తో మాట్లాడ",
    "ఏజెంట్ కి కనెక్ట్", "ఏజెంట్ తో కనెక్ట్", "కనెక్ట్ చేయండి", "కనెక్ట్ చేస్తారా", "కనెక్ట్ చేయగలరా", "పర్సన్ కనెక్టివిటీ",
    "ఎవరితోనైనా మాట్లాడ", "రియల్ హ్యూమన్", "కాల్ ట్రాన్స్ఫర్", "ట్రాన్స్ఫర్ చేయగల", "ట్రాన్స్ఫర్ చేయండి", "టీంకి ట్రాన్స్ఫర్",
    "టీంతో మాట్లాడ", "టీమ్ తో మాట్లాడ", "టీమ్‌తో మాట్లాడ", "మేనేజర్ తో మాట్లాడ",
    "टीम से बात", "कॉल ट्रांसफर", "असली इंसान", "रियल पर्सन", "पर्सन से बात", "कस्टमर केयर से बात", "कस्टमर केयर से कनेक्ट",
    "एजेंट से बात", "एग्जीक्यूटिव से बात", "किसी से बात करा", "कनेक्ट कर दीजिए", "कनेक्ट करवा", "मैनेजर से बात",
    "insaan se baat", "kisi insaan", "customer care se baat", "customer care se connect", "agent se baat",
    "executive se baat", "manager se baat", "connect kar do", "connect kar dijiye",
    "talk to an agent", "speak to an agent", "speak with an agent", "talk to an advisor", "speak to an advisor",
    "talk to your team", "speak to your team", "talk to a manager", "speak to a manager", "talk to customer care",
    "connect me to customer care",
))
# A price, time or number question is a question even when it says "person" or "customer care".
_FACT_QUESTION = _rx(
    r"\b(?:how much|price|cost|premium|number|timings?|open|close|when)\b|ఎంత|ధర|ప్రీమియం|నంబర్|నెంబర్|ఎప్పుడు|"
    r"టైమింగ్|कितना|कितने|प्राइस|कीमत|नंबर|कब|टाइमिंग")


def asks_for_person(text: str) -> bool:
    low = _norm(text)
    return bool(_PERSON.search(low)) and not _FACT_QUESTION.search(low)


# ---- wanting to buy or to know more ------------------------------------------------------------
_WANTS_MORE = _pattern(stems=(
    "know more", "more details", "more information", "full details", "want to buy", "like to buy",
    "planning to buy", "want to take a policy", "interested in", "how do i buy", "how to buy", "how do i apply",
    "how to apply", "how do i join", "how to join", "what is the process", "want to take", "planning to take",
    "thinking of taking", "looking for a policy", "looking for insurance", "తీసుకుందాం", "తీసుకోవాలని", "కొందాం",
    "लेने का सोच", "लेना चाहते", "want to book", "like to book", "బుక్ చేసుకోవాలని", "बुक करना",
    "మోర్ డీటెయిల్స్", "ఇంట్రెస్టెడ్", "ఇంటరెస్టెడ్", "కొనాలి", "కొనాలని", "కొనాలనుకుంటున్నా",
    "తీసుకోవాలనుకుంటున్నా", "పాలసీ తీసుకోవాలి", "ప్లాన్ తీసుకోవాలి", "ఇంకా తెలుసుకోవాలి", "పూర్తి వివరాలు",
    "ఎక్కువ వివరాలు", "మరిన్ని వివరాలు", "డీటెయిల్స్ కావాలి", "డీటెయిల్స్ తెలుసుకోవాల", "గురించి తెలుసుకోవాల",
    "గురించి కొంచెం చెప్పండి", "ప్రాసెస్", "ఎలా తీసుకోవాలి", "ఎలా అప్లై",
    "और जानना", "ज़्यादा जानकारी", "ज्यादा जानकारी", "पूरी जानकारी", "खरीदना", "लेना चाहता", "लेना चाहती",
    "पॉलिसी लेनी", "प्लान लेना", "डिटेल्स चाहिए", "जानना है", "प्रोसेस", "कैसे लें", "कैसे अप्लाई",
    "aur jaanna", "jyada jankari", "poori jankari", "kharidna", "lena chahta", "lena chahti", "details chahiye",
    "process kya",
))
# A plan or product, and something about taking it: its cover, price, premium or process.
_PRODUCT = _pattern(stems=("plan", "policy", "package", "ప్లాన్", "పాలసీ", "ప్యాకేజ్", "प्लान", "पॉलिसी", "पैकेज"))
_ABOUT_TAKING = _pattern(stems=(
    "cover", "premium", "price", "cost", "benefit", "process", "apply", "buy", "join", "enrol", "enroll",
    "కవర్", "కవరేజ్", "ప్రీమియం", "ధర", "ఎంత", "బెనిఫిట్", "ప్రాసెస్", "అప్లై",
    "कवर", "प्रीमियम", "कीमत", "कितना", "कितने", "बेनिफिट", "प्रोसेस", "अप्लाई",
))
_NOT_WANTING = _pattern(stems=("not interested", "don't want", "do not want", "no need", "లేదు", "వద్దు", "नहीं", "नही"))
# Hours and directions are facts, not interest in buying ("I want to know more about your timings").
_HOURS_OR_PLACE = _pattern(stems=(
    "timing", "open", "close", "hours", "where", "address", "location", "direction", "ఎక్కడ", "ఎప్పుడు", "టైమింగ్",
    "అడ్రస్", "कहाँ", "कहां", "कब", "टाइमिंग", "पता",
))


_BUYS = _pattern(stems=(
    "want to buy", "like to buy", "want to purchase", "planning to buy", "i'll buy", "i will buy", "buy చేయాలి",
    "buy చేస్తాను", "కొనాలి", "కొనాలని", "కొనాలనుకుంటున్నా", "కొంటాను", "తీసుకోవాలనుకుంటున్నా", "పాలసీ తీసుకోవాలి",
    "ప్లాన్ తీసుకోవాలి", "తీసుకుంటాను", "खरीदना", "खरीदूँगा", "खरीदूंगा", "buy करनी", "buy करना", "लेना चाहता",
    "लेना चाहती", "पॉलिसी लेनी", "प्लान लेना", "kharidna", "lena chahta", "lena chahti",
))


_ABOUT = _pattern(stems=("about", "regarding", "గురించి", "కోసం", "के बारे", "बारे में", "ke bare"))


def names_a_topic(text: str) -> bool:
    """A plan, a product word or "about ...": what the call is about, never the caller's name."""
    low = _norm(text)
    return bool(_PRODUCT.search(low) or _ABOUT_TAKING.search(low) or _ABOUT.search(low))


def wants_to_buy(text: str) -> bool:
    """"I want to buy the gold plan", "నేను గోల్డ్ ప్లాన్ కొనాలనుకుంటున్నాను" - not a question about it."""
    low = _norm(text)
    return bool(_BUYS.search(low)) and not _NOT_WANTING.search(low)


def wants_more(text: str) -> bool:
    """Interest in buying or knowing more, stated positively: "I want to know more", "కొనాలని", or a
    question about a plan's cover, premium or process ("ప్లాటినం ప్లాన్ ప్రీమియం ఎంత?")."""
    low = _norm(text)
    if _NOT_WANTING.search(low) or _HOURS_OR_PLACE.search(low):
        return False
    return bool(_WANTS_MORE.search(low) or (_PRODUCT.search(low) and _ABOUT_TAKING.search(low)))


# ---- why are my details being taken? -------------------------------------------------------------
# "Why do you need my number?", "four number for what?" (for what is my number), "for what reason
# you took my number?", "नंबर किस लिए चाहिए?", "నా నంబర్ ఎందుకు?". On 21fd9a (2026-09-25) the
# caller asked twice and was read their number back, then handed over - never told. The model is
# not allowed to talk about call backs, so only the engine can answer this.
_DETAIL = r"(?:number|phone|mobile|details|name|contact|info|information)"
_WHY_DETAILS = _rx(
    rf"\bwhy\b[^.?!,]*\b(?:need|want|take|took|taking|ask|asking|asked|collect|note|noting|require)\b[^.?!,]*"
    rf"\b{_DETAIL}\b|"
    rf"\b{_DETAIL}\b[^.?!,]{{0,20}}\b(?:for what|what for)\b|"
    rf"\b(?:for what|what is the|what's the) (?:reason|purpose)\b[^.?!,]*\b{_DETAIL}\b|"
    rf"\bwhat (?:will|would|do|are) you (?:do|doing|going to do|use)\b[^.?!,]*\b{_DETAIL}\b|"
    rf"\bwhy (?:do|did|would|are) (?:you|u)\b[^.?!,]*\b{_DETAIL}\b|"
    r"(?:नंबर|नम्बर|फोन|फ़ोन|डिटेल्स|नाम|जानकारी)[^.?!।]{0,25}(?:क्यों|किस लिए|किसलिए|किस काम)|"
    r"(?:क्यों|किस लिए|किसलिए)[^.?!।]{0,25}(?:नंबर|नम्बर|फोन|फ़ोन|डिटेल्स|नाम)|"
    r"\b(?:number|details|naam)\b[^.?!]{0,25}\b(?:kyun|kyon|kis liye|kisliye)\b|"
    r"(?:నంబర్|నెంబర్|నంబరు|ఫోన్|డీటెయిల్స్|వివరాలు|పేరు)[^.?!]{0,25}(?:ఎందుకు|దేనికి|దేని కోసం|ఎందుకోసం)|"
    r"(?:ఎందుకు|దేనికి)[^.?!]{0,25}(?:నంబర్|నెంబర్|నంబరు|ఫోన్|డీటెయిల్స్|వివరాలు|పేరు)|"
    # "नंबर का क्या करोगे?" / "मेरा नंबर लेकर क्या करेंगे?" (what will you do with my number?) went to the
    # model, which may not talk about call backs (review of 2026-09-25).
    r"(?:नंबर|नम्बर|फोन|फ़ोन|डिटेल्स|नाम|जानकारी)[^.?!।]{0,25}क्या कर(?:ोगे|ेंगे|ेगी|ोगी|ना है|नी है)|"
    r"\b(?:number|details|naam)\b[^.?!]{0,25}\bkya kar(?:oge|enge|egi|ogi)\b|"
    r"(?:నంబర్|నెంబర్|డీటెయిల్స్|వివరాలు|పేరు)[^.?!]{0,25}ఏం చేస్తారు")


# A document's number is not the caller's contact: "why do you need my Aadhaar number for the claim?"
# asks about the rules, and the knowledge base answers it.
_DOCUMENT_NUMBER = _rx(
    r"\b(?:aadhaar|aadhar|pan|passport|policy|account|card|vehicle|registration|claim|booking|order|kyc)\s+"
    r"(?:number|no|details)\b|"
    r"(?:ఆధార్|పాన్|పాస్‌పోర్ట్|పాలసీ|క్లెయిమ్|అకౌంట్|వెహికల్)\s*(?:నంబర్|నెంబర్)|"
    r"(?:आधार|पैन|पासपोर्ट|पॉलिसी|क्लेम|अकाउंट|गाड़ी)\s*(?:नंबर|नम्बर)")


def asks_why_details(text: str) -> bool:
    """The caller asks why their number / details / name are being taken - a question, answered with
    the purpose; never a request for a person, a repeat, or a yes."""
    return bool(_WHY_DETAILS.search(_DOCUMENT_NUMBER.sub(" document ", _norm(text))))


# "Why?" and nothing else: "किसलिए?" at the name question was saved as the name, and "क्यों?" was met with
# the name question again (review of 2026-09-25). Said while a detail is being asked for, it asks why that
# detail is wanted - the engine knows what was asked; on its own it names nothing.
_WHY_ALONE = frozenset(
    _norm(p).strip() for p in (
        "why", "why so", "why is that", "what for", "for what", "for what reason", "why do you need it",
        "why do you want it", "kyun", "kyon", "kyu", "kis liye", "kisliye", "kis liye chahiye",
        "क्यों", "क्यूँ", "क्यूं", "किसलिए", "किस लिए", "क्यों चाहिए", "किसलिए चाहिए", "किस लिए चाहिए", "क्यों जी",
        "ఎందుకు", "ఎందుకండి", "ఎందుకండీ", "ఎందుకు అండి", "దేనికి", "దేనికండి", "ఎందుకోసం", "దేని కోసం",
        "ఎందుకు కావాలి",
    ))


def asks_why(text: str) -> bool:
    """A bare "why?" in any of the three languages (see _WHY_ALONE)."""
    return re.sub(r"[\s.,!?।]+", " ", _norm(text)).strip() in _WHY_ALONE


# ---- polite refusals and "later" ------------------------------------------------------------------
# "It's okay", "పర్వాలేదు", "कोई बात नहीं" in reply to "someone can call you - your name?" turn it
# down; the yes/no extractor read them as yes. Whole short replies only. Not "that's fine", "it's fine"
# or "no problem": in Indian English those usually say yes ("That's fine" to "shall I book?" books).
_SOFT_DECLINES = frozenset(
    _norm(p).strip() for p in (
        "it's okay", "its okay", "that's okay", "thats okay", "it's ok", "that's ok", "no problem thanks",
        "never mind", "leave it", "not needed", "no need", "not required", "it's alright", "that's alright",
        "పర్వాలేదు", "పర్లేదు", "పర్వాలేదు అండి", "పర్లేదు అండి", "అవసరం లేదు", "అవసరం లేదండి", "వద్దులే", "వద్దులే అండి",
        "कोई बात नहीं", "रहने दो", "रहने दीजिए", "ज़रूरत नहीं", "जरूरत नहीं", "ज़रूरत नहीं है", "जरूरत नहीं है",
        "koi baat nahi", "rehne do", "rehne dijiye",
    ))
_DEFERS = _rx(
    r"\b(?:later|think about it|let me think|i'll think|will think|i will think|some other time|next time|"
    r"not now|not today|another time)\b|\b(?:need|want|have) to think\b|"
    r"\b(?:discuss|check|talk|consult)\s+(?:it\s+|this\s+)?with (?:my|the)\b|"
    r"ఆలోచి|తర్వాత|ఇంకోసారి చెప్తా|మళ్ళీ చెప్తా|సోచ|सोच|बाद में|फिर कभी|अगली बार|घर पर (?:बात|पूछ)|"
    r"\bbaad mein\b|\bsoch\b")


def soft_declines(text: str) -> bool:
    """A polite, whole-reply "no" that the yes/no extractor would take for a yes."""
    bare = re.sub(r"[\s.,!?।]+", " ", _norm(text)).strip()
    return bare in _SOFT_DECLINES


def defers(text: str) -> bool:
    """"Later", "let me think", "తర్వాత చెప్తాను": not now - never consent, never a name. So is "I will call
    back" / "నేను మళ్ళీ కాల్ చేస్తాను" / "मैं फिर से कॉल करूँगा": the caller will call themselves (the Telugu
    one was saved as a name and taken as a yes, review of 2026-09-25). A call asked for ("call me back",
    "can you call me again") is not one: the calling must be the caller's own (see _SELF_CALLBACK)."""
    low = _norm(text)
    return len(low.split()) <= 8 and bool(_DEFERS.search(low) or _SELF_CALLBACK.search(low))


# ---- stating what they want -------------------------------------------------------------------------
# "నేను మాస్టర్ చేయాలనుకుంటున్నాను" (I want to do a master's), "నాకు హెల్త్ ఇన్సూరెన్స్ కావాలి", "मुझे
# गाइडेंस चाहिए", "I need a sofa": the most common way a caller says they want the business's service.
# The 45747a caller said it three times and left with nothing saved (2026-09-25).
_WANT = _rx(
    r"\b(?:i want|i need|i'd like|i would like|i am looking for|i'm looking for|looking for|planning to|"
    r"i'm planning|i am planning|we want|we need)\b|"
    r"[ఀ-౿]+ాలనుకుంటున్న|[ఀ-౿]+ాలని ఉంది|కావాలి|కావాలండి|"
    r"चाहिए|करना है|करनी है|लेना है|लेनी है|करना चाहता|करना चाहती|चाहता हूँ|चाहता हूं|चाहती हूँ|चाहती हूं|"
    r"\bchahiye\b|\bkarna hai\b")
# Not a want for the business's service: time, a minute, a negation, hours and directions, or wanting to
# think it over first ("I want to think about it", "నేను ఆలోచించాలనుకుంటున్నాను" were taken as a yes).
_NOT_A_WANT = _rx(
    r"\b(?:time|minute|second|moment)\b|టైం|టైమ్|సమయం|నిమిషం|समय|मिनट|సెకండ్|"
    r"\b(?:don't|do not|not)\b|వద్దు|అక్కర్లేదు|లేదు|नहीं चाहिए|नहीं|\bnahi\b|"
    r"\b(?:think|discuss|consult)\b|\b(?:check|talk) (?:it )?with\b|\bask my\b|ఆలోచి|सोच|\bsoch\b")


_ASKING = re.compile(r"(?:do|does|did|should|will|would|can|could|is|are|am|shall|must)")


def states_a_want(text: str) -> bool:
    """The caller says what they want ("I need", "కావాలి", "चाहिए") - interest in the business's service."""
    if "?" in (text or ""):
        return False                 # "do I need a referral?" asks about a rule; it wants nothing
    for clause in _clauses(text):
        if _ASKING.match(clause.strip()):
            continue
        if _WANT.search(clause) and not _NOT_A_WANT.search(clause) and not _HOURS_OR_PLACE.search(clause):
            return True
    return False


# ---- "I already told you" --------------------------------------------------------------------------
# Told to the agent, and asked again: "why do you ask for a referral?" asks about a rule, and "the doctor
# told me I need a root canal" or "I told the agent already - what's the claim status?" are not about us.
_ALREADY_TOLD = _rx(
    r"\balready told you\b|\bi (?:already )?told you\b|\bi (?:just )?said\b[^.?!]*\b(?:before|already|earlier)\b|"
    r"\bwhy (?:are|do) you (?:keep )?ask(?:ing)?(?: me)?(?: (?:again|that again|the same)\b|\s*(?:[?.!,]|$))|"
    r"\basking (?:me )?again\b|"
    # Not "అడిగారు కదా" (you asked, right?): it is how a repeat request starts ("...డీటెయిల్స్ అడిగారు కదా,
    # మళ్ళీ ఒకసారి చెప్పరా?"), and it moved that one to the knowledge base (review of 2026-09-25).
    r"మీకు[^.?!,]{0,25}చెప్ప|చెప్పాను కదా|చెప్పానా|చెప్పాగా|మళ్ళీ ఎందుకు అడుగు|ఎందుకు మళ్ళీ అడుగు|"
    r"(?:आपको|आप को|तुमको|तुम्हें)[^.?!,।]{0,25}बता|मैंने[^.?!,।]{0,25}बताया|बताया ना|बता चुका|बता चुकी|पहले ही बता|"
    r"(?:फिर से|दोबारा|बार बार) क्यों पूछ|क्यों (?:फिर से|दोबारा|बार बार) पूछ|\bbataya tha na\b|\bphir se kyun puch|"
    # Without "you" or "I", and at the start of the reply: "बताया तो था", "बता दिया ना", "पहले बता दिया",
    # "मैंने बोला था", "చెప్పానుగా", "ఇంతకుముందే చెప్పాను" were saved as the caller's name (review of
    # 2026-09-25). A third person telling ("डॉक्टर ने बताया था कि ...") or telling someone else ("ఏజెంట్ కి
    # ఇంతకుముందే చెప్పాను", "मैंने डॉक्टर को बता दिया") is not about us: without "you", only at the start.
    r"बताया तो था|बताया था ना|बता दिया ना|बोल दिया ना|"
    r"^\s*(?:पहले|अभी|already|ऑलरेडी)(?: ही)? (?:बताया|बता दिया|बता चुक|बोला|बोल दिया)|"
    r"मैंने(?:(?!को |से )[^.?!,।]){0,25}(?:बोला|कहा|बता दिया)|^\s*(?:बताया|बता दिया|बोला|बोल दिया|कहा था)|"
    r"\bmaine\b(?:(?!\bko\b)[^.?!]){0,25}\b(?:bataya|bola|kaha)\b|^\s*(?:bataya|bola|bata diya|bol diya)\b|"
    r"^\s*(?:pehle|abhi|already)\s+(?:hi\s+)?(?:bataya|bata diya|bola)\b|\bbata diya na\b|"
    r"చెప్పానుగా|చెప్పాను గా|చెప్పాను కద|"
    r"^\s*(?:ఇంతకు ?ముందే|ముందే|ఇప్పుడే|ఆల్రెడీ|already) చెప్పా(?:ను|నుగా|నండి|గా|ం)(?![ఀ-౿])")


def complains_already_told(text: str) -> bool:
    """"Why are you asking again? I told you" - a complaint about being asked twice, never "repeat"."""
    return bool(_ALREADY_TOLD.search(_norm(text)))


def names_a_product(text: str) -> bool:
    """A plan, a policy, a package - what a callback business sells."""
    return bool(_PRODUCT.search(_norm(text)))
