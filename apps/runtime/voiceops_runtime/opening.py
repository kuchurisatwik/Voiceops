"""What the receptionist says first, in the language the agent was configured with.

The agent's ``voice_settings.language`` (en-IN / hi-IN / te-IN, or the short STT tags en, hi,
te) decides the language of the opening disclosure, the default voice language, and the
instruction that tells the model which language to start in. Native script is used for
Hindi and Telugu so the voice reads them as Hindi and Telugu, not as romanised English.
"""
from __future__ import annotations

import re

from voiceops_runtime.script_language import voice_language

DEFAULT_LANGUAGE = "en-IN"

# STT and config tags -> the BCP-47 tag the Sarvam voice expects.
TTS_LANGUAGE = {
    "en": "en-IN", "en-in": "en-IN", "en-IN": "en-IN",
    "hi": "hi-IN", "hi-in": "hi-IN", "hi-IN": "hi-IN",
    "te": "te-IN", "te-in": "te-IN", "te-IN": "te-IN",
}
LANGUAGE_NAME = {"en-IN": "English", "hi-IN": "Hindi", "te-IN": "Telugu"}

# Compliance disclosure (AI + recording) in ONE short sentence: the caller waits for all of it
# before they can speak, and the old two-sentence version took 5.5-8.9 s to play.
DISCLOSURE = {
    "en-IN": "Hi, this is an AI assistant on a recorded line.",
    "hi-IN": "नमस्ते, मैं AI असिस्टेंट हूँ, यह कॉल रिकॉर्ड हो सकती है।",
    "te-IN": "నమస్కారం, నేను AI అసిస్టెంట్‌ని, ఈ కాల్ రికార్డ్ కావచ్చు.",
}
QUESTION = {
    "en-IN": "How can I help?",
    "hi-IN": "बताइए, मैं कैसे मदद करूँ?",
    "te-IN": "చెప్పండి, ఎలా సహాయం చేయాలి?",
}


def normalize_language(code: str | None, default: str = DEFAULT_LANGUAGE) -> str:
    """Map any supported language tag to the voice's tag; unknown or empty -> ``default``."""
    if not code or not isinstance(code, str):
        return default
    key = code.strip()
    return TTS_LANGUAGE.get(key) or TTS_LANGUAGE.get(key.lower()) or default


# The disclosure with the business named ("Biryani House's AI assistant"), when the agent has one.
DISCLOSURE_NAMED = {
    "en-IN": "Hi, this is {name}'s AI assistant on a recorded line.",
    "hi-IN": "नमस्ते, मैं {name} की AI असिस्टेंट हूँ, यह कॉल रिकॉर्ड हो सकती है।",
    "te-IN": "నమస్కారం, నేను {name} AI అసిస్టెంట్‌ని, ఈ కాల్ రికార్డ్ కావచ్చు.",
}


# The caller waits for the whole opening before they can speak: a 13 s greeting was talked over within
# 14 ms (aa4ac3). Longer than this, only the greeting's closing question is kept.
GREETING_MAX_CHARS = 90
_SENTENCE = re.compile(r"(?<=[.!?।])\s+")


def _greeting(lang: str, greeting: str) -> str:
    """The configured greeting as it can be said after the disclosure, or the standard question.

    A Telugu or Hindi agent's greeting typed in English was read by the Telugu voice straight after a
    Telugu disclosure ("నమస్కారం, నేను ... Thank you for calling SecureShield Insurance. I can help you
    with policies, renewals, claims ..."): the disclosure already names the business, so a greeting in any
    other language than the agent's (English on Telugu, Telugu on Hindi, Hindi on English) gives way to
    the question in the agent's language.
    """
    if not greeting or voice_language(greeting, lang) != lang:
        return QUESTION[lang]
    if len(greeting) <= GREETING_MAX_CHARS:
        return greeting
    question = next((s for s in reversed(_SENTENCE.split(greeting)) if s.rstrip().endswith("?")), "")
    return question if question and len(question) <= GREETING_MAX_CHARS else QUESTION[lang]


def opening_line(language: str, greeting: str | None = None, business_name: str | None = None) -> str:
    """Disclosure first, then the configured greeting (or the standard question)."""
    lang = normalize_language(language)
    tail = _greeting(lang, (greeting or "").strip())
    name = (business_name or "").strip()
    disclosure = DISCLOSURE_NAMED[lang].format(name=name) if name else DISCLOSURE[lang]
    return disclosure + " " + tail


def language_instruction(language: str) -> str:
    """Prompt sentence that makes the model open, and stay, in the configured language."""
    name = LANGUAGE_NAME[normalize_language(language)]
    return (f" Start the conversation in {name}. If the caller speaks a different language, "
            f"reply in the caller's language from then on.")
