"""What a model reply says about calling the caller back, one sentence at a time.

A callback is real only once take_message has saved it, and only the engine runs take_message. The
model used to be told to "offer to take a message", and it turned that into promises: on a real
Telugu call (2026-09-25) it said three times "నేను team కి చెప్పి మీకు call back వచ్చేలా message
తీసుకుంటాను" (I'll tell the team and take a message so they call you) and nothing was recorded.

classify() tells the engine what a sentence did, so it can keep the conversation honest:
  "offer"        a yes/no question offering a call back or a message  -> the engine waits for the answer
  "asks_contact" the caller's name / number / details being asked for -> the engine collects them
  "promise"      someone will call or contact THIS caller, or their details were passed on -> offer
  "no_info"      "I don't have that detail" / "I'm not sure"          -> the engine offers a call

Each needs its object, not just a word (review of 2026-09-25): "would you like our contact number?"
offers our number, not a call back; "the policy comes to your phone" does not ask for the phone;
"our call centre is open 24 hours" and "you can call us" are answers, not promises.
"""
from __future__ import annotations

import re
import unicodedata


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _re(pattern: str) -> re.Pattern[str]:
    return re.compile(_nfc(pattern), re.I)


_TE = "ఀ-౿"
_SENTENCE = re.compile(r"(?<=[.!?।])\s+")

# ---- offers: a yes/no question whose object is a call back or a message ---------------------------
_OFFER_ASK = _re(
    r"(?:shall|should|can|may|could) (?:i|we|our|the|someone)\b|would you like|do you want|want me to|"
    r"మంటారా|మనంటారా|ఇవ్వమంటారా|తీసుకోమంటారా|పంపించమంటారా|తీసుకోవాలా|తీసుకోవచ్చా|చేయమంటారా|చేయాలా|చేయనా|"
    r"తీసుకోనా|పంపనా|పంపించనా|ఇవ్వనా|"
    r"ले लूँ|ले लूं|कर दूँ|कर दूं|करवा दूँ|करवा दूं|भेज दूँ|भेज दूं|दे दूँ|दे दूं|चाहेंगे|चाहते हैं|करे\?|करें\?")
_CALLBACK_OBJECT = _re(
    r"message|call ?back|callback|call you|ring you|contact you|get back to you|leave your details|a call\b|"
    r"give you a call|(?:pass|send|share|forward|give)\b[^?]*\byour (?:details|number|name)|"
    r"(?:టీమ్|టీం|team)[^?]*(?:కి|కు)\s*(?:పంప|ఇవ్వ)|వివరాలు[^?]*(?:పంపనా|పంపించనా|ఇవ్వనా)|"
    r"మెసేజ్|కాల్ బ్యాక్|మీకు[^.?!]*(?:కాల్|call|ఫోన్)|మిమ్మల్ని[^.?!]*(?:సంప్రదించ|కాంటాక్ట్)|మీ వివరాలు ఇస్త|"
    r"संदेश|मैसेज|कॉल बैक|आपको[^.?!।]*(?:कॉल|फोन)|आपसे[^.?!।]*संपर्क|अपनी डिटेल्स")
_OUR_NUMBER = _re(r"our (?:contact |phone )?number|ఫోన్ నంబర్ చెప్ప|నంబర్ చెప్పమంటారా|नंबर बता|हमारा नंबर")

# ---- the caller's details being asked for ---------------------------------------------------------
_ASKS_CONTACT = _re(
    r"your (?:name|number|phone|mobile|contact|details)|best way to reach you|how (?:can|should) (?:we|they) reach|"
    r"మీ (?:పేరు|ఫోన్|నెంబర్|నంబర్|మొబైల్|contact|కాంటాక్ట్|వివరాలు|డీటెయిల్స్|details)|"
    r"आपका (?:नाम|नंबर|फ़ोन|फोन|मोबाइल)|अपना (?:नाम|नंबर)|आपकी (?:डिटेल्स|जानकारी)")
