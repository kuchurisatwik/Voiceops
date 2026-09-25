"""Deterministic slot extraction from a caller's transcribed utterance.

The clinic receptionist agent needs a few structured values from what the
caller said (a date, a time, a phone number, a service, a name, a yes/no, a
booking id). This module pulls them out of raw STT text without an LLM, so the
engine can fill slots instantly and only fall back to the model for the rest.

Language coverage
-----------------
* Indian English ("tomorrow at 4 pm", "5th September", "double nine ...").
* Hindi in Devanagari ("कल शाम चार बजे") and romanised Hinglish ("kal shaam 4 baje").
* Telugu in Telugu script ("రేపు సాయంత్రం 4 గంటలకు") and romanised Tenglish
  ("repu evening 4 ki").
* Code switching between any of these in one utterance. Numbers may be digits
  (ASCII, Devanagari or Telugu) or number words in any of the three languages.

Design
------
Every extractor is a pure function over the text. The text is first normalised
(:class:`_Text`): Unicode NFC, native-script digits mapped to ASCII, sentence
punctuation stripped, and number words replaced by digits ("chaar" -> "4",
"పది" -> "10", "twenty five" -> "25") while remembering where each token came
from so ``SlotHit.raw`` can quote the caller's own words. The individual
extractors then work on the numerised text with small keyword tables, one
section per slot. ``extract_all`` runs them all and uses the ``expecting`` hint
(the slot the agent just asked for) to accept bare answers such as "4" or
"Ravi" and to boost the confidence of the expected slot.

Normalisation choices worth knowing:

* "kal" / "कल" is ambiguous in Hindi (yesterday or tomorrow); in a booking
  context it is always treated as tomorrow. "parso" / "ellundi" is day after
  tomorrow. Dates are never returned in the past - they roll to the next
  occurrence (next week / next month / next year).
* A weekday name resolves to its next occurrence; the same weekday as today
  means next week (a caller who wants today says "today").
* Times without an am/pm or period word use clinic hours: 1-7 -> PM, 8-12 -> AM.
* Phone numbers are returned as 10 digits; a leading "+91"/"91" or "0" is
  stripped. Anything with fewer than 10 digits is rejected.
"""
from __future__ import annotations

import datetime
import re
import unicodedata
from dataclasses import dataclass, replace

from voiceops_runtime.conversation import caller_requests as RQ
from voiceops_runtime.conversation.loanwords import to_english

__all__ = [
    "SlotHit",
    "digits_from_words",
    "extract_all",
    "extract_booking_id",
    "extract_date",
    "extract_name",
    "extract_phone",
    "extract_service",
    "extract_time",
    "extract_yes_no",
]


@dataclass
class SlotHit:
    """One extracted slot value.

    ``value`` is normalised per slot: date -> "YYYY-MM-DD"; time -> "HH:MM" (24h);
    phone_number -> 10 digits; service -> the catalogue entry as given; yes_no ->
    "yes" | "no"; customer_name -> title-cased name; booking_id -> "bkg_<hex>".
    ``raw`` is the substring of the caller's utterance that produced the value.
    ``introduced`` is True for a name the caller introduced ("my name is", "I am", "मेरा नाम",
    "నా పేరు"), as opposed to capitalised words or a bare answer, which may be anything.
    """

    slot: str
    value: str
    confidence: float
    raw: str
    introduced: bool = False


def _lang(language: str | None) -> str | None:
    """Reduce a language tag ("hi-IN", "te", "en-IN") to "hi" | "te" | "en" | None."""
    if not language:
        return None
    head = language.lower().split("-")[0].split("_")[0]
    return head if head in {"hi", "te", "en"} else None


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _nfc_keys(table: dict) -> dict:
    """Keyword tables are looked up against NFC text, so their keys must be NFC too."""
    return {_nfc(k): v for k, v in table.items()}


# Letters of the three scripts we handle; used as word boundaries in place of ``\b`` (which does not
# understand Devanagari/Telugu vowel signs).
_L = "a-zऀ-ॿఀ-౿"


def _alt(words) -> str:
    """Regex alternation of literal words, longest first so "day after tomorrow" beats "tomorrow"."""
    return "|".join(re.escape(_nfc(w)) for w in sorted(words, key=len, reverse=True))


def _phrase_re(words) -> re.Pattern[str]:
    return re.compile(rf"(?<![{_L}])(?:{_alt(words)})(?![{_L}])")


# ---------------------------------------------------------------------------
# Text normalisation and number words
# ---------------------------------------------------------------------------

_DIGIT_TRANS = str.maketrans(
    {chr(ord("०") + i): str(i) for i in range(10)} | {chr(ord("౦") + i): str(i) for i in range(10)}
)
_HARD_PUNCT_RE = re.compile("[,;!?()\\[\\]{}\"“”‘’।]")
_SENTENCE_DOT_RE = re.compile(r"\.(?=\s|$)")
_LOOSE_SEP_RE = re.compile(r"(?<!\d)[:/\-]|[:/\-](?!\d)")  # keep : / - only between digits (16:00, 05/09)
_NUMBER_TOKEN_RE = re.compile(r"^\+?\d+$")

# Number words -> integer. English, Hindi (romanised + Devanagari) and Telugu (romanised + script).
_NUMBER_WORDS_EN: dict[str, int] = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50,
}
_NUMBER_WORDS_HI: dict[str, int] = _nfc_keys({
    "shunya": 0, "sifar": 0, "ek": 1, "do": 2, "teen": 3, "tin": 3, "char": 4, "chaar": 4, "paanch": 5,
    "panch": 5, "pach": 5, "chhe": 6, "che": 6, "cheh": 6, "chha": 6, "saat": 7, "sat": 7, "aath": 8, "ath": 8,
    "nau": 9, "nao": 9, "das": 10, "dus": 10, "gyarah": 11, "gyaarah": 11, "barah": 12, "baarah": 12,
    "terah": 13, "chaudah": 14, "pandrah": 15, "solah": 16, "satrah": 17, "atharah": 18, "unnees": 19,
    "unees": 19, "bees": 20, "ikkis": 21, "baais": 22, "teis": 23, "chaubis": 24, "pachees": 25, "pachchis": 25,
    "chhabbis": 26, "sattais": 27, "atthais": 28, "untis": 29, "tees": 30, "ikattis": 31, "chalis": 40,
    "chaalis": 40, "pachas": 50,
    "शून्य": 0, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "छह": 6, "छः": 6, "छे": 6, "सात": 7,
    "आठ": 8, "नौ": 9, "दस": 10, "ग्यारह": 11, "बारह": 12, "तेरह": 13, "चौदह": 14, "पंद्रह": 15, "पन्द्रह": 15,
    "सोलह": 16, "सत्रह": 17, "अठारह": 18, "उन्नीस": 19, "बीस": 20, "इक्कीस": 21, "बाईस": 22, "तेईस": 23,
    "चौबीस": 24, "पच्चीस": 25, "छब्बीस": 26, "सत्ताईस": 27, "अट्ठाईस": 28, "उनतीस": 29, "तीस": 30, "इकतीस": 31,
    "चालीस": 40, "पचास": 50,
})
_NUMBER_WORDS_TE: dict[str, int] = _nfc_keys({
    "sunna": 0, "okati": 1, "oka": 1, "okka": 1, "rendu": 2, "moodu": 3, "mudu": 3, "nalugu": 4, "naalugu": 4,
    "aidu": 5, "ayidu": 5, "aaru": 6, "aru": 6, "edu": 7, "yedu": 7, "enimidi": 8, "tommidi": 9, "thommidi": 9,
    "padi": 10, "padakondu": 11, "pannendu": 12, "padamoodu": 13, "padmoodu": 13, "padnalugu": 14,
    "padihenu": 15, "padahaaru": 16, "padaharu": 16, "padihedu": 17, "paddenimidi": 18, "pandommidi": 19,
    "iravai": 20, "iravei": 20, "muppai": 30, "muppei": 30, "nalabhai": 40, "nalabai": 40, "yabhai": 50,
    "సున్నా": 0, "ఒకటి": 1, "ఒక": 1, "రెండు": 2, "మూడు": 3, "నాలుగు": 4, "ఐదు": 5, "అయిదు": 5, "ఆరు": 6, "ఏడు": 7,
    "ఎనిమిది": 8, "తొమ్మిది": 9, "పది": 10, "పదకొండు": 11, "పన్నెండు": 12, "పదమూడు": 13, "పద్నాలుగు": 14,
    "పదిహేను": 15, "పదహారు": 16, "పదిహేడు": 17, "పద్దెనిమిది": 18, "పందొమ్మిది": 19, "ఇరవై": 20, "ముప్పై": 30,
    "నలభై": 40, "యాభై": 50,
})
# English digit names as Sarvam writes them when a Telugu or Hindi caller says them in English
# ("ఎయిట్ టూ ఫోర్ డబల్ సెవెన్ ..." on a live call). Script decides the language bucket.
_NUMBER_WORDS_EN_TE: dict[str, int] = _nfc_keys({
    "జీరో": 0, "జిరో": 0, "వన్": 1, "టూ": 2, "టు": 2, "త్రీ": 3, "ఫోర్": 4, "ఫోర": 4, "ఫైవ్": 5, "సిక్స్": 6,
    "సెవెన్": 7, "సెవన్": 7, "ఎయిట్": 8, "ఎయ్ట్": 8, "ఏట్": 8, "నైన్": 9, "టెన్": 10,
})
_NUMBER_WORDS_EN_HI: dict[str, int] = _nfc_keys({
    "ज़ीरो": 0, "जीरो": 0, "वन": 1, "टू": 2, "थ्री": 3, "फोर": 4, "फ़ोर": 4, "फाइव": 5, "फ़ाइव": 5, "सिक्स": 6,
    "सेवन": 7, "एट": 8, "एइट": 8, "नाइन": 9, "टेन": 10,
})
_NUMBER_WORDS_TE.update(_NUMBER_WORDS_EN_TE)
_NUMBER_WORDS_HI.update(_NUMBER_WORDS_EN_HI)
_NUMBER_WORDS: dict[str, int] = {**_NUMBER_WORDS_EN, **_NUMBER_WORDS_HI, **_NUMBER_WORDS_TE}
_NUMBER_LANG: dict[str, str] = (
    dict.fromkeys(_NUMBER_WORDS_EN, "en")
    | dict.fromkeys(_NUMBER_WORDS_HI, "hi")
    | dict.fromkeys(_NUMBER_WORDS_TE, "te")
)
# Romanised number words that are also ordinary words elsewhere ("do" = Hindi 2 / English verb, "oka" = Telugu
# 1 / "a"). They only count as numbers when the language says so or a neighbouring token is numeric.
_AMBIGUOUS_NUMBER_WORDS = {"do", "teen", "char", "sat", "oka", "edu", "padi", "che", "ath", "aru", "tin"}
# Words that make an adjacent ambiguous number word read as a number ("do baje", "teen tareekh").
_NUMBER_CONTEXT_WORDS = {
    _nfc(w) for w in (
        "baje", "bajey", "बजे", "tareekh", "tarikh", "taarikh", "तारीख", "तारिख", "tedi", "తేదీ", "din", "दिन",
        "roju", "rojulu", "rojula", "రోజు", "రోజులు", "gantalaku", "gantalaki", "ganta", "గంటలకు", "గంటకు", "pm",
        "am", "minute", "minutes", "min", "number", "nambar", "నంబర్", "नंबर", "double", "triple",
    )
}
# Half-hour idioms that map straight to an "H:MM" token. Telugu "<number>nnara" forms are generated.
_CLOCK_WORDS: dict[str, str] = {
    "dedh": "1:30", "डेढ़": "1:30", "डेढ": "1:30", "dhai": "2:30", "adhai": "2:30", "ढाई": "2:30",
}
for _word, _n in list(_NUMBER_WORDS_TE.items()):
    if 1 <= _n <= 12:
        _CLOCK_WORDS[_word + ("nnara" if _word.isascii() else "న్నర")] = f"{_n}:30"
