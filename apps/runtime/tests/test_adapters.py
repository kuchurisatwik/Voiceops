"""Real-provider adapter scaffolding: config, factory, and Sarvam adapters.

No network or credentials needed: the factory defaults to mocks, and the Sarvam
adapters expose HTTP seams (_post_json / _transcribe / _chat) that tests override
to verify request-building and response-parsing.
"""
import base64

import pytest

from voiceops_runtime.config import (
    BCP47_BY_LANGUAGE,
    ProviderNotConfigured,
    RuntimeConfig,
)
from voiceops_runtime.factory import make_llm, make_stt, make_telephony, make_tts
from voiceops_runtime.providers import MockLLM, MockSTT, MockTelephony, MockTTS

# --- Config -----------------------------------------------------------------

def test_config_defaults_to_mock():
    c = RuntimeConfig()
    assert c.stt_provider == c.tts_provider == c.llm_provider == c.telephony_provider == "mock"


def test_config_from_env_selects_sarvam():
    c = RuntimeConfig.from_env(
        {"VOICEOPS_TTS_PROVIDER": "sarvam", "SARVAM_API_KEY": "sk-test", "SARVAM_TTS_MODEL": "bulbul:v3"}
    )
    assert c.tts_provider == "sarvam"
    assert c.sarvam_api_key == "sk-test"
    assert c.stt_provider == "mock"  # untouched fields default to mock


def test_language_bcp47_mapping():
    assert BCP47_BY_LANGUAGE["te"] == "te-IN"
    assert BCP47_BY_LANGUAGE["hi"] == "hi-IN"
    assert BCP47_BY_LANGUAGE["en-IN"] == "en-IN"


# --- Factory ----------------------------------------------------------------

def test_factory_returns_mocks_by_default():
    c = RuntimeConfig()
    assert isinstance(make_stt(c, scripted_turns=[("hi", "en-IN")]), MockSTT)
    assert isinstance(make_llm(c), MockLLM)
    assert isinstance(make_tts(c), MockTTS)
    assert isinstance(make_telephony(c), MockTelephony)


def test_factory_sarvam_requires_key():
    c = RuntimeConfig(tts_provider="sarvam", sarvam_api_key=None)
    with pytest.raises(ProviderNotConfigured):
        make_tts(c)


def test_factory_sarvam_builds_with_key():
    from voiceops_runtime.adapters.sarvam import SarvamTTS

    c = RuntimeConfig(tts_provider="sarvam", sarvam_api_key="sk-test")
    assert isinstance(make_tts(c), SarvamTTS)


def test_factory_unknown_provider_raises():
    with pytest.raises(ValueError, match="Unknown"):
        make_llm(RuntimeConfig(llm_provider="acme"))


def test_factory_livekit_requires_credentials():
    c = RuntimeConfig(telephony_provider="livekit")
    with pytest.raises(ProviderNotConfigured):
        make_telephony(c, env={})


# --- Sarvam TTS (base64 decode + request shape) -----------------------------

def test_sarvam_tts_decodes_base64_and_sends_correct_request():
    from voiceops_runtime.adapters.sarvam import SarvamTTS

    captured = {}
    audio = b"RIFFfake-wav-bytes"

    class FakeTTS(SarvamTTS):
        def _post_json(self, path, payload):
            captured["path"] = path
            captured["payload"] = payload
            return {"audios": [base64.b64encode(audio).decode()]}

    tts = FakeTTS(api_key="sk-test", model="bulbul:v3")
    chunks = list(tts.stream_synthesize("Namaste", voice="ritu", language="hi"))

    assert chunks == [audio]  # base64 decoded back to raw bytes
    assert captured["path"] == "/text-to-speech"
    assert captured["payload"]["language_code"] == "hi-IN"
    assert captured["payload"]["speaker"] == "ritu"
    assert captured["payload"]["model"] == "bulbul:v3"


def test_sarvam_tts_missing_key_raises():
    from voiceops_runtime.adapters.sarvam import SarvamTTS

    with pytest.raises(ProviderNotConfigured):
        SarvamTTS(api_key=None)


# --- Sarvam STT (final result + language mapping) ---------------------------

def test_sarvam_stt_yields_final_result_with_mapped_language():
    from voiceops_runtime.adapters.sarvam import SarvamSTT

    class FakeSTT(SarvamSTT):
        def _transcribe(self, audio_bytes):
            return {"transcript": "clinic kitne baje", "language_code": "hi-IN"}

    stt = FakeSTT(api_key="sk-test")
    results = list(stt.stream_transcribe([b"audio1", b"audio2"]))
    assert len(results) == 1
    assert results[0].is_final is True
    assert results[0].text == "clinic kitne baje"
    assert results[0].language == "hi"  # mapped back from hi-IN


# --- Sarvam LLM (message building + streamed chunks) ------------------------

def test_sarvam_llm_builds_messages_and_streams():
    from voiceops_runtime.adapters.sarvam import SarvamLLM

    captured = {}

    class FakeLLM(SarvamLLM):
        def _chat(self, messages):
            captured["messages"] = messages
            yield "We're open "
            yield "9 to 6."

    llm = FakeLLM(api_key="sk-test")
    out = list(llm.stream_respond("be concise", [{"role": "caller", "text": "hours?"}]))
    assert "".join(out) == "We're open 9 to 6."
    assert captured["messages"][0] == {"role": "system", "content": "be concise"}
    assert captured["messages"][1] == {"role": "user", "content": "hours?"}