_REQUEST_VERB = _re(
    r"\b(?:share|tell|give|provide|may i have|can i get|could i get|could i have)\b|what is|what's|"
    r"చెప్పండి|చెప్పగలరా|చెప్తారా|చెబుతారా|ఇవ్వండి|ఇస్తారా|बताइए|बताएं|बता दीजिए|दीजिए|दे दीजिए|बताएँ")
# "The policy comes to your phone", "your details are safe", "your name will appear on the policy",
# and details for advice, not for a call: "could you share your details like age and family size?".
_CONTACT_STATE = _re(
    r"(?:on|to) your (?:phone|mobile)|మీ ఫోన్ (?:కి|లో)|आपके (?:फोन|मोबाइल) पर|safe|సురక్షిత|सुरक्षित|"
    r"will appear|appear on|already|ఇప్పటికే|पहले से|"
    r"\bdetails? (?:like|such as)\b|\b(?:age|family size|medical history|health condition)\b|వయసు|కుటుంబ|"
    r"उम्र|परिवार")

# ---- promises -------------------------------------------------------------------------------------
_PROMISE = _re(
    # someone will call / contact YOU
    r"\b(?:team|they|someone|somebody|we|advisor|doctor|executive|agent|manager|staff|our \w+)\b[^.?!]*"
    r"\b(?:will|'ll|shall)\s+(?:call|contact|reach out to|reach|get in touch with|get back to|ring|phone)\s+you\b|"
    r"\b(?:team|they|someone|somebody|we|advisor|executive|agent|staff|our \w+)\b[^.?!]*"
    r"\b(?:will|'ll)\s+(?:give you a call|be in touch)\b|"
    r"\bwe'll\s+(?:call|contact|get back to)\s+you\b|"
    r"\byou(?:'ll| will)\s+(?:receive|get)\s+a\s+call\b|\bexpect a call\b|\bget back to you\b|"
    r"\byou(?:'ll| will)\s+be\s+(?:contacted|called)\b|"
    r"\b(?:will|'ll)\s+be in touch\b|\byou(?:'ll| will)\s+hear from\b|"
    r"\bi(?:'ll| will)\s+(?:make sure|get|ensure|have)\b[^.?!]*\b(?:someone|team|advisor)\b[^.?!]*\b(?:call|contact)|"
    # I will relay it
    r"\bi(?:'ll| will| shall| am going to)\b[^.?!]*"
    r"\b(?:check|take|pass|note|arrange|send|forward|inform|have|ask|let)\b"
    r"[^.?!]*\b(?:team|message|details|request|someone|staff|advisor|manager|doctor|them)\b|"
    # I have relayed it
    r"\bi(?:'ve| have)\s+(?:passed|let|informed|told|noted|sent|forwarded|shared)\b[^.?!]*"
    r"\b(?:team|them|staff|request|message|details|know)\b|"
    # Telugu: a call to you, or the team contacting you
    r"(?:మీకు|మిమ్మల్ని)[^.?!]*(?:కాల్|call|ఫోన్)[^.?!]*(?<![" + _TE + r"])(?:వస్తుంది|వస్తారు|చేస్తారు|చేస్తుంది)|"
    r"(?:టీమ్|టీం|team|వాళ్ళు|అడ్వైజర్|ఎవరైనా)[^.?!]*(?:సంప్రదిస్తారు|కాంటాక్ట్ చేస్తారు|రిప్లై ఇస్తారు|మాట్లాడతారు|"
    r"కాల్ చేస్తారు|ఫోన్ చేస్తారు|call చేస్తారు|సంప్రదిస్తుంది|కాంటాక్ట్ చేస్తుంది|మాట్లాడుతుంది|కాల్ చేస్తుంది|"
    r"కాల్ చేసి[^.?!]*చెబుతారు)|వచ్చేలా|"
    # Hindi: someone will call / contact you
    r"(?:आपको|आपसे)[^.?!।]*(?:कॉल|फोन|फ़ोन|संपर्क)[^.?!।]*(?:करेंगे|करेगी|करेगा|कर लेंगे)|"
    r"आपसे[^।?!]*बात कर(?:ेंगे|ेगी|ेगा)|आपको[^।?!]*(?:कॉल|फोन|फ़ोन) आ जाएगा|"
    r"(?:टीम|सलाहकार|कोई)[^.?!।]*(?:कॉल|फोन|संपर्क)\s*(?:करेंगे|करेगी|करेगा)")