_CLOCK_WORDS = _nfc_keys(_CLOCK_WORDS)


@dataclass
class _Tok:
    text: str        # original token (punctuation stripped, original case)
    low: str         # lower-cased
    start: int       # span in the NFC original text
    end: int
    num: int | None = None      # numeric value if the token is a number (digits or number word)
    norm: str = ""              # token as written into the numerised text


class _Text:
    """The utterance in several aligned forms.

    ``original`` is the NFC text; ``tokens`` are its words; ``norm`` is one
    lower-cased, single-spaced string in which number words became digits.
    ``raw(a, b)`` maps a span of ``norm`` back to the caller's own words.
    """

    def __init__(self, text: str, language: str | None = None) -> None:
        self.original = _nfc(text)
        # Every step below replaces one character with one character, so offsets stay aligned.
        cleaned = self.original.translate(_DIGIT_TRANS)
        cleaned = _SENTENCE_DOT_RE.sub(" ", cleaned)
        cleaned = _HARD_PUNCT_RE.sub(" ", cleaned)
        cleaned = _LOOSE_SEP_RE.sub(" ", cleaned)
        self.tokens: list[_Tok] = []
        for m in re.finditer(r"\S+", cleaned):
            word = m.group()
            lead = len(word) - len(word.lstrip("'’."))
            word = word.strip("'’.")
            if word:
                self.tokens.append(_Tok(word, word.lower(), m.start() + lead, m.start() + lead + len(word)))
        _numerise(self.tokens, _lang(language))
        self.norm = " ".join(t.norm for t in self.tokens)
        self._spans: list[tuple[int, int]] = []
        pos = 0
        for t in self.tokens:
            self._spans.append((pos, pos + len(t.norm)))
            pos += len(t.norm) + 1

    def raw(self, start: int, end: int) -> str:
        first = last = None
        for i, (a, b) in enumerate(self._spans):
            if b > start and a < end:
                first = i if first is None else first
                last = i
        if first is None or last is None:
            return self.norm[start:end]
        return self.original[self.tokens[first].start:self.tokens[last].end]


def _numerise(tokens: list[_Tok], lang: str | None) -> None:
    """Fill ``num``/``norm`` on each token: digits stay, number words become digits, tens+units merge."""
    for t in tokens:
        t.norm = t.low
        if _NUMBER_TOKEN_RE.match(t.low):
            t.num = int(t.low.lstrip("+"))
        elif t.low in _CLOCK_WORDS:
            t.norm = _CLOCK_WORDS[t.low]
        elif t.low in _NUMBER_WORDS and (t.low not in _AMBIGUOUS_NUMBER_WORDS or _NUMBER_LANG[t.low] == lang):
            t.num = _NUMBER_WORDS[t.low]
    # Ambiguous words ("do", "teen") become numbers when a neighbour is numeric or a number-context word.
    changed = True
    while changed:
        changed = False
        for i, t in enumerate(tokens):
            if t.num is not None or t.low not in _AMBIGUOUS_NUMBER_WORDS:
                continue
            for j in (i - 1, i + 1):
                if 0 <= j < len(tokens) and (tokens[j].num is not None or tokens[j].low in _NUMBER_CONTEXT_WORDS):
                    t.num = _NUMBER_WORDS[t.low]
                    changed = True
                    break
    # "twenty five" / "iravai okati" -> one number: a units word right after a tens word joins it.
    i = 0
    while i < len(tokens) - 1:
        a, b = tokens[i], tokens[i + 1]
        if (
            a.num is not None and b.num is not None and a.num in (20, 30, 40, 50) and 1 <= b.num <= 9
            and not _NUMBER_TOKEN_RE.match(a.low) and not _NUMBER_TOKEN_RE.match(b.low)
        ):
            a.num += b.num
            a.end, a.text, a.low = b.end, a.text + " " + b.text, a.low + " " + b.low
            del tokens[i + 1]
        i += 1
    for t in tokens:
        if t.num is not None and not _NUMBER_TOKEN_RE.match(t.low):
            t.norm = str(t.num)


_DIGIT_MULTIPLIERS = {"double": 2, "triple": 3, "डबल": 2, "ट्रिपल": 3, "డబుల్": 2, "డబల్": 2, "ట్రిపుల్": 3,
                      "ట్రిపల్": 3}
_PHONE_ONLY_WORDS = {"oh": "0", "o": "0"}  # "nine eight oh four": only read as zero between other digits


def _digit_runs(text: _Text) -> list[tuple[str, int, int]]:
    """Maximal runs of spoken/typed digits as (digits, first_token_index, last_token_index)."""
    runs: list[tuple[str, int, int]] = []
    toks = text.tokens
    i = 0
    while i < len(toks):
        digits, first = "", i
        while i < len(toks):
            t = toks[i]
            bare = t.low.lstrip("+").replace("-", "")
            if bare.isdigit() and bare.isascii():
                digits += bare
            elif t.num is not None:
                digits += str(t.num)
            elif t.low in _DIGIT_MULTIPLIERS and i + 1 < len(toks) and toks[i + 1].num is not None:
                digits += str(toks[i + 1].num) * _DIGIT_MULTIPLIERS[t.low]
                i += 1
            elif t.low in _PHONE_ONLY_WORDS and digits and i + 1 < len(toks) and toks[i + 1].num is not None:
                digits += _PHONE_ONLY_WORDS[t.low]
            else:
                break
            i += 1
        if digits:
            runs.append((digits, first, i - 1))
        else:
            i += 1
    return runs


def digits_from_words(text: str, language: str | None = None) -> str:
    """Collect every spoken or typed digit in ``text`` as one string.

    "nine eight four" -> "984"; Hindi "nau aath chaar" / "नौ आठ चार" -> "984";
    Telugu "tommidi enimidi nalugu" / "తొమ్మిది ఎనిమిది నాలుగు" -> "984";
    "double nine" -> "99". Non-numeric words are skipped.
    """
    return "".join(run for run, _, _ in _digit_runs(_Text(text, language)))


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------

# Relative day words -> offset from today. "kal" is tomorrow in a booking context.
_RELATIVE_DAYS: dict[str, int] = _nfc_keys({
    "today": 0, "tonight": 0, "tomorrow": 1, "tmrw": 1, "tomorow": 1, "day after tomorrow": 2, "day after": 2,
    "aaj": 0, "aj": 0, "आज": 0, "kal": 1, "kall": 1, "कल": 1, "काल": 1,
    "parso": 2, "parson": 2, "parsu": 2, "परसों": 2, "परसो": 2,
    "ee roju": 0, "eeroju": 0, "e roju": 0, "ఈరోజు": 0, "ఈ రోజు": 0, "ivala": 0, "ivaala": 0, "ఇవాళ": 0,
    "repu": 1, "reppu": 1, "రేపు": 1, "ellundi": 2, "yellundi": 2, "ఎల్లుండి": 2,
    "టుమారో": 1, "టుమారోవ్": 1, "టుడే": 0, "टुमॉरो": 1, "टुमारो": 1, "टुडे": 0,
    "next week": 7, "in a week": 7, "agle hafte": 7, "agle saptah": 7, "अगले हफ्ते": 7, "अगले सप्ताह": 7,
    "vachche vaaram": 7, "vache varam": 7, "vachhe varam": 7, "వచ్చే వారం": 7,
})
_WEEKDAYS: dict[str, int] = _nfc_keys({
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2, "thursday": 3, "thu": 3,
    "thur": 3, "thurs": 3, "friday": 4, "fri": 4, "saturday": 5, "sunday": 6,
    "सोमवार": 0, "मंगलवार": 1, "बुधवार": 2, "गुरुवार": 3, "बृहस्पतिवार": 3, "शुक्रवार": 4, "शनिवार": 5, "रविवार": 6,
    "इतवार": 6,
    "సోమవారం": 0, "మంగళవారం": 1, "బుధవారం": 2, "గురువారం": 3, "శుక్రవారం": 4, "శనివారం": 5, "ఆదివారం": 6,
    # English day names as Sarvam writes them for Telugu and Hindi callers ("ఫ్రైడే రోజు", "फ्राइडे को").
    "మండే": 0, "ట్యూస్డే": 1, "ట్యూస్‌డే": 1, "వెడ్నెస్డే": 2, "వెన్స్డే": 2, "థర్స్డే": 3, "ఫ్రైడే": 4, "ఫ్రైడే‌": 4,
    "శాటర్డే": 5, "సాటర్డే": 5, "సండే": 6, "థర్స్డీ": 3, "థర్స్‌డే": 3, "ట్యూస్డీ": 1, "వెడ్నెస్డీ": 2,
    "సన్డే": 6, "మన్డే": 0,
    "मंडे": 0, "ट्यूज़डे": 1, "ट्यूजडे": 1, "वेडनेसडे": 2, "वेंसडे": 2, "थर्सडे": 3, "फ्राइडे": 4, "फ्राईडे": 4,
    "सैटरडे": 5, "सैटर्डे": 5, "संडे": 6,
})
# Romanised Hindi/Telugu weekdays: stem + var/vaar/war/waar (Hindi) or varam/vaaram (Telugu).
for _stem, _day in {
    "som": 0, "soma": 0, "mangal": 1, "mangala": 1, "budh": 2, "budha": 2, "guru": 3, "brihaspati": 3,
    "shukra": 4, "sukra": 4, "shani": 5, "sani": 5, "ravi": 6, "it": 6, "aadi": 6, "adi": 6,
}.items():
    for _suffix in ("var", "vaar", "war", "waar", "varam", "vaaram", "waram", "waaram"):
        _WEEKDAYS[_stem + _suffix] = _day
_MONTHS: dict[str, int] = _nfc_keys({
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4, "may": 5,
    "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sept": 9, "sep": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
    "जनवरी": 1, "फरवरी": 2, "मार्च": 3, "अप्रैल": 4, "मई": 5, "जून": 6, "जुलाई": 7, "अगस्त": 8, "सितंबर": 9,
    "सितम्बर": 9, "अक्टूबर": 10, "नवंबर": 11, "नवम्बर": 11, "दिसंबर": 12, "दिसम्बर": 12,
    "జనవరి": 1, "ఫిబ్రవరి": 2, "మార్చి": 3, "ఏప్రిల్": 4, "మే": 5, "జూన్": 6, "జూలై": 7, "ఆగస్టు": 8, "సెప్టెంబర్": 9,
    "అక్టోబర్": 10, "నవంబర్": 11, "డిసెంబర్": 12,
})
_DATE_WORDS = ("tareekh", "tarikh", "taarikh", "tarik", "तारीख", "तारिख", "tedi", "tedhi", "thedi", "తేదీ", "తేది")
# Filler tokens ignored around a bare answer ("ji, 5", "Ravi andi", "yes, 4").
_BARE_FILLER = {
    _nfc(w) for w in (
        "ji", "sir", "madam", "andi", "haan", "yes", "ok", "okay", "ha", "hmm", "umm", "uh", "please", "the",
        "on", "ko", "ki", "at", "around", "about", "जी", "అండి", "हाँ", "సరే",
    )
}

