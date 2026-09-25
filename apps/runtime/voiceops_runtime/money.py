"""Say money in the language the sentence is in.

A model writing a Telugu reply still reaches for "INR 5 లక్షల" or "Rs. 29,999", because that is how
prices are written down in India. Handed to a Telugu voice, the amount comes out in Telugu and the
currency in English - which is what a caller hears as the agent switching language mid-price.

The amount itself is left as digits: the synthesiser reads those in whatever language it is set to,
and it is better at that than a hand-written number speller would be. Only the currency marker is
translated, and moved to where that language puts it.
"""
from __future__ import annotations

import re

# Where the currency word goes, and what it is called.
_CURRENCY = {
    "en-IN": ("rupees", "after"),
    "hi-IN": ("रुपये", "after"),
    "te-IN": ("రూపాయలు", "after"),
}

# An amount: digits with grouping commas, and a decimal part only when digits follow the point, so
# the full stop that ends a sentence is never swallowed into the number.
_AMOUNT = r"[\d०-९౦-౯][\d,०-९౦-౯]*(?:\.\d+)?"
# A scale word belongs to the amount. "5 లక్షల" is one quantity and the currency goes after the
# whole of it - putting it in between gives "5 రూపాయలు లక్షల", which is nonsense.
# Longest form first in every group: alternation takes the first match, so listing "లక్ష" before
# "లక్షల" leaves the trailing letter stranded and the currency word lands inside the word.
_SCALE = (r"(?:\s*(?:lakhs?|crores?|thousand|million|"
          r"లక్షలు|లక్షల|లక్ష|కోట్ల|కోటి|వేలు|వేల|"
          r"लाखों|लाख|करोड़ों|करोड़|करोड|हज़ार|हजार))?")
# "₹500", "INR 5 లక్షల", "Rs. 29,999" - an amount with a marker in front of it.
_PREFIXED = re.compile(rf"(?:₹|\bINR\b|\bRs\.?|\bRS\.?)\s*({_AMOUNT}{_SCALE})", re.IGNORECASE)
# "500 rupees" written in English inside a sentence that is not English.
_SUFFIXED_EN = re.compile(rf"({_AMOUNT}{_SCALE})\s*\b(?:rupees|rupee)\b", re.IGNORECASE)
# A bare marker with no amount beside it ("prices are in INR").
_BARE = re.compile(r"₹|\bINR\b|\bRs\.?(?=\s|$)", re.IGNORECASE)


# An unfinished money expression at the end of a streamed piece.
_TRAILING = re.compile(
    # a marker still waiting for its amount ("...ధర INR"), possibly with the amount part-spelled
    r"(?:₹|\bINR\b|\bRs\.?)[ \t]*(?:[\d][\d,]*)?[ \t]*$"
    # ...or an amount that may still be mid-number: "...INR 32,99" with the "9" yet to arrive.
    # Ending in a digit or a grouping comma means unfinished; a full stop means done.
    r"|[\d][\d,]*$",
    re.IGNORECASE)


def split_trailing_marker(text: str) -> tuple[str, str]:
    """``(say_now, hold_back)`` for a currency marker left dangling at the end of a piece.

    Synthesis is fed clause by clause, so "INR" and "32,999" routinely arrive in different pieces.
    Localising them apart puts the currency word in front of its amount and loses the space between
    them - "ధర రూపాయలు32,999", from a real call. Hold the marker back to meet its amount.
    """
    match = _TRAILING.search(text or "")
    if not match:
        return text, ""
    return text[:match.start()], text[match.start():]


def localise_currency(text: str, language: str) -> str:
    """Rewrite currency markers in ``text`` into ``language``.

    Idempotent, so it is safe to apply to a line more than once, and a no-op for a language we have
    no word for rather than a guess.
    """
    if not text:
        return text
    entry = _CURRENCY.get(language)
    if entry is None:
        return text
    word, _position = entry

    def _amount(match: re.Match[str]) -> str:
        return f"{match.group(1)} {word}"

    out = _PREFIXED.sub(_amount, text)
    if language != "en-IN":
        # "500 rupees" is correct English; inside a Hindi or Telugu sentence it is the half-switch.
        out = _SUFFIXED_EN.sub(_amount, out)
    out = _BARE.sub(word, out)
    # Collapse a double currency word produced by text that already said it ("29,999 రూపాయలు").
    # Nothing else is touched: this runs on streamed pieces, and the spaces at their edges are what
    # keep the words apart once they are joined back together.
    return re.sub(rf"(?:{re.escape(word)})(\s+{re.escape(word)})+", word, out)
