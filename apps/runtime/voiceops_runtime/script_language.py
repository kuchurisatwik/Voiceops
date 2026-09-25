"""Which language a line should be SPOKEN in, decided by the script it is written in.

The synthesiser renders digits, currency and abbreviations in whatever language it was configured
with, not in the language of the words it was handed. Saying "The price is 32,999 rupees" while
the voice is set to Hindi produces an English sentence with a Hindi number in the middle - which
is what a caller hears as broken, and no amount of prompting fixes it, because the model did its
job and the voice did not.

So the voice follows the text: whatever script the reply is written in decides how it is spoken.
"""
from __future__ import annotations

DEVANAGARI = (0x0900, 0x097F)
TELUGU = (0x0C00, 0x0C7F)

HINDI = "hi-IN"
TELUGU_IN = "te-IN"
ENGLISH = "en-IN"


def _counts(text: str) -> tuple[int, int, int]:
    """(devanagari, telugu, latin) letter counts; digits and punctuation belong to no script."""
    deva = telu = latin = 0
    for ch in text:
        code = ord(ch)
        if DEVANAGARI[0] <= code <= DEVANAGARI[1]:
            deva += 1
        elif TELUGU[0] <= code <= TELUGU[1]:
            telu += 1
        elif ch.isascii() and ch.isalpha():
            latin += 1
    return deva, telu, latin


def voice_language(text: str, default: str) -> str:
    """The voice for a line the engine wrote: its Indic language whenever it has Indic script.

    An engine line is written in the call's language with English names inside it ("మేము health
    insurance, motor insurance ... అందిస్తాము"). By letter count that line is mostly Latin, and the
    ratio rule below voiced the Telugu services list, question and all, in English (3 of 12 lines
    on one call; 15 lines in 11 of 33 Telugu and Hindi calls).
    """
    deva, telu, latin = _counts(text or "")
    if deva or telu:
        return HINDI if deva >= telu else TELUGU_IN
    return ENGLISH if latin else default


def language_of_text(text: str, default: str = ENGLISH) -> str:
    """The language to synthesise ``text`` in, or ``default`` when it carries no letters at all.

    Indic script wins over Latin whenever it is present in any real measure: Hindi and Telugu
    replies routinely quote English product names ("Comfort 3-Seater Sofa"), and those must not
    drag the whole sentence into an English voice. The reverse - an English sentence with a stray
    Indic character - is rare, and the threshold below keeps it from flipping.
    """
    deva, telu, latin = _counts(text or "")
    indic = deva + telu
    if not indic and not latin:
        return default
    if indic and indic * 4 >= latin:        # a fifth or more of the letters are Indic
        return HINDI if deva >= telu else TELUGU_IN
    return ENGLISH if latin else default