_RELATIVE_RE = _phrase_re(_RELATIVE_DAYS)
_WEEKDAY_RE = _phrase_re(_WEEKDAYS)
_MONTH_ALT = _alt(_MONTHS)
_ORDINAL = r"(?:st|nd|rd|th|va|వ|व)?"
_DAY_MONTH_RE = re.compile(
    rf"(?<!\d)(?P<d>\d{{1,2}}){_ORDINAL}\s*(?:of\s+)?(?P<mon>{_MONTH_ALT})(?![{_L}])(?:\s*(?P<y>\d{{4}})(?!\d))?"
)
_MONTH_DAY_RE = re.compile(
    rf"(?<![{_L}])(?P<mon>{_MONTH_ALT})\s*(?P<d>\d{{1,2}}){_ORDINAL}(?![\d{_L}])(?:\s*(?P<y>\d{{4}})(?!\d))?"
)
_NUMERIC_DATE_RE = re.compile(r"(?<![\d/\-])(?P<d>\d{1,2})[/\-](?P<m>\d{1,2})(?:[/\-](?P<y>\d{2,4}))?(?![\d/\-])")
_DAY_OF_MONTH_RE = re.compile(
    rf"(?<!\d)(?P<d>\d{{1,2}})(?:(?:st|nd|rd|th)(?![{_L}])|\s*(?:va|వ|व)?\s*(?:{_alt(_DATE_WORDS)})(?![{_L}]))"
)
_IN_DAYS_RE = re.compile(
    rf"(?<![{_L}])(?:in|after|within)\s+(?P<n1>\d{{1,2}})\s+days?(?![{_L}])"
    rf"|(?<!\d)(?P<n2>\d{{1,2}})\s+(?:days?|din|दिन|rojula|rojulu|rojullo|రోజుల|రోజులు|రోజుల్లో)\s*"
    rf"(?:later|from now|baad|bad|ke baad|mein|me|बाद|में|tarvata|taruvata|tarvatha|tharvatha|tharvata"
    rf"|తర్వాత|తరువాత|lo|లో)(?![{_L}])"
)


def _hit(slot: str, value: str, confidence: float, text: _Text, m: re.Match[str]) -> SlotHit:
    return SlotHit(slot, value, confidence, text.raw(m.start(), m.end()))


def _day_of_month(day: int, today: datetime.date) -> datetime.date | None:
    """The next date with this day-of-month (this month if still ahead, otherwise a following month)."""
    year, month = today.year, today.month
    for _ in range(3):
        try:
            candidate = datetime.date(year, month, day)
        except ValueError:
            candidate = None
        if candidate is not None and candidate >= today:
            return candidate
        month += 1
        if month > 12:
            month, year = 1, year + 1
    return None


def _day_month_year(day: int, month: int, year: str | None, today: datetime.date) -> datetime.date | None:
    """Build a date from day/month and an optional spoken year; with no year, never return the past."""
    if year:
        y = int(year) + (2000 if len(year) == 2 else 0)
        try:
            return datetime.date(y, month, day)
        except ValueError:
            return None
    for y in (today.year, today.year + 1):
        try:
            candidate = datetime.date(y, month, day)
        except ValueError:
            continue
        if candidate >= today:
            return candidate
    return None


def _find_date(text: _Text, today: datetime.date, *, bare: bool) -> SlotHit | None:
    s = text.norm
    for pattern in (_DAY_MONTH_RE, _MONTH_DAY_RE):
        m = pattern.search(s)
        if m:
            d = _day_month_year(int(m["d"]), _MONTHS[m["mon"]], m["y"], today)
            if d:
                return _hit("date", d.isoformat(), 0.95, text, m)
    m = _NUMERIC_DATE_RE.search(s)
    if m:
        day, month = int(m["d"]), int(m["m"])
        if month > 12 >= day:  # "09/05" written month-first
            day, month = month, day
        if 1 <= month <= 12:
            d = _day_month_year(day, month, m["y"], today)
            if d:
                return _hit("date", d.isoformat(), 0.9, text, m)
    m = _DAY_OF_MONTH_RE.search(s)
    if m:
        d = _day_of_month(int(m["d"]), today)
        if d:
            return _hit("date", d.isoformat(), 0.85, text, m)
    m = _IN_DAYS_RE.search(s)
    if m:
        d = today + datetime.timedelta(days=int(m["n1"] or m["n2"]))
        return _hit("date", d.isoformat(), 0.85, text, m)
    relative = list(_RELATIVE_RE.finditer(s))
    if relative:
        m = relative[-1]  # the last mention wins: "kal nahi, parso" -> parso
        d = today + datetime.timedelta(days=_RELATIVE_DAYS[m.group()])
        return _hit("date", d.isoformat(), 0.9, text, m)
    m = _WEEKDAY_RE.search(s)
    if m:
        ahead = (_WEEKDAYS[m.group()] - today.weekday()) % 7 or 7
        return _hit("date", (today + datetime.timedelta(days=ahead)).isoformat(), 0.85, text, m)
    if bare:
        words = [t for t in text.tokens if t.low not in _BARE_FILLER]
        if len(words) == 1 and words[0].num is not None and 1 <= words[0].num <= 31:
            d = _day_of_month(words[0].num, today)
            if d:
                return SlotHit("date", d.isoformat(), 0.6, words[0].text)
    return None


def extract_date(text: str, *, today: datetime.date, language: str | None = None) -> SlotHit | None:
    """Find a booking date. Value is ISO "YYYY-MM-DD"; never earlier than ``today``.

    Understands today/tomorrow/day after tomorrow in English, Hindi (aaj/kal/parso,
    आज/कल/परसों) and Telugu (ee roju/repu/ellundi, ఈరోజు/రేపు/ఎల్లుండి), weekday names
    in all three languages (next occurrence; "next"/"is"/"this" prefixes are ignored),
    "5th September" / "5 Sept" / "September 5th" / "05/09" / "5 tareekh" / "5వ తేదీ",
    and relative "in 2 days" / "2 din baad" / "2 rojula tarvata" / "next week".
    """
    return _find_date(_Text(text, language), today, bare=False)


# ---------------------------------------------------------------------------
# Times
# ---------------------------------------------------------------------------

# Period-of-day words in all three languages -> canonical period.
_PERIODS: dict[str, str] = {}
for _word in (
    "morning", "subah", "subha", "savere", "sawere", "सुबह", "सवेरे", "udayam", "udayamu", "ఉదయం", "ఉదయము",
    "proddunna", "podduna", "prodduna", "ప్రొద్దున", "ప్రొద్దున్న",
):
    _PERIODS[_nfc(_word)] = "morning"
for _word in (
    "afternoon", "noon", "dopahar", "dopaher", "dopeher", "दोपहर", "madhyahnam", "madhyanam", "madhyannam",
    "మధ్యాహ్నం", "మధ్యానం",
):
    _PERIODS[_nfc(_word)] = "afternoon"
for _word in (
    "evening", "shaam", "sham", "शाम", "sayantram", "saayantram", "sayamtram", "sayankalam", "saayankalam",
    "sayamkalam", "sayanthram", "సాయంత్రం", "శాయంత్రం", "సాయంకాలం", "సాయంత్రము",
):
    _PERIODS[_nfc(_word)] = "evening"
for _word in ("night", "tonight", "raat", "रात", "raatri", "rathri", "ratri", "రాత్రి"):
    _PERIODS[_nfc(_word)] = "night"
_HOUR_UNITS = (
    "baje", "bajey", "baj", "बजे", "gantalaku", "gantalaki", "gantaku", "gantalu", "ganta", "గంటలకు", "గంటకు",
    "గంటలు", "గంట", "o'clock", "o’clock", "oclock", "o clock", "hours", "hrs",
)
_HALF_QUARTER: dict[str, tuple[int, int]] = _nfc_keys({  # word -> (hour delta, minutes)
    "half past": (0, 30), "quarter past": (0, 15), "quarter to": (-1, 45),
    "saade": (0, 30), "sadhe": (0, 30), "sade": (0, 30), "साढ़े": (0, 30), "साढे": (0, 30),
    "sava": (0, 15), "sawa": (0, 15), "savva": (0, 15), "सवा": (0, 15),
    "paune": (-1, 45), "pone": (-1, 45), "पौने": (-1, 45),
})
_TIME_FILLER = r"(?:\s+(?:at|around|about|by|ko|ki|ke|me|mein|main|lo|ni|time|approx|kareeb|karib|daggara))*"
_HOUR = r"(?P<h>\d{1,2})(?:[:.](?P<m>\d{2}))?(?!\d)"
_PERIOD_ALT = _alt(_PERIODS)
_UNIT_ALT = _alt(_HOUR_UNITS)
_NOT_A_DATE = rf"(?!\s*(?:st|nd|rd|th|{_alt(_DATE_WORDS)}|{_MONTH_ALT})(?![{_L}]))"
_TIME_PATTERNS: list[tuple[re.Pattern[str], float]] = [
    # "half past 4", "quarter to 5", "saade 4", "sava 4", "paune 5"
    (re.compile(rf"(?<![{_L}])(?P<frac>{_alt(_HALF_QUARTER)})\s+{_HOUR}"), 0.9),
    # "shaam 4 baje", "evening at 4", "సాయంత్రం 4 గంటలకు", "subah 10", "dopahar 2"
    (re.compile(
        rf"(?<![{_L}])(?P<period>{_PERIOD_ALT})(?![{_L}]){_TIME_FILLER}\s+{_HOUR}(?:\s*(?:{_UNIT_ALT})(?![{_L}]))?"
    ), 0.9),
    # "4 pm", "4:30pm", "4 a.m"
    (re.compile(rf"(?<![\d:.]){_HOUR}\s*(?P<ampm>a\.?m|p\.?m)(?![{_L}])"), 0.9),
    # "4 baje", "4 o'clock in the evening", "4 gantalaku"
    (re.compile(
        rf"(?<![\d:.]){_HOUR}\s*(?:{_UNIT_ALT})(?![{_L}])"
        rf"(?:{_TIME_FILLER}\s+(?:in\s+the\s+)?(?P<period>{_PERIOD_ALT})(?![{_L}]))?"
    ), 0.85),
    # "4:30 in the evening", "4 shaam ko"
    (re.compile(
        rf"(?<![\d:.]){_HOUR}{_TIME_FILLER}\s+(?:in\s+the\s+)?(?P<period>{_PERIOD_ALT})(?![{_L}])"
    ), 0.85),
    # "16:00", "4:30", "4.30"
    (re.compile(r"(?<![\d:./\-])(?P<h>\d{1,2})[:.](?P<m>\d{2})(?![\d:./\-])"), 0.8),
    # "at 4", "4 ki" (Telugu "at 4"), "4 ko" (Hindi) - a bare hour inside a time phrase
    (re.compile(rf"(?<![{_L}])(?:at|around|about|by|ko|ki)\s+{_HOUR}{_NOT_A_DATE}"), 0.7),
    (re.compile(rf"(?<![\d:.]){_HOUR}\s+(?:ko|ki|ku)(?![{_L}])"), 0.7),
]
# "एक बार फिर से बताना" / "ek baar phir se batao" (tell me once more) and "one more time" count times, not
# hours: at "what time?" the "एक" (one) was booked as 1 PM (review of 2026-09-25).
_TIMES_WORDS = ("time", "times", "baar", "bar", "बार", "dafa", "dafaa", "दफा", "दफ़ा", "saari", "sarlu", "సారి",
                "సార్లు")
_NOT_A_COUNT = rf"(?!\s+(?:more\s+|aur\s+|और\s+)?(?:{_alt(_TIMES_WORDS)})(?![{_L}]))"
_BARE_HOUR_RE = re.compile(
    rf"(?<![\d:./\-])(?P<h>\d{{1,2}})(?:[:.](?P<m>\d{{2}}))?(?![\d:./\-]){_NOT_A_DATE}{_NOT_A_COUNT}")


def _to_24h(hour: int, minute: int, period: str | None) -> tuple[int, int] | None:
    """Apply a period word / am-pm, or clinic hours (1-7 -> PM, 8-12 -> AM) when there is none."""
    if hour > 23 or minute > 59:
        return None
    if period is None:
        return (hour + 12 if 1 <= hour <= 7 else hour), minute
    if period == "morning":
        return hour, minute
    if period == "night" and hour == 12:
        return 0, minute
    return (hour + 12 if hour < 12 else hour), minute


def _time_from_match(m: re.Match[str]) -> str | None:
    groups = m.groupdict()
    hour, minute = int(m["h"]), int(groups.get("m") or 0)
    period = groups.get("period")
    if period:
        period = _PERIODS[period]
    elif groups.get("ampm"):
        period = "morning" if groups["ampm"].startswith("a") else "evening"
    if groups.get("frac"):
        delta, minute = _HALF_QUARTER[groups["frac"]]
        hour = (hour + delta) % 24
    converted = _to_24h(hour, minute, period)
    return None if converted is None else f"{converted[0]:02d}:{converted[1]:02d}"