# Relaying in the first person needs a team or message object: "మా టీమ్ కి చెప్పి ... తీసుకుంటాను".
_TEAMISH = _re(r"team|టీమ్|టీం|మెసేజ్|message|టీమ్‌కి|टीम|मैसेज|संदेश")
_TE_FIRST_FUTURE = re.compile(_nfc(r"(?<![" + _TE + r"])[" + _TE + r"]+(?:తాను|టాను)(?![" + _TE + r"])"))
_HI_FIRST_FUTURE = re.compile(_nfc(r"मैं[^.?!।]*(?:ूँगी|ूंगी|ूँगा|ूंगा|ती हूँ|ती हूं|ता हूँ|ता हूं)"))
_DETAILS_TAKEN = _re(
    r"(?:details|వివరాలు|డీటెయిల్స్|जानकारी|डिटेल्स)[^.?!]*(?:తీసుకుంటాను|తీసుకున్నాను|taken|noted|ले ली|ले लेती)|"
    r"(?:have|'ve) (?:taken|noted|saved) (?:your|the) (?:details|number|name)|नोट कर लिया|नोट कर ली")
_EN_CONNECT = re.compile(r"\b(?:i'll|i will|let me)\b[^.?!]*\b(?:connect|transfer|put you through)\b"
                         r"|\bteam member will\b", re.I)
_I_CAN_OFFER = _re(r"\bi can (?:take|pass|leave|note|arrange)\b[^.?!]*\b(?:message|details|team)\b|తీసుకోగలను|పంపగలను")

# ---- "I don't have that" -------------------------------------------------------------------------
_NO_INFO = _re(
    r"i don't have|i do not have|not (?:have|got) (?:that|those|the) (?:detail|information)|i'm not sure|"
    r"i am not sure|i don't know|i do not know|isn't available|not available (?:to me|with me)|"
    r"నా దగ్గర లేదు|నా దగ్గర లేవు|సమాచారం లేదు|వివరాలు లేవు|details లేవు|తెలియదు|తెలియవు|అందుబాటులో లేదు|"
    r"मेरे पास नहीं|जानकारी नहीं है|उपलब्ध नहीं|पक्का नहीं पता|पता नहीं")


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(_nfc(text or "")) if s.strip()]


def classify(sentence: str) -> str | None:
    """"offer" | "asks_contact" | "promise" | "no_info" | None, for ONE sentence of a reply."""
    s = _nfc(sentence or "")
    question = s.rstrip().endswith("?")
    if question and _OFFER_ASK.search(s) and _CALLBACK_OBJECT.search(s) and not _OUR_NUMBER.search(s):
        return "offer"
    if _ASKS_CONTACT.search(s) and (question or _REQUEST_VERB.search(s)) and not _CONTACT_STATE.search(s):
        return "asks_contact"
    if _DETAILS_TAKEN.search(s) or _EN_CONNECT.search(s) or _PROMISE.search(s):
        return "promise"
    if _I_CAN_OFFER.search(s):
        return "offer"
    if _TEAMISH.search(s) and (_TE_FIRST_FUTURE.search(s) or _HI_FIRST_FUTURE.search(s)):
        return "promise"
    return "no_info" if _NO_INFO.search(s) else None


OFFER_ASK = _OFFER_ASK          # "shall I / would you like / చేయమంటారా / कर दूँ": an offer's verb


def kinds(text: str) -> list[str]:
    """The classification of every sentence of ``text`` that talks about calling back."""
    return [k for k in (classify(s) for s in sentences(text)) if k]
