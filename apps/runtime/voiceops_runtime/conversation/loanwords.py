"""English words a caller said, written back in Telugu or Hindi script by speech recognition.

Sarvam transcribes a Telugu caller's "no", "okay", "thank you", "bye" as "నో", "ఓకే", "థాంక్యూ",
"బాయ్", and a Hindi caller's as "नो", "ओके", "थैंक यू", "बाय". The engine's word lists know the
English and the native words, not these, so in the replay of 2026-09-25 "ఆ కరెక్ట్." ("yes,
correct") to "shall I confirm?" was met with "sorry, I didn't catch that", and "థాంక్యూ. బాయ్."
went to free chat instead of a goodbye.

Rather than add every script spelling to every list, the few words that carry a caller's intent
are put back into English once, before anything tries to understand the turn. The set is kept
small and whole-word on purpose: this is not a transliterator, and a Telugu or Hindi word that
happens to sound like an English one must never be rewritten.
"""
from __future__ import annotations

import re
import unicodedata

# script spelling -> the English word. Whole words only (see _WORD).
_TO_ENGLISH: dict[str, str] = {
    # Telugu script
    "నో": "no", "ఎస్": "yes", "యస్": "yes", "యెస్": "yes", "ఓకే": "okay", "ఒకే": "okay", "ఓకె": "okay",
    "కరెక్ట్": "correct", "డన్": "done", "థాంక్యూ": "thank you", "థాంక్స్": "thanks", "థ్యాంక్యూ": "thank you",
    "థ్యాంక్స్": "thanks", "థాంక్": "thank", "థ్యాంక్": "thank", "బాయ్": "bye", "బై": "bye",
    "సారీ": "sorry", "హలో": "hello", "ప్లీజ్": "please", "స్పీక్": "speak", "ఇంగ్లీష్": "english",
    "ఇంగ్లిష్": "english",
    # Devanagari
    "नो": "no", "यस": "yes", "येस": "yes", "ओके": "okay", "ओकै": "okay", "करेक्ट": "correct", "डन": "done",
    "थैंक्यू": "thank you", "थैंक्स": "thanks", "थैंक": "thank", "बाय": "bye", "सॉरी": "sorry", "हेलो": "hello",
    "हैलो": "hello", "प्लीज": "please", "प्लीज़": "please", "स्पीक": "speak", "इंग्लिश": "english",
    # Paying: an order's "cash, UPI or card?" never understood "यूपीआई", looped, handed off, and saved
    # "यूपीआई" as the caller's name (review of 2026-09-25). None of these is a Hindi or Telugu word.
    "यूपीआई": "upi", "कैश": "cash", "कार्ड": "card", "पेटीएम": "paytm", "फोनपे": "phonepe", "फ़ोनपे": "phonepe",
    "जीपे": "gpay", "యూపీఐ": "upi", "క్యాష్": "cash", "కార్డ్": "card", "కార్డు": "card", "పేటీఎం": "paytm",
    "ఫోన్పే": "phonepe", "జీపే": "gpay",
}
# Two-word and joined forms the word table cannot hold ("ఫోన్‌పే" is joined by a zero-width non-joiner).
# Not "फोन पे" / "ఫోన్ పే": in Hindi that is also "on the phone".
_PAY_AS = {"गूगल पे": "google pay", "గూగుల్ పే": "google pay", "ఫోన్‌పే": "phonepe", "फ़ोन‌पे": "phonepe"}
# Letter names as Sarvam writes them when a caller spells something out ("ఎస్ ఏ టి డబ్ల్యూ ఐ కే" is
# S-A-T-W-I-K). In a spelled run, "ఎస్" is the letter S, not "yes".
_LETTER_NAMES = frozenset((
    "ఏ", "బీ", "సీ", "డీ", "ఈ", "ఎఫ్", "జీ", "హెచ్", "ఐ", "జే", "కే", "ఎల్", "ఎం", "ఎన్", "ఓ", "పీ", "క్యూ", "ఆర్",
    "ఎస్", "టీ", "టి", "యూ", "యు", "వీ", "డబ్ల్యూ", "ఎక్స్", "వై", "జెడ్",
    "ए", "बी", "सी", "डी", "ई", "एफ", "जी", "एच", "आई", "जे", "के", "एल", "एम", "एन", "ओ", "पी", "क्यू", "आर",
    "एस", "टी", "यू", "वी", "डब्ल्यू", "एक्स", "वाई", "ज़ेड", "जेड",
))
_SPELLED_RUN = 3          # this many letter names in one turn means the caller is spelling
_YES_LETTERS = frozenset(("ఎస్", "యస్", "యెస్", "यस", "येस"))
_INDIC = "ऀ-ॿఀ-౿"
_WORD = re.compile(rf"[{_INDIC}\w']+")


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


_TO_ENGLISH = {_nfc(k): v for k, v in _TO_ENGLISH.items()}
_LETTER_NAMES = frozenset(_nfc(w) for w in _LETTER_NAMES)
# "నో మోర్" alone is "no more (questions)": only "to know more" and "know about" are about knowing.
_KNOW_AS = {_nfc("టు నో మోర్"): "to know more", _nfc("టు నో"): "to know", _nfc("నో అబౌట్"): "know about"}
_KNOW = re.compile(rf"(?<![{_INDIC}])({'|'.join(_KNOW_AS)})(?![{_INDIC}])")
# "బై" / "बाय" is also the English "buy": "నాకు హెల్త్ పాలసీ బై చేయాలి" (I want to buy a health policy)
# was a goodbye, and the call ended on its first turn. Before a verb or "one", it is buying.
_BUY = re.compile(_nfc(rf"(?<![{_INDIC}])(?:బై|बाय)(?=\s+(?:చేయ|చేస|చేసు|చేద్దా|కొన|వన్|కర|कर|की|वन))"))
_PAY_AS = {_nfc(k): v for k, v in _PAY_AS.items()}
_PAY = re.compile(rf"(?<![{_INDIC}])({'|'.join(map(re.escape, _PAY_AS))})(?![{_INDIC}])")


def to_english(text: str) -> str:
    """``text`` with the script-written English words above put back into English.

    Everything else - native words, numbers, punctuation, spacing - is left exactly as it was.
    """
    if not text:
        return text
    text = _nfc(text)
    # "టు నో" / "నో మోర్" / "నో అబౌట్" is the English "know", not "no": "ఐ వాంట్ టు నో మోర్ అబౌట్ ది
    # సిల్వర్ ప్లాన్" (a real call) declined the offer it was answering.
    text = _KNOW.sub(lambda m: _KNOW_AS[m.group(1)], text)
    text = _BUY.sub("buy", text)
    text = _PAY.sub(lambda m: _PAY_AS[m.group(1)], text)
    words = _WORD.findall(text)
    spelling = sum(1 for w in words if w in _LETTER_NAMES) >= _SPELLED_RUN

    def swap(match: re.Match) -> str:
        word = match.group()
        if spelling and word in _YES_LETTERS:
            return word
        return _TO_ENGLISH.get(word, word)

    return _WORD.sub(swap, text)