def _find_time(text: _Text, *, bare: bool) -> SlotHit | None:
    for pattern, confidence in _TIME_PATTERNS:
        for m in pattern.finditer(text.norm):
            value = _time_from_match(m)
            if value:
                return _hit("time", value, confidence, text, m)
    if bare:
        for m in _BARE_HOUR_RE.finditer(text.norm):
            value = _time_from_match(m)
            if value:
                return _hit("time", value, 0.6, text, m)
    return None


def extract_time(text: str, *, language: str | None = None) -> SlotHit | None:
    """Find a time of day. Value is "HH:MM" in 24-hour form.

    Understands "4 pm" / "16:00" / "4 o'clock" / "half past four" / "4:30 in the
    evening"; Hindi "shaam 4 baje" / "subah 10 baje" / "dopahar 2" / "raat 8" /
    "सुबह दस बजे" / "saade chaar"; Telugu "sayantram 4" / "udayam 10" /
    "సాయంత్రం 4 గంటలకు" / "ఉదయం పది" / "nalugunnara"; and "at 4" / "4 ki" / "4 ko".
    Without a period word, clinic hours apply (1-7 -> PM, 8-12 -> AM). A bare "4"
    is only accepted through ``extract_all(expecting="time")``.
    """
    return _find_time(_Text(text, language), bare=False)


# ---------------------------------------------------------------------------
# Phone numbers
# ---------------------------------------------------------------------------

_PHONE_CONTEXT_RE = _phrase_re((
    "number", "phone", "mobile", "contact", "whatsapp", "call", "nambar", "नंबर", "नम्बर", "फोन", "मोबाइल",
    "नంబర్", "నంబర్", "నెంబర్", "ఫోన్", "మొబైల్",
))


def _normalise_phone(digits: str) -> tuple[str, float] | None:
    """Reduce a spoken digit run to a 10-digit Indian number (with confidence), or None."""
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) < 10:
        return None
    if len(digits) == 10:
        return digits, (0.9 if digits[0] in "6789" else 0.7)
    # Longer run: the number ran into other digits ("... 12345 4 baje"). Take the first mobile-looking window.
    m = re.search(r"[6-9]\d{9}", digits)
    return (m.group(), 0.6) if m else None


def _find_phone(text: _Text) -> SlotHit | None:
    best: SlotHit | None = None
    has_context = bool(_PHONE_CONTEXT_RE.search(text.norm))
    for digits, first, last in _digit_runs(text):
        normalised = _normalise_phone(digits)
        if normalised is None:
            continue
        value, confidence = normalised
        if has_context:
            confidence = min(1.0, round(confidence + 0.05, 2))
        raw = text.original[text.tokens[first].start:text.tokens[last].end]
        if best is None or confidence > best.confidence:
            best = SlotHit("phone_number", value, confidence, raw)
    return best


def extract_phone(text: str, *, language: str | None = None) -> SlotHit | None:
    """Find a 10-digit Indian phone number. Value is the bare 10 digits.

    Accepts digit runs with spaces/dashes, "+91 ..." / "91 ..." / "0 ..." prefixes
    (stripped), digits spoken as words in English, Hindi or Telugu (either script),
    mixed digits and words, and "double"/"triple" ("double nine" -> "99"). Runs
    with fewer than 10 digits are rejected.
    """
    return _find_phone(_Text(text, language))


# ---------------------------------------------------------------------------
# Services
# ---------------------------------------------------------------------------

# concept -> (phrases a caller says, substrings that identify the concept in a catalogue entry).
# Tooth-pain words map to a checkup/consultation entry because that is what the clinic books for pain.
_SERVICE_CONCEPTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "cleaning": (
        ("teeth cleaning", "cleaning", "clean", "scaling", "scale", "polishing", "polish", "safai", "dant safai",
         "daant safai", "सफाई", "साफ", "saaf", "pallu cleaning", "శుభ్రం", "subram", "క్లీనింగ్", "క్లీనింగు",
         "స్కేలింగ్", "क्लीनिंग", "स्केलिंग"),
        ("clean", "scal", "polish", "prophylaxis"),
    ),
    "root canal": (
        # Sarvam writes "root canal" many ways in Telugu/Devanagari script ("రూట్ కేస్ కనాల్" on a live call).
        ("root canal", "rootcanal", "rct", "रूट कैनाल", "रूट कनाल", "रूट केनाल", "कैनाल", "कनाल", "आरसीटी",
         "రూట్ కెనాల్", "రూట్ కనాల్", "రూట్ కేనాల్", "రూట్ కెనల్", "కెనాల్", "కనాల్", "కేనాల్", "ఆర్సీటీ"),
        ("root canal", "rct", "endodont"),
    ),
    "filling": (
        ("filling", "fillings", "fill", "cavity", "cavities", "bharai", "भराई", "फिलिंग", "ఫిల్లింగ్"),
        ("fill", "restor", "cavity"),
    ),
    "braces": (
        ("braces", "brace", "aligners", "aligner", "orthodontic", "ortho", "ब्रेसेस", "ब्रेसिज़", "బ్రేసెస్", "బ్రేసస్",
         "అలైనర్స్"),
        ("brace", "ortho", "align"),
    ),
    "implant": (("implant", "implants", "इम्प्लांट", "इंप्लांट", "इम्प्लांट्स", "ఇంప్లాంట్", "ఇంప్లాంట్స్"), ("implant",)),
    "checkup": (
        ("checkup", "check up", "check-up", "consultation", "consult", "consulting", "examination", "jaanch",
         "जांच", "जाँच", "dikhana", "dikhaana", "दिखाना", "chupinchali", "చూపించాలి", "చెకప్", "चेकअप"),
        ("check", "consult", "exam"),
    ),
    "tooth pain": (
        ("tooth pain", "toothache", "tooth ache", "teeth pain", "pain", "dard", "dant dard", "daant dard", "दर्द",
         "दांत दर्द", "noppi", "pannu noppi", "panti noppi", "pantinoppi", "నొప్పి", "పంటి నొప్పి", "పన్ను నొప్పి"),
        ("check", "consult", "exam", "pain", "emergency"),
    ),
    "extraction": (
        ("extraction", "extract", "removal", "remove", "pull out", "nikalna", "nikalwana", "निकलवाना", "निकालना",
         "teeyali", "తీయాలి", "తీయించాలి", "ఎక్స్‌ట్రాక్షన్", "ఎక్స్ట్రాక్షన్", "एक्सट्रैक्शन"),
        ("extract", "removal"),
    ),
    "whitening": (("whitening", "whiten", "bleaching", "bleach", "వైట్నింగ్", "व्हाइटनिंग"), ("whiten", "bleach")),
    "crown": (("crown", "crowns", "cap", "క్రౌన్", "క్రౌన్స్", "क्राउन"), ("crown", "cap")),
    "denture": (("denture", "dentures", "false teeth", "డెంచర్", "डेंचर"), ("denture",)),
    "xray": (("x-ray", "xray", "x ray", "ఎక్స్ రే", "ఎక్స్‌రే", "एक्स रे", "एक्सरे"), ("x-ray", "xray", "x ray", "radiograph")),
}
_CONCEPT_RES = {concept: _phrase_re(phrases) for concept, (phrases, _) in _SERVICE_CONCEPTS.items()}
# Words that carry no meaning of their own in a catalogue entry ("Dental Filling" -> "filling").
_GENERIC_SERVICE_WORDS = {
    "dental", "teeth", "tooth", "treatment", "general", "service", "services", "and", "of", "the", "package",
    "procedure", "care", "clinic", "for", "a", "an",
    # Asking to book names no service: "I want to book an appointment" matched "same-day appointments".
    "appointment", "appointments", "booking", "bookings", "same-day",
}


# ---- English product names said in Telugu or Hindi script ---------------------------------------------
# Sarvam writes a Telugu or Hindi caller's English words in their own script: "ట్రావెల్ ఇన్సూరెన్స్",
# "नॉर्डिक बेड", "కెనడా". The catalogue is English, so none of it matched and every product question at
# a non-dental business went to free chat (aa4ac3). Both sides are reduced to their consonants - the
# vowels are where scripts and English spelling disagree - and compared.
_INDIC_CONSONANT = {
    "క": "k", "ఖ": "k", "గ": "g", "ఘ": "g", "ఙ": "n", "చ": "c", "ఛ": "c", "జ": "j", "ఝ": "j", "ఞ": "n",
    "ట": "t", "ఠ": "t", "డ": "d", "ఢ": "d", "ణ": "n", "త": "t", "థ": "t", "ద": "d", "ధ": "d", "న": "n",
    "ప": "p", "ఫ": "f", "బ": "b", "భ": "b", "మ": "m", "ర": "r", "ఱ": "r", "ల": "l", "ళ": "l", "వ": "v",
    "శ": "s", "ష": "s", "స": "s", "హ": "h", "ం": "n",
    "क": "k", "ख": "k", "ग": "g", "घ": "g", "ङ": "n", "च": "c", "छ": "c", "ज": "j", "झ": "j", "ञ": "n",
    "ट": "t", "ठ": "t", "ड": "d", "ढ": "d", "ण": "n", "त": "t", "थ": "t", "द": "d", "ध": "d", "न": "n",
    "प": "p", "फ": "f", "ब": "b", "भ": "b", "म": "m", "र": "r", "ल": "l", "ळ": "l", "व": "v", "श": "s",
    "ष": "s", "स": "s", "ह": "h", "ं": "n", "ँ": "n",
}
_INDIC_WORD_RE = re.compile(r"[\u0900-\u097f\u0c00-\u0c7f\u200c\u200d]+")
# Words every product at a business shares ("health insurance", "motor insurance"): they say nothing
# about which one was meant.
GENERIC_PRODUCT_WORDS = _GENERIC_SERVICE_WORDS | {
    "insurance", "plan", "plans", "policy", "policies", "course", "courses", "coaching", "set", "sets",
    "model", "package", "packages", "scheme", "loan", "cover",
}
# A skeleton this short ("sf" for sofa, "bd" for bed) is shared by many native words ("बाद", after;
# "साफ", clean): it supports a match and makes one only as the whole of a product's name said with its
# vowel ("सोफा", "बेड"). One letter may differ only in skeletons this long, never in the first sound, and
# never where one word is the start of the other: "ఈవెనింగ్" (evening) was booked as teeth whitening,
# "కాలింగ్" (calling) as cleaning, "ప్రాసెస్" (process) as braces, "डॉक्टर" (doctor) as education loan
# guidance, "సెలెక్ట్" (select) as course selection, "कस्टमर" (customer) as custom carpentry.
_SKELETON_MIN = 3
_SKELETON_FUZZY = 5


_VIRAMA = {"్", "्"}
# "ड़" / "ढ़" are flaps, said like an r: "बड़ा" (big) is b-r, never "bed".
_NUKTA = "़"
_FLAPS = {"ड", "ढ"}


def _indic_skeleton(word: str) -> str:
    """Consonants in order; a doubled consonant counts once only when the two are joined (a conjunct,
    "ప్ప"), so "బ్రష్" (brush, b-r-s) is not "బ్రేసెస్" (braces, b-r-s-s)."""
    out: list[str] = []
    joined = False
    last = ""
    for ch in unicodedata.normalize("NFD", word):
        c = _INDIC_CONSONANT.get(ch)
        if c is not None:
            if not (joined and out and out[-1] == c):
                out.append(c)
            joined = False
            last = ch
        elif ch == _NUKTA and last in _FLAPS and out:
            out[-1] = "r"
        else:
            joined = ch in _VIRAMA
    return "".join(out)


