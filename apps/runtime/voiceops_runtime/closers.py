"""The stock "is there anything else?" a model bolts onto every answer.

Once, at the end of a task, it is what a receptionist says. After every single reply it is the
clearest tell that a machine is talking - the caller asked one question and is being processed
rather than helped. Prompting against it works most of the time, which is not good enough, so the
last line of a model answer is checked here and dropped when it is only this.

Deliberately narrow: it matches the closing formula and nothing else. A question that carries real
content ("which colour would you like?") must survive, because the agent needs the answer.
"""
from __future__ import annotations

import re

# The formula in each language the receptionist speaks, including the transliterations Sarvam
# produces when an English sentence is transcribed in a Hindi or Telugu stream.
_PATTERNS = (
    # English: "is there anything else (I can help with)?", "can I help you with anything else?"
    r"^(is|was)\s+there\s+(anything|something)\s+else\b",
    r"^(can|may|shall|would|could)\s+i\s+(help|assist|do)\b.*\belse\b",
    r"^do\s+you\s+(need|want|have)\s+(anything|any\s+other|something)\s+else\b",
    r"^(anything|something)\s+else\b",
    r"^let\s+me\s+know\s+if\s+you\s+(need|want|have)\b",
    r"^(would|do)\s+you\s+like\s+(details|information|to\s+know)\s+(on|about)\s+any\s+other\b",
    # Hindi and Telugu. These end in (?!\S) rather than \b: an Indic word often ends in a vowel
    # sign (Telugu "ా", Hindi "ी"), which is a combining mark and not a word character, so \b
    # never matches after it and every one of these patterns would silently fail.
    r"^क्या\s+आप\s+कुछ\s+और(?!\S)",
    r"^क्या\s+मैं\s+आपकी\s+कोई\s+और(?!\S)",
    r"^कुछ\s+और\s+(जानना|मदद|चाहिए)(?!\S)",
    r"^क्या\s+आपको\s+कुछ\s+और(?!\S)",
    r"^మీకు\s+(ఇంకా|ఇంకేమైనా|మరేమైనా)(?!\S)",
    r"^ఇంకేమైనా(?!\S)",
)
_COMPILED = tuple(re.compile(p, re.IGNORECASE) for p in _PATTERNS)
_STRIP = " \t\n\r।?!.,;:\"'“”‘’"


def is_stock_closer(text: str) -> bool:
    """True when ``text`` is only the closing formula and carries nothing else."""
    line = (text or "").strip(_STRIP)
    if not line or len(line) > 90:      # a long sentence is carrying real content
        return False
    # It has to be a question; a statement of fact that merely mentions "else" is not a closer.
    if not (text or "").rstrip().endswith(("?", "？")) and not any(
            p.pattern.startswith("^let") and p.search(line) for p in _COMPILED):
        return False
    return any(p.search(line) for p in _COMPILED)
