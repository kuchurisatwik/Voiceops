"""Only voices the speech service speaks, and an honest code when it refuses one.

On 2026-09-25 a demo made with the voice "sophia" failed on its first word, every time: the LiveKit
plugin's speaker table still listed it, Sarvam's server did not. The demo page then said the voice
service was over quota, because the server's request id ("...-402c-...") contained "402".
"""
from __future__ import annotations

import pathlib
import re

import pytest

from voiceops_runtime.failures import classify_session_error, failure_summary
from voiceops_runtime.voices import (
    BULBUL_V3_SPEAKERS,
    FEMALE_FALLBACK,
    MALE_FALLBACK,
    USABLE_SPEAKERS,
    supported_speaker,
)

API = pathlib.Path(__file__).resolve().parents[2] / "api" / "app"
# What Sarvam answered on the real call (request id and all).
SARVAM_REFUSAL = (
    'TTS API error from Sarvam: {"type":"error","data":{"request_id":"20260925_18115270-9d2f-402c-8172-'
    '2cbfb84de14d","message":"400: Speaker \'sophia\' is not recognized. Available speakers for bulbul:v3 '
    'are: aditya, ritu, ashutosh","code":422}}')


class _Err:
    def __init__(self, type_: str, error: object) -> None:
        self.type, self.error, self.label = type_, error, ""


def test_a_refused_voice_is_named_as_such_not_as_quota():
    out = classify_session_error(_Err("tts_error", SARVAM_REFUSAL))
    assert out["code"] == "voice_not_supported"
    assert "voice" in failure_summary("voice_not_supported")


def test_a_402_inside_a_request_id_is_not_a_billing_error():
    err = _Err("tts_error", 'socket closed {"request_id":"20260925_1-402c-8172"}')
    assert classify_session_error(err)["code"] == "speech_synthesis_unavailable"


@pytest.mark.parametrize("detail", ["402 insufficient_quota_error", "HTTP 402 Payment Required", "status: 402",
                                    "Credits exhausted. Add credits", "Quota exceeded for this key"])
def test_billing_errors_are_still_quota(detail):
    assert classify_session_error(_Err("tts_error", detail))["code"] == "provider_quota"


def test_a_quotation_is_not_a_quota():
    err = _Err("llm_error", "request failed while generating the quotation reply")
    assert classify_session_error(err)["code"] == "language_model_unavailable"


@pytest.mark.parametrize("speaker, expected", [
    ("sophia", FEMALE_FALLBACK), ("amelia", FEMALE_FALLBACK), ("Anushka", FEMALE_FALLBACK),
    ("abhilash", MALE_FALLBACK), ("", MALE_FALLBACK), (None, MALE_FALLBACK),
    ("ritu", "ritu"), ("Shubh", "shubh"), ("kavitha", "kavitha"),
    # On the server's list but not in the plugin's table: the plugin would refuse it before any request.
    ("anand", MALE_FALLBACK),
    # Not a name at all (a hand-edited config): no crash, a usable voice.
    (123, MALE_FALLBACK), (["ritu"], MALE_FALLBACK), ({"name": "ritu"}, MALE_FALLBACK),
])
def test_an_unsupported_voice_becomes_a_supported_one(speaker, expected):
    assert supported_speaker(speaker) == expected
    assert supported_speaker(speaker) in USABLE_SPEAKERS <= BULBUL_V3_SPEAKERS


def _quoted(block: str) -> set[str]:
    return set(re.findall(r'"([a-z]+)"', block))


def test_every_voice_the_console_and_demo_form_offer_is_one_sarvam_speaks():
    demo = (API / "voices.py").read_text(encoding="utf-8")        # the list the demo form and API use
    offered = set()
    for name in ("FEMALE_VOICES", "MALE_VOICES"):
        m = re.search(rf"^{name} = \(([^)]*)\)", demo, re.M)
        assert m, name
        offered |= _quoted(m.group(1))
    app_js = (API / "web" / "app.js").read_text(encoding="utf-8")
    for pattern in (r"const FEMALE = \[([^\]]*)\]", r"const MALE = \[([^\]]*)\]",
                    r'\["Female voices", \[([^\]]*)\]', r'\["Male voices", \[([^\]]*)\]'):
        m = re.search(pattern, app_js)
        assert m, pattern
        offered |= _quoted(m.group(1))
    assert offered and offered <= USABLE_SPEAKERS, sorted(offered - USABLE_SPEAKERS)


@pytest.mark.parametrize("sentence", [
    "Our consultants handle GST filing and monthly billing for small firms.",
    "You can visit us at Suite 402, Cyber Towers, Hitec City.",
    "Each partner takes a limited quota of new clients every month.",
])
def test_the_agents_own_sentence_is_not_read_as_the_providers_reason(sentence):
    err = _Err("tts_error", f"no audio frames were pushed for text: {sentence}")
    assert classify_session_error(err)["code"] == "speech_synthesis_unavailable"


def test_causes_waiting_will_not_fix_are_not_called_temporary():
    quota = classify_session_error(_Err("stt_error", "Credits exhausted"))
    voice = classify_session_error(_Err("tts_error", SARVAM_REFUSAL))
    assert "few minutes" not in quota["message"] and "voice" in voice["message"].lower()


def test_the_worker_counts_only_turns_that_finally_failed():
    src = (pathlib.Path(__file__).resolve().parents[1] / "voiceops_runtime" / "worker.py").read_text(encoding="utf-8")
    assert 'getattr(getattr(evt, "error", None), "recoverable", False)' in src
    assert 'silent_turns["count"] = 0' in src
    # Delivery values the plugin refuses are clamped before the TTS is built.
    assert "pace = min(3.0, max(0.3, pace))" in src