def _latin_skeleton(word: str) -> str:
    """Consonants in order; a double letter counts once only when written together ("wellness" v-l-n-s,
    but "braces" b-r-s-s). "-tion" / "-sion" is said "shun" ("సెలక్షన్", "कंसल्टेशन"), and a "w" after
    a vowel is part of it ("interview" n-t-r-v, "ఇంటర్వ్యూ")."""
    w = re.sub(r"(?<!s)tion|sion", "shn", word.lower())
    w = re.sub(r"(?<=[aeiou])w(?![aeiou])", "", w)
    w = w.replace("qu", "kv").replace("ch", "\x01")
    w = re.sub(r"c(?=[eiy])", "s", w).replace("c", "k").replace("\x01", "c")
    for a, b in (("ph", "f"), ("th", "t"), ("sh", "s"), ("ck", "k"), ("x", "ks"), ("w", "v"), ("q", "k")):
        w = w.replace(a, b)
    w = re.sub(r"(?<=[a-z])h", "", w)
    w = re.sub(r"([a-z])\1+", r"\1", w)
    return "".join(ch for ch in w if ch in "bcdfghjklmnprstvz")


def _ends_in_consonant(word: str) -> bool:
    """The English word ends in a consonant sound ("travel", "course" with its silent e)."""
    w = word.lower()
    w = w[:-1] if w.endswith("e") and len(w) > 3 else w
    return bool(w) and w[-1] in "bcdfgjklmnpqrstvxz"


def _written_as_loan(token: str) -> bool:
    """Telugu writes an English final consonant with a virama or a nativised ు ("ట్రావెల్", "మోటారు");
    a native word ends in a vowel ("తర్వాత", later; "కొనాలి", to buy). Devanagari drops the final
    halant, so a Hindi token is not held to this."""
    body = unicodedata.normalize("NFD", token).rstrip("‌‍")
    if not any("ఀ" <= ch <= "౿" for ch in body):
        return True
    return body.endswith(("్", "ు"))


