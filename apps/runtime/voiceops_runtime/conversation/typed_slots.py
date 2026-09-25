"""Extractors for the slot types a tenant can declare on a custom goal.

Built-in types (date, time, phone, name, service, booking_id, yes_no) reuse the receptionist's
extractors in ``slots.py``; the types here cover what other roles need: a free-text answer, a
number, a six-digit PIN code, and a choice from a fixed list with per-language synonyms.
"""
from __future__ import annotations

import re

from voiceops_runtime.conversation import slots as S
from voiceops_runtime.conversation.goals import SlotSpec

# Declared slot type -> the slot name the built-in extractors produce.
BUILTIN_SLOT_NAMES = {
    "date": "date", "time": "time", "phone": "phone_number", "phone_number": "phone_number",
    "name": "customer_name", "customer_name": "customer_name", "service": "service",
    "booking_id": "booking_id", "yes_no": "yes_no",
}
TEXT_TYPES = ("text", "address", "free_text", "notes")
MAX_TEXT_CHARS = 240
_PINCODE_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")
# A quantity is a number on its own: "4B" in an address or "A17" in a reference is not one.
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9])(\d{1,6})(?![A-Za-z0-9])")
# What speech-to-text makes of a bare number spoken alone ("Two" -> "To").
# A choice word this short must be said as a word of its own ("upi", not inside "coupling").
_SHORT_CHOICE = 3
_NUMBER_HOMOPHONES = {"to": 2, "too": 2, "tu": 2, "for": 4, "fore": 4, "won": 1, "one": 1, "ate": 8, "free": 3,
                      "tree": 3, "sex": 6, "sixth": 6, "fife": 5, "nein": 9, "nine": 9, "tin": 10, "ten": 10}


def canonical_slot_name(spec: SlotSpec) -> str | None:
    """The built-in extractor slot behind a declared slot, or None for the types handled here."""
    return BUILTIN_SLOT_NAMES.get(spec.type)


def extract_custom(text: str, spec: SlotSpec, *, language: str | None, awaiting: bool) -> S.SlotHit | None:
    """A hit for a text / number / pincode / choice slot, or None."""
    clean = (text or "").strip()
    if not clean:
        return None
    kind = spec.type
    if kind == "choice":
        low = " " + clean.lower() + " "
        # "phone pe" / "g pay" said apart are "phonepe" / "gpay" (review of 2026-09-25).
        joined = low.replace(" ", "")
        best: tuple[int, str] | None = None
        for value, synonyms in spec.options.items():
            for word in (value, *synonyms):
                w = word.lower().strip()
                if not w:
                    continue
                probe = f" {w} " if len(w) <= _SHORT_CHOICE else w
                said = probe in low or (len(w) > _SHORT_CHOICE and w.replace(" ", "") in joined)
                if said and (best is None or len(w) > best[0]):
                    best = (len(w), value)
        if best is None:
            return None
        return S.SlotHit(slot=spec.name, value=best[1], confidence=0.9 if awaiting else 0.7, raw=clean)
    if kind == "pincode":
        m = _PINCODE_RE.search(S.digits_from_words(clean, language) or clean)
        if not m:
            return None
        return S.SlotHit(slot=spec.name, value=m.group(1), confidence=0.9 if awaiting else 0.6, raw=clean)
    if kind == "number":
        digits = S.digits_from_words(clean, language) or clean
        m = _NUMBER_RE.search(digits)
        if not m and awaiting:
            words = [w.strip(".,!?").lower() for w in clean.split()]
            if len(words) <= 2 and words and words[0] in _NUMBER_HOMOPHONES:
                value = str(_NUMBER_HOMOPHONES[words[0]])
                return S.SlotHit(slot=spec.name, value=value, confidence=0.7, raw=clean)
        if not m:
            return None
        confidence = 0.85 if awaiting else 0.5
        return S.SlotHit(slot=spec.name, value=str(int(m.group(1))), confidence=confidence, raw=clean)
    if kind in TEXT_TYPES:
        if not awaiting:
            return None  # free text can only be captured when it answers our question
        return S.SlotHit(slot=spec.name, value=clean[:MAX_TEXT_CHARS].rstrip(" .।"), confidence=0.9, raw=clean)
    return None
