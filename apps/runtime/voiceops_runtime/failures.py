"""Why a call ended badly, in words a caller can be shown.

A voice call depends on three outside services, and when one refuses us the session dies mid-call.
LiveKit reports that as a typed error; this turns it into a stable code plus a sentence the demo
page can show, so a caller is told the service is unavailable instead of being thanked for trying.

The caller-facing sentence never names the provider or the reason we were refused: that is the
operator's business, and it travels in ``code``/``detail`` instead.
"""
from __future__ import annotations

import re

# Provider said no for a billing reason. Worth its own code: it is the operator's to fix, and no
# amount of retrying by the caller will help. 402 counts only as a status code: a request id such as
# "20260925_18115270-9d2f-402c-..." made a rejected voice look like an unpaid bill.
QUOTA_MARKERS = ("credits exhausted", "no credits", "insufficient_quota", "payment required", "billing")
# "quota" as a word ("quota exceeded"), never inside "quotation".
_QUOTA_WORD = re.compile(r"\bquotas?\b", re.IGNORECASE)
_STATUS_402 = re.compile(r"(?<![\w-])402(?![\w-])")
# The configured voice does not exist on the service ("Speaker 'sophia' is not recognized").
_VOICE_REFUSED = re.compile(
    r"speaker\b[^.]*\b(?:not recogni[sz]ed|not supported|invalid|not compatible)", re.IGNORECASE)

_BY_TYPE = {
    "stt_error": ("speech_recognition_unavailable", "the agent could not hear you"),
    "tts_error": ("speech_synthesis_unavailable", "the agent could not speak"),
    "llm_error": ("language_model_unavailable", "the agent could not think of a reply"),
    "realtime_model_error": ("language_model_unavailable", "the agent could not think of a reply"),
}

UNAVAILABLE_MESSAGE = "The voice service is temporarily unavailable. Please try again in a few minutes."
# Causes that waiting will not fix are not called temporary.
_MESSAGES = {
    "provider_quota": "The voice service is not available for this account right now. Please try again later.",
    "voice_not_supported": "This agent's voice is not available. Please choose another voice for it and call again.",
}
# LiveKit's "no audio frames were pushed for text: <the agent's sentence>": a business line that says
# "billing" or "Suite 402" must not read as a billing refusal.
_SPOKEN_TEXT = re.compile(r"(pushed for text:).*", re.DOTALL)


def classify_session_error(error: object) -> dict:
    """``{code, message, detail}`` for a session-ending error; safe on anything error-shaped."""
    kind = str(getattr(error, "type", "") or "")
    detail = str(getattr(error, "error", "") or error or "")
    label = str(getattr(error, "label", "") or "")
    scan = _SPOKEN_TEXT.sub(r"\1", detail)

    if _VOICE_REFUSED.search(scan):
        code = "voice_not_supported"
    elif (any(marker in scan.lower() for marker in QUOTA_MARKERS) or _QUOTA_WORD.search(scan)
          or _STATUS_402.search(scan)):
        code = "provider_quota"
    else:
        code, _ = _BY_TYPE.get(kind, ("voice_service_error", "the call could not continue"))

    return {
        "code": code,
        # One sentence a caller can act on - "try again later", or, when waiting will not help,
        # what will - and the specifics in the call record.
        "message": _MESSAGES.get(code, UNAVAILABLE_MESSAGE),
        "detail": (f"{label}: " if label else "") + detail[:500],
    }


def failure_summary(code: str) -> str:
    """A short operator-facing line for logs and the console."""
    return {
        "provider_quota": "a speech/language provider refused the request for billing reasons",
        "voice_not_supported": "the agent's voice is not available on the speech service",
        "speech_recognition_unavailable": "speech recognition failed mid-call",
        "speech_synthesis_unavailable": "speech synthesis failed mid-call",
        "language_model_unavailable": "the language model failed mid-call",
    }.get(code, "the call ended with an error")