def _one_apart(a: str, b: str) -> bool:
    """At most one letter inserted, deleted or changed."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) <= 1
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


# Sounds a Telugu or Hindi spelling may give an English letter: "फिजिशियन" (physician) says its s as j.
_SOUND_CLASSES = (frozenset("sjzc"), frozenset("td"), frozenset("kg"), frozenset("pb"))
# From this length a skeleton is rarely a native word's: one sound may be swapped for a like one, and the
# caller's plural "s" added, without its vowel to go by.
_SURE_SKELETON = 4


def _one_close_sound(indic: str, latin: str) -> bool:
    """Same length, same first and last sound, and one letter inside swapped for a sound like it."""
    if len(indic) != len(latin) or len(indic) < _SURE_SKELETON or indic[-1] != latin[-1]:
        return False
    swaps = [(a, b) for a, b in zip(indic, latin, strict=True) if a != b]
    return len(swaps) == 1 and any(swaps[0][0] in c and swaps[0][1] in c for c in _SOUND_CLASSES)


def _sounds_like(indic: str, latin: str) -> bool:
    if not indic or not latin:
        return False
    if indic == latin:
        return True
    if indic[0] != latin[0]:
        return False
    return _one_close_sound(indic, latin) or (
        min(len(indic), len(latin)) >= _SKELETON_FUZZY
        and not (indic.startswith(latin) or latin.startswith(indic)) and _one_apart(indic, latin))


def _singular(word: str) -> str:
    """"sofas" -> "sofa", "tables" -> "table", "mattresses" -> "mattress": callers name one. Not "braces"
    ("బ్రేస్" would be "బ్రష్", brush) nor any "-ces" / "-ses" word, whose "e" is part of the plural."""
    if word.endswith("sses"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is", "ces", "ses")):
        return word[:-1]
    return word


# The first vowel, for the two-consonant names ("sofa", "bed"): "सोफा" and "బెడ్" say it, "साफ" (clean),
# "सफाई" (cleaning) and "बाद" (after) do not.
_INDIC_VOWEL = {
    "ా": "a", "ा": "a", "ె": "e", "ే": "e", "े": "e", "ॅ": "e", "ై": "ai", "ै": "ai", "ి": "i", "ీ": "i", "ि": "i",
    "ी": "i", "ొ": "o", "ో": "o", "ो": "o", "ॉ": "o", "ౌ": "o", "ौ": "o", "ు": "u", "ూ": "u", "ु": "u", "ू": "u",
}
_VOWEL_SPELLINGS = {"a": {"a", "e", "ai"}, "e": {"e"}, "i": {"i", "ai"}, "o": {"o"}, "u": {"u", "a"}}


_ANUSVARA = {"ం", "ं", "ँ"}


def _indic_first_vowel(word: str) -> str | None:
    seen = False                     # a consonant whose vowel is still to come
    for ch in unicodedata.normalize("NFD", word):
        if ch in _VIRAMA:
            seen = False             # a conjunct: the vowel comes after the next consonant
        elif ch in _INDIC_VOWEL:
            if seen:
                return _INDIC_VOWEL[ch]
        elif ch in _ANUSVARA or ch in _INDIC_CONSONANT:
            if seen:
                return "a"           # the consonant carried the inherent vowel
            seen = ch not in _ANUSVARA
    return "a" if seen else None


def _same_vowel(raw: str, latin: str) -> bool:
    m = re.search(r"[bcdfghjklmnpqrstvwxz]+([aeiou])", latin)
    return m is None or _indic_first_vowel(raw) in _VOWEL_SPELLINGS[m.group(1)]


def _said_as(word: str, said: list[tuple[str, str]]) -> tuple[str, str] | None:
    """(the caller's token, the English form it matched) for a catalogue word said in script, or None."""
    for form in dict.fromkeys((word, _singular(word))):
        sk, final = _latin_skeleton(form), _ends_in_consonant(form)
        for raw, isk in said:
            if final and not _written_as_loan(raw):
                continue
            # The caller's plural of the entry's word ("ఫిల్లింగ్స్" for "tooth filling", "కెనాల్స్" for
            # "root canal"), with its vowel when the word is short: "मैट्रेस" (mattress) is not "motor"+s.
            if _sounds_like(isk, sk) or (isk == sk + "s" and (len(sk) >= _SURE_SKELETON or _same_vowel(raw, form))):
                return raw, form
    return None


def says_catalogue_word(token: str, catalogue: list[str]) -> bool:
    """A Telugu or Devanagari word that is one of the catalogue's English words ("रूट", "కెనాల్")."""
    said = [(token, _indic_skeleton(token))]
    return len(said[0][1]) >= 2 and any(_said_as(w, said) is not None for entry in catalogue
                                        for w in re.findall(r"[a-z]+", _nfc(entry).lower()))


def _find_service_in_script(text: _Text, catalogue: list[str]) -> SlotHit | None:
    """A catalogue entry named in Telugu or Devanagari script.

    Either every distinctive word of the entry is said (one of three consonants or more, or a short
    name like "sofa" said with its vowel), or at least half of them are and one of those is the entry's
    own: a word several entries share names none of them. "मेरी हेल्थ ठीक नहीं है" (my health is not
    good) was offered women's health, and "గైడెన్స్" (guidance) one of three guidance services (review of
    2026-09-25). A tie between two partial matches names neither."""
    said = [(t.text, _indic_skeleton(t.text)) for t in text.tokens if _INDIC_WORD_RE.fullmatch(t.text)]
    said = [(raw, sk) for raw, sk in said if len(sk) >= 2]
    if not said:
        return None
    entries = []
    for entry in catalogue:
        words = re.findall(r"[a-z]+", _nfc(entry).lower())
        entries.append((entry, [w for w in words if w not in GENERIC_PRODUCT_WORDS] or words))
    owners: dict[str, set[int]] = {}
    for i, (_, sig) in enumerate(entries):
        for w in sig:
            owners.setdefault(_latin_skeleton(_singular(w)), set()).add(i)
    scored: list[tuple[tuple, int, str, str]] = []
    for i, (entry, sig) in enumerate(entries):
        matched = [(w, *hit) for w in sig if (hit := _said_as(w, said)) is not None]
        if not matched:
            continue
        strong = [w for w, _, form in matched if len(_latin_skeleton(form)) >= _SKELETON_MIN]
        if len(matched) == len(sig):
            if not strong and not all(_same_vowel(raw, form) for _, raw, form in matched):
                continue
        elif len(matched) / len(sig) < 0.5 or not any(owners[_latin_skeleton(_singular(w))] == {i}
                                                     for w in strong):
            continue
        scored.append(((len(matched) / len(sig), len(strong), -len(sig)), i, entry, matched[0][1]))
    if not scored:
        return None
    scored.sort(key=lambda s: (s[0], -s[1]), reverse=True)
    best = scored[0]
    if best[0][0] < 1 and len(scored) > 1 and scored[1][0] == best[0]:
        return None
    return SlotHit("service", best[2], 0.75 if best[0][0] == 1 else 0.65, best[3])


def _norm_entry(entry: str) -> str:
    return re.sub(r"\s+", " ", _HARD_PUNCT_RE.sub(" ", _nfc(entry).lower())).strip()


def _same_stem(a: str, b: str) -> bool:
    return a == b or (len(a) >= 4 and len(b) >= 4 and (a.startswith(b) or b.startswith(a)))


# Generic words (see _GENERIC_SERVICE_WORDS) that still describe a service, as opposed to filler
# like "service" or "treatment": the ones a caller answers "which service?" with.
_DESCRIPTIVE_SERVICE_WORDS = frozenset(("general", "dental", "tooth", "teeth"))


def _find_service(text: _Text, catalogue: list[str], *, bare: bool = False) -> SlotHit | None:
    entries = [(entry, _norm_entry(entry)) for entry in catalogue]
    entries = [(entry, norm, [w for w in norm.split() if w not in _GENERIC_SERVICE_WORDS]) for entry, norm in entries]
    # 1. The caller said the catalogue entry itself.
    for entry, norm, _ in entries:
        m = _phrase_re([norm]).search(text.norm) if norm else None
        if m:
            return _hit("service", entry, 0.95, text, m)
    # 2. A known synonym/concept; the earliest mention wins, then the most generic matching entry.
    best: tuple[int, int, str, re.Match[str]] | None = None
    for concept, pattern in _CONCEPT_RES.items():
        m = pattern.search(text.norm)
        if m and (best is None or (m.start(), -len(m.group())) < (best[0], best[1])):
            best = (m.start(), -len(m.group()), concept, m)
    if best:
        keys = _SERVICE_CONCEPTS[best[2]][1]
        matching = [
            (len(sig), i, entry) for i, (entry, norm, sig) in enumerate(entries) if any(k in norm for k in keys)
        ]
        if matching:
            return _hit("service", min(matching)[2], 0.85, text, best[3])
    # 2b. An English entry said in Telugu or Hindi script ("ట్రావెల్ ఇన్సూరెన్స్").
    in_script = _find_service_in_script(text, catalogue)
    if in_script is not None:
        return in_script
    # 3. Token overlap with an entry ("general check" ~ "General Checkup").
    words = [t.norm for t in text.tokens]
    scored: list[tuple[float, int, str, str]] = []
    for i, (entry, _, sig) in enumerate(entries):
        matched = [w for w in words if any(_same_stem(w, s) for s in sig)]
        if sig and matched and len(set(matched)) / len(sig) >= 0.5:
            scored.append((-len(set(matched)) / len(sig), i, entry, matched[0]))
    if scored:
        _, _, entry, word = min(scored)
        raw = next(t.text for t in text.tokens if t.norm == word)
        return SlotHit("service", entry, 0.65, raw)
    # 4. Asked "which service?", a descriptive word that names exactly one entry ("general" for
    # "General Dentistry"). Generic words are ignored above because two entries may share them;
    # when only one does, and the question was which service, it is the answer. The booking is
    # read back before it is made, so a wrong pick is corrected there.
    if bare:
        for token in text.tokens:
            if token.norm not in _DESCRIPTIVE_SERVICE_WORDS:
                continue
            named = [entry for entry, norm, _ in entries if token.norm in norm.split()]
            if len(named) == 1:
                return SlotHit("service", named[0], 0.6, token.text)
    return None


def extract_service(text: str, catalogue: list[str], *, language: str | None = None) -> SlotHit | None:
    """Match the caller's words to one entry of the clinic's service catalogue.

    Tries, in order: the entry spoken verbatim; a synonym table ("cleaning"/"scaling"
    -> a cleaning entry, "RCT" -> root canal, "consultation"/"jaanch"/"dant dard"/
    "pannu noppi" -> a checkup entry, ...); and token overlap. Returns the catalogue
    entry exactly as given.
    """
    return _find_service(_Text(text, language), catalogue) if catalogue else None


# ---------------------------------------------------------------------------
# Yes / no
# ---------------------------------------------------------------------------

_YES: dict[str, float] = _nfc_keys({  # marker -> confidence
    "yes": 0.95, "yeah": 0.9, "yep": 0.9, "yup": 0.9, "yes please": 0.95, "ok": 0.8, "okay": 0.8, "sure": 0.9,
    "correct": 0.9, "alright": 0.85, "of course": 0.9, "go ahead": 0.9, "confirm": 0.9, "confirmed": 0.9,
    "that's right": 0.9, "thats right": 0.9, "sounds good": 0.9, "please do": 0.85, "absolutely": 0.9,
    "definitely": 0.9, "done": 0.7, "fine": 0.7, "right": 0.7,
    "haan": 0.95, "haa": 0.9, "han": 0.85, "ha": 0.7, "haanji": 0.95, "hanji": 0.95, "haan ji": 0.95, "ji": 0.85,
    "ji haan": 0.95, "theek hai": 0.85, "thik hai": 0.85, "theek": 0.8, "thik": 0.8, "sahi": 0.85, "sahi hai": 0.9,
    "bilkul": 0.9, "kar do": 0.85, "kar dijiye": 0.85, "zaroor": 0.9,
    "हाँ": 0.95, "हां": 0.95, "हाँजी": 0.95, "हांजी": 0.95, "जी": 0.85, "जी हाँ": 0.95, "ठीक है": 0.85, "ठीक": 0.8,
    "सही": 0.85, "सही है": 0.9, "बिल्कुल": 0.9, "बिलकुल": 0.9, "ज़रूर": 0.9, "जरूर": 0.9,
    "avunu": 0.95, "aunu": 0.9, "avnu": 0.9, "sare": 0.85, "sarey": 0.85, "sari": 0.8, "kavali": 0.8,
    "cheyandi": 0.85, "cheyyandi": 0.85, "ho": 0.7,
    "ఔను": 0.95, "అవును": 0.95, "సరే": 0.85, "సరి": 0.8, "కావాలి": 0.8, "చేయండి": 0.85,
    # The honorific fuses onto the word in speech: అవును + అండి -> అవునండి.
    "అవునండి": 0.95, "అవునండీ": 0.95, "సరేనండి": 0.85, "సరేనండీ": 0.85, "avunandi": 0.95,
    # "హా" (yes) and "అలాగే" (alright) are how Telugu callers most often say yes: at "shall our team call
    # you?" both got silence, and at the caller-ID question "హా అండి" threw the number away (review of
    # 2026-09-25). Whole replies only (see _WHOLE_UTTERANCE_ONLY): "అలాగే నాకు ఇంకో డౌట్" is "also, ...".
    "హా": 0.8, "హాఁ": 0.8, "హా అండి": 0.85, "హాండి": 0.85, "హా సరే": 0.9, "అలాగే": 0.85, "అలాగే అండి": 0.9,
    "అలాగేనండి": 0.9, "అలాగే చేయండి": 0.9, "తప్పకుండా": 0.9, "tappakunda": 0.9, "alage": 0.85,
    "alage andi": 0.9, "ha andi": 0.85, "haa andi": 0.85,
})
_NO: dict[str, float] = _nfc_keys({
    "no": 0.95, "nope": 0.9, "nah": 0.85, "not really": 0.85, "don't": 0.7, "dont": 0.7, "do not": 0.7,
    "no thanks": 0.95, "no thank you": 0.95, "wrong": 0.85, "incorrect": 0.9, "not now": 0.9, "never mind": 0.7,
    "nahi": 0.95, "nahin": 0.95, "nai": 0.85, "mat": 0.8, "galat": 0.85, "nahi chahiye": 0.95, "ji nahi": 0.95,
    "ji nahin": 0.95,
    "नहीं": 0.95, "नही": 0.95, "मत": 0.8, "गलत": 0.85, "नहीं चाहिए": 0.95, "जी नहीं": 0.95,
    "kaadu": 0.95, "kadu": 0.95, "kaadhu": 0.95, "ledu": 0.95, "ledhu": 0.95, "vaddu": 0.95, "vadhu": 0.9,
    "oddu": 0.9, "avasaram ledu": 0.95,
    "కాదు": 0.95, "లేదు": 0.95, "వద్దు": 0.95, "ఒద్దు": 0.9, "అవసరం లేదు": 0.95,
    "లేదండి": 0.95, "లేదండీ": 0.95, "కాదండి": 0.95, "కాదండీ": 0.95, "వద్దండి": 0.95, "వద్దండీ": 0.95,
    "అవసరం లేదండి": 0.95, "ledandi": 0.95, "kadandi": 0.95, "vaddandi": 0.95,
})
# Idioms that contain a "no" word but are not refusals. They are blanked before looking for markers; an
# utterance that is only such an idiom counts as a mild acceptance ("no problem" -> yes).
_NEUTRAL_IDIOMS = (
    "no problem", "not a problem", "no issue", "no issues", "no worries", "don't worry", "dont worry",
    "koi baat nahi", "koi baat nahin", "koi dikkat nahi", "koi problem nahi", "कोई बात नहीं", "कोई दिक्कत नहीं",
    "parvaledu", "parvaledhu", "parledu", "parledhu", "పర్వాలేదు", "పర్లేదు", "ఫర్వాలేదు",
)
# Weak markers only count as the whole utterance ("right", not "right now") or at its start ("ji"), and
# never asked back: "హా?" / "right?" is "huh?" / "is that right?", not a yes.
_WHOLE_UTTERANCE_ONLY = {"right", "fine", "done", "ho", "ha"} | {_nfc(w) for w in (
    "హా", "హాఁ", "హా అండి", "హాండి", "అలాగే", "అలాగే అండి", "అలాగేనండి", "alage", "alage andi", "ha andi",
    "haa andi")}
_START_ONLY = {"ji", _nfc("जी")}
_YES_RE = _phrase_re(_YES)
_NO_RE = _phrase_re(_NO)
_NEUTRAL_RE = _phrase_re(_NEUTRAL_IDIOMS)
# Undecided: neither yes nor no. "Not sure" held "sure" and was a yes at 0.9 - at "shall I confirm?" it
# booked the appointment; "టైం కావాలి" (I need time) held "కావాలి" (want). Review of 2026-09-25.
_UNDECIDED_RE = _phrase_re((
    "i'm not sure", "im not sure", "i am not sure", "not so sure", "not sure", "unsure", "need time", "need some time",
    "let me think", "i'll think", "will think", "think about it", "wait", "hold on", "one minute", "one second",
    "a minute", "a second", "just a sec",
    "టైం కావాలి", "టైమ్ కావాలి", "ఆలోచించాలి", "ఆలోచిస్తాను", "ఆలోచించి", "ఒక్క నిమిషం", "ఒక నిమిషం", "ఆగండి",
    "पक्का नहीं", "पता नहीं", "सोचना है", "सोचना पड़ेगा", "सोच कर", "सोचकर", "रुकिए", "रुको", "एक मिनट", "एक सेकंड",
    "pakka nahi", "sochna", "ruko", "ek minute",
))


def _find_yes_no(text: _Text) -> SlotHit | None:
    if _UNDECIDED_RE.search(text.norm):
        return None
    s = _NEUTRAL_RE.sub(lambda m: " " * len(m.group()), text.norm)
    candidates: list[tuple[int, int, str, float]] = []  # (start, -length, value, confidence)
    asked_back = "?" in text.original
    for value, pattern, table in (("yes", _YES_RE, _YES), ("no", _NO_RE, _NO)):
        for m in pattern.finditer(s):
            word = m.group()
            if word in _WHOLE_UTTERANCE_ONLY and (s.strip() != word or asked_back):
                continue
            if word in _START_ONLY and m.start() != 0:
                continue
            candidates.append((m.start(), -len(word), value, table[word]))
    if not candidates:
        idiom = _NEUTRAL_RE.search(text.norm)
        if idiom and not s.strip():
            return _hit("yes_no", "yes", 0.7, text, idiom)
        return None
    candidates.sort()
    start, neg_len, value, confidence = candidates[0]
    end = start - neg_len
    # A marker of the other kind elsewhere in the utterance ("ok, no"): keep the first, trust it less.
    # Markers inside the chosen phrase ("ji" in "ji nahi") are not a conflict.
    if any(c[2] != value and c[0] >= end for c in candidates):
        confidence = min(confidence, 0.6)
    return SlotHit("yes_no", value, confidence, text.raw(start, end))


def extract_yes_no(text: str, *, language: str | None = None) -> SlotHit | None:
    """Classify a confirmation. Value is "yes" or "no".

    Yes: yes/yeah/ok/okay/sure/correct, haan/haanji/ji/theek hai (हाँ/जी/ठीक है),
    avunu/sare (ఔను/అవును/సరే). No: no/nope, nahi/nahin/mat (नहीं/मत), kaadu/ledu/
    vaddu (కాదు/లేదు/వద్దు). The first marker in the utterance decides ("yes, I want
    to cancel" -> yes); "no problem" and similar idioms are not refusals.
    """
    return _find_yes_no(_Text(to_english(text), language))


# ---------------------------------------------------------------------------
# Customer names
# ---------------------------------------------------------------------------

# Trigger phrase (as tokens) -> confidence; the name follows the trigger.
_NAME_TRIGGERS: dict[tuple[str, ...], float] = {
    ("my", "name", "is"): 0.95, ("name", "is"): 0.9, ("my", "name"): 0.85, ("this", "is"): 0.85, ("i", "am"): 0.8,
    ("i'm",): 0.8, ("myself",): 0.9, ("name",): 0.7,
    ("mera", "naam"): 0.95, ("mera", "name"): 0.95, ("naam",): 0.8, ("main",): 0.7, ("mai",): 0.7,
    ("मेरा", "नाम"): 0.95, ("नाम",): 0.8, ("मैं",): 0.7,
    ("naa", "peru"): 0.95, ("na", "peru"): 0.95, ("peru",): 0.8, ("nenu",): 0.75, ("నా", "పేరు"): 0.95,
    ("పేరు",): 0.8, ("నేను",): 0.75,
}
_NAME_TRIGGERS = {tuple(_nfc(w) for w in k): v for k, v in _NAME_TRIGGERS.items()}
# "main <name> bol raha hoon": the weak first-person triggers need a copula after the name.
_TRIGGERS_NEEDING_COPULA = {("main",), ("mai",), (_nfc("मैं"),)}
# "I'm interested in braces" / "this is regarding my appointment": after these triggers the name must be
# capitalised, or the utterance must end with it ("I am ravi").
_TRIGGERS_NEEDING_PROPER_NOUN = {("i", "am"), ("i'm",), ("this", "is"), ("nenu",), (_nfc("నేను"),), ("name",)}
_COPULAS = {_nfc(w) for w in ("hoon", "hun", "hu", "bol", "bolta", "bolti", "raha", "rahi", "हूँ", "हूं", "बोल")}
# A bare "name" word after one of these is somebody else's name ("your clinic's name", "మీ క్లినిక్ పేరు").
_NAME_NOUNS = {_nfc(w) for w in ("name", "naam", "peru", "పేరు", "नाम")}
_NOT_CALLERS = {_nfc(w) for w in (
    "your", "clinic", "clinic's", "company", "company's", "shop", "hospital", "doctor", "doctor's", "business",
    "office", "మీ", "మీరు", "క్లినిక్", "కంపెనీ", "షాప్", "హాస్పిటల్", "డాక్టర్", "ఆఫీస్", "आपका", "आपकी", "आपके",
    "क्लिनिक", "कंपनी", "दुकान", "डॉक्टर", "aapka", "aapki", "mee", "mi")}
# Speech recognition capitalises names, so a lower-case (or caseless Telugu/Hindi) word after "I am" /
# "this is" / "నేను" is only probably a name ("I am choosing universities" was thanked as "Choosing
# Universities", 21fd9a): it counts when the name was asked for (the expecting boost lifts it over the
# engine's bar for an awaited slot), never unasked.
_WEAK_NAME = 0.6
_CASELESS_NAME_WORDS = 2
# Tokens that may sit between the trigger and the name ("mera naam hai Ravi", "this is Dr Priya").
_NAME_LEAD_IN = {_nfc(w) for w in ("is", "hai", "है", "ji", "sir", "madam", "dr", "doctor", "mr", "mrs", "ms", "shri")}
# A capitalised word after one of these is the doctor's name, not the caller's ("see Dr Sharma").
_DOCTOR_WORDS = {_nfc(w) for w in ("dr", "doctor", "डॉक्टर", "డాక్టర్")}
# Words that are never a name: every keyword this module knows, plus common function words and clinic
# vocabulary in the three languages (romanised and native script).
_NAME_STOP_EXTRA = (
    "a", "an", "the", "i", "me", "my", "mine", "you", "your", "we", "our", "it", "its", "it's", "is", "am", "are",
    "was", "be", "not", "and", "or", "but", "so", "to", "for", "from", "with", "at", "in", "on", "of", "by",
    "this", "that", "there", "here", "speaking", "calling", "call", "book", "booking", "booked", "appointment",
    "cancel", "reschedule", "confirm", "doctor", "dr", "clinic", "hospital", "patient", "sir", "madam", "ma'am",
    "please", "hello", "hi", "hey", "thanks", "thank", "sorry", "good", "new", "old", "again", "want", "need",
    "looking", "trying", "asking", "just", "only", "also", "time", "date", "slot", "number", "phone", "name",
    "wife", "husband", "son", "daughter", "mother", "father", "brother", "sister", "friend", "myself",
    "mera", "meri", "mere", "naam", "hai", "hain", "hoon", "hun", "hu", "h", "main", "mai", "mein", "ko", "ka",
    "ki", "ke", "se", "aur", "ya", "bol", "raha", "rahi", "rha", "rhi", "kar", "karna", "chahiye", "chahta",
    "chahti", "lena", "liye", "wala", "wali", "abhi", "kuch", "namaste", "namaskar", "मेरा", "मेरी", "नाम", "है",
    "हैं", "हूँ", "हूं", "मैं", "बोल", "रहा", "रही", "और", "नमस्ते", "डॉक्टर",
    "naa", "na", "peru", "nenu", "nadi", "andi", "garu", "gaaru", "ni", "ku", "lo", "kaavali", "matladutunnanu",
    "maatladutunnanu", "matladutunna", "cheppandi", "kosam", "namaskaram", "నా", "పేరు", "నేను", "అండి", "గారు",
    "మాట్లాడుతున్నాను", "నమస్కారం", "డాక్టర్",
    # Telugu function words and English fillers in Telugu script that open a sentence: "మాకు లైక్"
    # (to us, like) was taken as a caller's name. And the script-English replies the normaliser
    # turns back into English, in case a caller's reply reaches here unnormalised.
    "మాకు", "మీకు", "నాకు", "లైక్", "సో", "జస్ట్", "యా", "బ్రో", "మీ", "మీరు", "అది", "ఇది", "ఆ", "ఊ",
    "no", "yes", "okay", "ok", "bye", "done", "correct", "sorry", "hello",
    # A caller who did not catch the question ("hmm, what?") was thanked as "What": question and
    # repair words are never a name, in any of the three languages.
    "what", "whats", "what's", "who", "whom", "why", "how", "which", "where", "when", "pardon", "huh",
    "come", "repeat", "didn't", "didnt", "hear", "understand", "sorry?", "kya", "kaun", "kyun", "kaise",
    "kahan", "kab", "क्या", "कौन", "क्यों", "कैसे", "कहाँ", "कब", "ఏంటి", "ఏమిటి", "ఏం", "ఎవరు", "ఎందుకు",
    "ఎలా", "ఎక్కడ", "ఎప్పుడు",
    # Hesitation sounds, which speech recognition writes out ("Thank you, Err.").
    "err", "er", "erm", "uhh", "uhm", "um", "ah", "ahh", "aa", "eh", "mm", "mmm", "hm", "hmmm", "ummm",
    # Forms of address and fillers before a request: "सर मेरी डिटेल्स ले लीजिए" was saved as the name
    # "सर", "అన్నా నా నంబర్ తీసుకో" as "అన్నా" (review of 2026-09-25).
    "సార్", "సర్", "మేడం", "మేడమ్", "అన్నా", "అన్న", "అక్కా", "అక్క", "సరే", "అయితే", "ఓకే",
    "सर", "मैडम", "भैया", "भाई", "दीदी", "तो", "अच्छा", "ठीक", "जी", "bhai", "bhaiya", "didi", "accha", "acha",
    # What a caller is buying, and wanting it: "నేను గోల్డ్ ప్లాన్ కొనాలనుకుంటున్నాను" (I want to buy the
    # gold plan) was taken as the name after "నేను" (I).
    "plan", "plans", "policy", "policies", "insurance", "premium", "cover", "about", "regarding",
    "ప్లాన్", "ప్లాన్స్", "పాలసీ", "ఇన్సూరెన్స్", "ఇన్స్యూరెన్స్", "ప్రీమియం", "గురించి", "కోసం",
    "प्लान", "पॉलिसी", "इंश्योरेंस", "इन्शुरन्स", "बीमा", "प्रीमियम", "बारे", "लेना", "लेनी", "करना", "खरीदना",
    "चाहता", "चाहती", "जानना",
    # Holding, thanking and putting-off words said at "your name?": "Wait", "रुकिए", "ఆగండి", "హ్మ్",
    # "धन्यवाद" and "बाद में" were each thanked as the caller's name (review of 2026-09-25).
    "wait", "hold", "minute", "minutes", "second", "seconds", "sec", "moment", "later", "maybe", "already", "told",
    "tell", "said", "say", "know", "idea", "decide", "decided",
    "रुकिए", "रुकिये", "रुको", "रुकें", "हम्म", "धन्यवाद", "शुक्रिया", "फिर", "दोबारा", "बाद", "कभी", "सोच", "मिनट",
    "सेकंड", "रहने", "दीजिए", "दीजिये", "था", "थी", "थे", "ना", "चुका", "चुकी", "चुके", "पता", "मालूम", "समझ",
    "सुनाई", "हाय", "वेट", "होल्ड",
    "ఆగండి", "ఆగు", "హ్మ్", "హ్మ్మ్", "నిమిషం", "ఒక్క", "ఒక్కసారి", "ఇంకో", "ఇంకొక", "ఇంకా", "ప్రశ్న", "మళ్ళీ",
    "మళ్లీ", "తర్వాత", "తరువాత", "కదా", "వద్దులే", "హాయ్", "వెయిట్", "హోల్డ్", "సెకండ్", "మినిట్", "మా", "మన",
    "డీటెయిల్స్", "డిటెయిల్స్", "డీటైల్స్", "వివరాలు", "details", "डिटेल्स", "जानकारी",
    "ఇంతకుముందే", "ముందే", "ఇందాక", "ఇప్పుడే", "मैंने", "पहले", "अभी",
    "maine", "bataya", "bata", "bola", "tha", "thi", "baad", "phir", "dobara", "ruko", "rukiye", "pata",
    "kada", "tarvata", "aagandi", "okka", "nimisham", "teliyadu", "teledu", "cheppanu",
    # Question and amount words: "Any discount?", "ఫీజు ఎంత?" (how much is the fee?), "సురేష్ ఉన్నారా?"
    # (is Suresh there?), "डिस्काउंट मिलेगा?" were each taken as a name at the name question.
    "any", "anything", "something", "nothing", "discount", "available",
    "ఎంత", "ఎన్ని", "ఉన్నారా", "ఉందా", "ఉంటారా", "ఉంటుందా", "ఎందుకండి", "దేనికి", "ఎవరండి",
    "कितना", "कितनी", "कितने", "मिलेगा", "मिलेगी", "लगेगा", "लगेगी", "किस", "किसलिए", "लिए", "kitna", "kisliye",
    # A number's label, and paying: "mobile 98480 12345" named the caller "Mobile", "यूपीआई" (UPI)
    # was saved as the name when the payment question looped.
    "first", "last", "next", "same", "another", "other", "alternate", "mobile", "whatsapp", "contact", "office",
    "home", "landline", "personal", "write", "note", "take", "give", "upi", "cash", "card", "gpay", "phonepe",
    "paytm", "मोबाइल", "व्हाट्सएप", "लिखिए", "लिख", "लीजिए", "लिजिए", "कॉल", "फोन", "फ़ोन", "यूपीआई", "कैश",
    "कार्ड", "गूगल", "पे", "फोनपे", "फ़ोनपे", "पेटीएम", "కాల్", "ఫోన్", "మొబైల్", "వాట్సాప్", "ఆఫీస్", "నంబర్",
    "నెంబర్", "యూపీఐ", "క్యాష్", "కార్డ్", "గూగుల్", "పే", "ఫోన్పే", "పేటీఎం",
)


def _keyword_words() -> set[str]:
    words: set[str] = set()
    tables = (
        _NUMBER_WORDS, _RELATIVE_DAYS, _WEEKDAYS, _MONTHS, _PERIODS, _HOUR_UNITS, _DATE_WORDS, _YES, _NO,
        _NEUTRAL_IDIOMS, _CLOCK_WORDS, _HALF_QUARTER, _DIGIT_MULTIPLIERS, _NAME_STOP_EXTRA, _BARE_FILLER,
        _NUMBER_CONTEXT_WORDS,
    )
    for table in tables:
        for phrase in table:
            words.update(_nfc(phrase).split())
    for phrases, _ in _SERVICE_CONCEPTS.values():
        for phrase in phrases:
            words.update(_nfc(phrase).split())
    return words


_NAME_STOP = _keyword_words()


# How callers describe themselves after "I am": never a name, whatever the case ("I am confused", "I am a
# fresher", "I'm interested"). A lower-case "-ing" word is a verb ("I am choosing universities", 21fd9a).
_SELF_DESCRIPTIONS = frozenset((
    "confused", "interested", "worried", "busy", "ready", "sure", "fine", "free", "available", "student",
    "graduate", "fresher", "working", "employed", "unemployed", "married", "single", "urgent", "okay", "ok",
    "unable", "planning", "thinking", "looking", "calling", "speaking", "asking", "trying", "going",
    # The same, as Sarvam writes them for a Telugu or Hindi caller ("నేను రెడీ", "मैं बिज़ी हूँ").
    "రెడీ", "బిజీ", "ఫ్రీ", "స్టూడెంట్", "ఇక్కడే", "ఇక్కడ", "అక్కడ", "కూడా", "रेडी", "बिज़ी", "बिजी", "फ्री",
    "स्टूडेंट", "यहाँ", "यहां", "वहाँ", "भी",
))
_VERB_ING_MIN = 5
# Verbs and questions, which no name is: at "మీ పేరు?" callers said "తర్వాత చెప్తా" (I'll tell you later),
# "ఆగండి" (wait), "తెలీదు" (don't know), "చెప్పను" (I won't say), "వినిపిస్తుందా?" (can you hear me?),
# "मैंने बताया था" (I told you), "बाद में बताऊँगा", and each was saved as the name (review of 2026-09-25).
# Stems of telling, thinking, knowing, hearing and deciding, and the endings of polite commands, negations,
# futures and questions - never how a name ends: "చందు", "శ్రీను", "భాను", "प्रिया", "गंगा" keep theirs.
_NOT_NAME_STEM = re.compile(_nfc(
    r"^(?:చెప్ప|చెప్త|చెబు|చెబ|ఆలోచ|తెలి|తెలీ|వినిపి|వినపడ|వినబడ|అర్థ|డిసైడ్|ఎందుక|ఉంద|ఉన్నా|చేస్త|చేశా|చేసా|"
    r"చేయ|చేసు|बता|बोल|सोच|रुक(?!्)|समझ|सुनाई|सुनिए|सुनो|दोबारा|कितन)"))
# An English word with a Telugu case ending ("షోరూమ్ని", the showroom; "ఆఫీస్లో", in the office) and a
# conditional ("తీసుకుంటే", if you take) are not names either.
_NOT_NAME_END = re.compile(_nfc(
    r"(?:ండి|ండీ|లేదు|లేను|కదా|నుగా|ుందా|న్నారా|ంటారా|స్తారా|న్నాయా|స్తా|స్తాను|స్తాం|స్తాము|ంటాను)$|(?<!ం)దు$|"
    r"్(?:ని|ను|కి|కు|లో|తో)$|(?:ంటే|స్తే|ితే)$|"
    r"(?:ूँगा|ूंगा|ऊँगा|ऊंगा|ूँगी|ूंगी|ऊँगी|ऊंगी|ेंगे|ेगा|ेगी|िए|िये|इए|इये)$"))
# "చెప్పాను", "ఉంటాను", "మాట్లాడుతున్నాను" (I told / I'll stay / I am speaking): a first-person verb. A name
# ending the same way is short ("భాను").
_FIRST_PERSON_TE = _nfc("ాను")
_FIRST_PERSON_MIN = 5


def _is_verb_form(low: str) -> bool:
    """A Telugu or Hindi verb, question or negation form (see _NOT_NAME_STEM)."""
    if low.isascii():
        return False
    return bool(_NOT_NAME_STEM.match(low) or _NOT_NAME_END.search(low)
                or (low.endswith(_FIRST_PERSON_TE) and len(low) >= _FIRST_PERSON_MIN))


def _is_name_token(t: _Tok) -> bool:
    return (
        t.num is None and len(t.low) >= 2 and t.low not in _NAME_STOP and t.low not in _SELF_DESCRIPTIONS
        and not (t.text.islower() and t.text.isascii() and len(t.low) >= _VERB_ING_MIN and t.low.endswith("ing"))
        and all(unicodedata.category(c)[0] in "LM" for c in t.low) and not _is_verb_form(t.low)
    )


def _name_value(tokens: list[_Tok]) -> str:
    return " ".join(t.text.capitalize() if t.text.isascii() else t.text for t in tokens)


def _collect_name(tokens: list[_Tok], start: int) -> list[_Tok]:
    """Up to three name tokens starting at ``start``, skipping a lead-in word ("is", "hai", "dr")."""
    i = start
    while i < len(tokens) and tokens[i].low in _NAME_LEAD_IN:
        i += 1
    name: list[_Tok] = []
    while i < len(tokens) and len(name) < 3 and _is_name_token(tokens[i]):
        name.append(tokens[i])
        i += 1
    return name


def _bare_name(toks: list[_Tok], *, bare: bool, question: bool = False) -> list[_Tok]:
    """Name tokens of an utterance that states no trigger phrase.

    Either the whole utterance is 1-3 name-like words ("Ravi Kumar" - any case when
    the agent asked for a name, capitalised otherwise), or a capitalised run of
    name-like words sits inside a longer utterance ("tomorrow 5 pm, Ravi, 98480 12345"):
    STT capitalises proper nouns and every keyword this module knows is excluded. A
    capitalised run inside a question is what the question is about ("What about Star
    Health?", "Is Suresh available?"), never the caller's name.
    """
    words = [t for t in toks if t.low not in _BARE_FILLER]
    if 1 <= len(words) <= 3 and all(_is_name_token(t) for t in words):
        if bare or all(t.text[0].isupper() for t in words):
            return words
    if question:
        return []
    run: list[_Tok] = []
    for i, t in enumerate(toks):
        if i > 0 and _is_name_token(t) and t.text[0].isupper() and toks[i - 1].low not in _DOCTOR_WORDS:
            run.append(t)
            if len(run) == 3:
                break
        elif run:
            break
    return run


def _cased(t: _Tok) -> bool:
    """Written in a script with capitals (Latin); Telugu and Devanagari have none to go by."""
    return t.text[:1].lower() != t.text[:1].upper()


# Question openers: a capitalised word after one is what is asked about ("Is Suresh available?").
_QUESTION_START = frozenset((
    "what", "whats", "what's", "is", "are", "do", "does", "did", "can", "could", "will", "would", "any", "how",
    "which", "who", "where", "when", "why", "should", "shall", "may",
))


def _is_question(text: _Text) -> bool:
    return "?" in text.original or (bool(text.tokens) and text.tokens[0].low in _QUESTION_START)


def _not_an_answer(text: _Text) -> bool:
    """A reply that puts the question off, turns it down, complains or asks why - whatever its words, it
    is not a name: "తర్వాత చెప్తా" (later), "रहने दीजिए" (leave it), "చెప్పాను కదా" (I told you), "मैंने
    बताया था", "I will call back", "किसलिए?" (what for?) were each saved as one (review of 2026-09-25)."""
    said = text.original
    return bool(_UNDECIDED_RE.search(text.norm) or RQ.defers(said) or RQ.soft_declines(said)
                or RQ.complains_already_told(said) or RQ.calls_back_themselves(said)
                or RQ.asks_why_details(said) or RQ.asks_why(said))


def _name_before_number(text: _Text) -> list[_Tok]:
    """"Ravi, 98480 12345" at the name question: the words before the number, when all of them are a
    name (the number's digits failed the whole-reply rule and the name was asked again, in all three
    languages; "Ravi Kumar, 98480 12345" kept only "Kumar"). Never the words after the number:
    "98480 12345 पर कॉल करो" (call on ...) and "98480 12345, wait" name nobody."""
    for digits, first, _ in _digit_runs(text):
        if _normalise_phone(digits) is None:
            continue
        words = [t for t in text.tokens[:first] if t.low not in _BARE_FILLER]
        return words if 1 <= len(words) <= 3 and all(_is_name_token(t) for t in words) else []
    return []


def _find_name(text: _Text, *, bare: bool) -> SlotHit | None:
    toks = text.tokens
    lows = [t.low for t in toks]
    triggers = sorted(_NAME_TRIGGERS, key=len, reverse=True)
    for i in range(len(toks)):
        for trigger in triggers:
            if tuple(lows[i:i + len(trigger)]) != trigger:
                continue
            name = _collect_name(toks, i + len(trigger))
            if not name:
                continue
            after = lows[i + len(trigger) + len(name):i + len(trigger) + len(name) + 3]
            if trigger in _TRIGGERS_NEEDING_COPULA and not (set(after) & _COPULAS):
                continue
            if len(trigger) == 1 and trigger[0] in _NAME_NOUNS and i > 0 and lows[i - 1] in _NOT_CALLERS:
                continue            # "మీ క్లినిక్ పేరు ..." / "your clinic's name": someone else's name
            confidence = _NAME_TRIGGERS[trigger]
            if trigger in _TRIGGERS_NEEDING_PROPER_NOUN and not all(t.text[0].isupper() for t in name):
                if any(w not in _BARE_FILLER and w not in _NAME_LEAD_IN for w in after):
                    continue
                # Only Latin script has capitals to go by: "నేను రమేష్" / "నేను సాయి కిరణ్" ending the line is
                # a name as sure as "I am Ramesh" (review of 2026-09-25); a lower-case "i am ravi" stays
                # weak, and so do three caseless words, which are more often a clause than a name.
                if any(_cased(t) for t in name) or len(name) > _CASELESS_NAME_WORDS:
                    confidence = min(confidence, _WEAK_NAME)
            raw = text.original[toks[i].start:name[-1].end]
            return SlotHit("customer_name", _name_value(name), confidence, raw, introduced=True)
    if _not_an_answer(text):
        return None
    name = (_name_before_number(text) if bare else []) or _bare_name(toks, bare=bare, question=_is_question(text))
    if name:
        raw = text.original[name[0].start:name[-1].end]
        return SlotHit("customer_name", _name_value(name), 0.7 if bare else 0.6, raw)
    return None


def extract_name(text: str, *, language: str | None = None) -> SlotHit | None:
    """Find the caller's name when the utterance clearly states one.

    Triggers: "my name is Ravi Kumar", "this is Priya", "I am Ravi", Hindi "mera naam
    Ravi hai" / "मेरा नाम रवि है" / "main Ravi bol raha hoon", Telugu "naa peru Ravi" /
    "నా పేరు రవి" / "nenu Ravi". A bare 1-3 word answer counts only when it is
    capitalised ("Ravi Kumar") - or, through ``extract_all(expecting="customer_name")``,
    in any case; so does a capitalised run inside a longer utterance ("tomorrow 5 pm,
    Ravi, 98480 12345"). Keywords (yes, tomorrow, numbers, services...) are never
    names. Latin-script names are title-cased; native-script names are kept as spoken.
    """
    return _find_name(_Text(text, language), bare=False)


# ---------------------------------------------------------------------------
# Booking ids
# ---------------------------------------------------------------------------

_BOOKING_PREFIX_RE = re.compile(r"(?<![a-z0-9])b\s*k\s*g(?:\s*[_\-]\s*|\s+)?")
_BOOKING_BODY_LEN = 12  # ids are "bkg_" + 12 hex characters


def _find_booking_id(text: _Text) -> SlotHit | None:
    s = text.original.lower()
    for m in _BOOKING_PREFIX_RE.finditer(s):
        body, end = "", m.end()
        for tm in re.finditer(r"[^\s_\-]+", s[m.end():]):
            token = tm.group().strip(".,;:!?()'\"")
            if not token or not re.fullmatch(r"[0-9a-f]+", token):
                break
            body += token
            end = m.end() + tm.end()
            if len(body) >= _BOOKING_BODY_LEN:
                break
        if len(body) >= 2:
            body = body[:_BOOKING_BODY_LEN]
            confidence = 0.95 if len(body) == _BOOKING_BODY_LEN else 0.8
            return SlotHit("booking_id", "bkg_" + body, confidence, text.original[m.start():end])
    return None


def extract_booking_id(text: str) -> SlotHit | None:
    """Find a booking id such as "bkg_1a2b3c4d5e6f", also when spoken with spaces ("bkg 1a2b 3c4d")."""
    return _find_booking_id(_Text(text))


# ---------------------------------------------------------------------------
# Everything at once
# ---------------------------------------------------------------------------

_EXPECTING_BOOST = 0.05


def extract_all(
    text: str,
    *,
    today: datetime.date,
    catalogue: list[str] | None = None,
    language: str | None = None,
    expecting: str | None = None,
) -> dict[str, SlotHit]:
    """Run every extractor over ``text`` and return the hits keyed by slot name.

    Script-written English ("నో", "ఓకే") is read as the English word first (see loanwords).

    ``expecting`` is the slot the agent just asked for. It enables bare answers -
    "4" as a time, "5" as a day of the month, "ravi" as a name - and adds a small
    confidence boost to that slot when it is found.
    """
    t = _Text(to_english(text), language)
    hits: dict[str, SlotHit] = {}
    for hit in (
        _find_date(t, today, bare=expecting == "date"),
        _find_time(t, bare=expecting == "time"),
        _find_phone(t),
        _find_service(t, catalogue, bare=expecting == "service") if catalogue else None,
        _find_yes_no(t),
        _find_booking_id(t),
        _find_name(t, bare=expecting == "customer_name"),
    ):
        if hit:
            hits[hit.slot] = hit
    if expecting in hits:
        boosted = min(1.0, round(hits[expecting].confidence + _EXPECTING_BOOST, 2))
        hits[expecting] = replace(hits[expecting], confidence=boosted)
    return hits
