"""A call that died must say so, in words the caller can act on.

Reporting a failed call as "completed" is worse than reporting nothing: the console shows a
handled call the caller heard nothing on, and the demo page thanks them for trying.
"""
from __future__ import annotations

from voiceops_runtime.failures import UNAVAILABLE_MESSAGE, classify_session_error, failure_summary


class _Err:
    """Shaped like LiveKit's STTError / TTSError / LLMError."""

    def __init__(self, type_: str, error: object, label: str = "") -> None:
        self.type = type_
        self.error = error
        self.label = label


def test_running_out_of_credits_is_its_own_cause():
    """No amount of retrying fixes it, so it must be distinguishable from a blip."""
    err = _Err("stt_error", 'Sarvam STT WebSocket closed: {"close_reason": "Credits exhausted. Add credits"}')
    assert classify_session_error(err)["code"] == "provider_quota"
    assert classify_session_error(_Err("tts_error", "402 insufficient_quota_error"))["code"] == "provider_quota"


def test_each_failing_dependency_is_named():
    assert classify_session_error(_Err("stt_error", "socket reset"))["code"] == "speech_recognition_unavailable"
    assert classify_session_error(_Err("tts_error", "socket reset"))["code"] == "speech_synthesis_unavailable"
    assert classify_session_error(_Err("llm_error", "socket reset"))["code"] == "language_model_unavailable"


def test_an_unrecognised_error_still_produces_a_usable_verdict():
    out = classify_session_error(_Err("something_new", "boom"))
    assert out["code"] == "voice_service_error" and out["message"] == UNAVAILABLE_MESSAGE


def test_the_callers_sentence_never_leaks_the_provider_or_the_billing_reason():
    """The guest is shown this; who we buy speech from and why they refused is not their business."""
    out = classify_session_error(_Err("stt_error", "Sarvam: Credits exhausted. Add credits in the console", "sarvam"))
    assert "sarvam" not in out["message"].lower()
    assert "credit" not in out["message"].lower()
    # ... but the operator still gets the detail, on the call record.
    assert "Credits exhausted" in out["detail"] and out["detail"].startswith("sarvam: ")


def test_the_detail_is_bounded_so_one_bad_call_cannot_bloat_the_record():
    assert len(classify_session_error(_Err("stt_error", "x" * 5000))["detail"]) <= 520


def test_anything_error_shaped_is_accepted():
    """Never raise while explaining a failure: this runs inside the shutdown path."""
    assert classify_session_error(None)["code"] == "voice_service_error"
    assert classify_session_error(RuntimeError("plain exception"))["code"] == "voice_service_error"


def test_operators_get_a_plain_summary_per_code():
    assert "billing" in failure_summary("provider_quota")
    assert failure_summary("something_else") == "the call ended with an error"
