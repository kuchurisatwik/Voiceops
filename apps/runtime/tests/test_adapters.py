"""Real-provider adapter scaffolding: config, factory, and Sarvam adapters.

No network or credentials needed: the factory defaults to mocks, and the Sarvam
adapters expose HTTP seams (_post_json / _transcribe / _chat) that tests override
to verify request-building and response-parsing.
"""
import base64

import pytest

from voiceops_runtime.adapters.sarvam import build_multipart, parse_sse_stream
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


# --- Pure helpers: multipart builder + SSE parser ---------------------------

def test_build_multipart_encodes_field_and_file():
    body, content_type = build_multipart(
        {"model": "saarika:v2.5"},
        file_field="file",
        filename="audio.wav",
        file_bytes=b"RIFFxxxx",
        file_content_type="audio/wav",
    )
    assert content_type.startswith("multipart/form-data; boundary=----voiceops")
    boundary = content_type.split("boundary=")[1]
    assert boundary.encode() in body
    assert b'name="model"' in body and b"saarika:v2.5" in body
    assert b'name="file"; filename="audio.wav"' in body
    assert b"Content-Type: audio/wav" in body
    assert b"RIFFxxxx" in body
    assert body.rstrip().endswith(f"--{boundary}--".encode())


def test_parse_sse_stream_extracts_content_deltas():
    lines = [
        'data: {"choices":[{"delta":{"content":"We\'re open "}}]}',
        "",  # keep-alive / blank
        ': comment line',
        'data: {"choices":[{"delta":{"content":"9 to 6."}}]}',
        'data: [DONE]',
        'data: {"choices":[{"delta":{"content":"IGNORED after DONE"}}]}',
    ]
    assert list(parse_sse_stream(lines)) == ["We're open ", "9 to 6."]


def test_parse_sse_stream_skips_malformed_and_empty_content():
    lines = [
        'data: not-json',
        'data: {"choices":[{"delta":{}}]}',      # no content
        'data: {"choices":[{"delta":{"content":""}}]}',  # empty content
        'data: {"choices":[{"delta":{"content":"ok"}}]}',
    ]
    assert list(parse_sse_stream(lines)) == ["ok"]


def test_sarvam_stt_real_transcribe_builds_multipart(monkeypatch):
    """SarvamSTT._transcribe posts multipart and parses the response (network stubbed)."""
    from voiceops_runtime.adapters import sarvam as sarvam_mod

    captured = {}

    class FakeResp:
        def __init__(self, data): self._data = data
        def read(self): return self._data
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(req, timeout=30):
        captured["url"] = req.full_url
        captured["ctype"] = req.headers.get("Content-type")
        captured["has_key"] = any(k.lower() == "api-subscription-key" for k in req.headers)
        return FakeResp(b'{"transcript":"hello","language_code":"en-IN"}')

    monkeypatch.setattr(sarvam_mod.urllib.request, "urlopen", fake_urlopen)
    stt = sarvam_mod.SarvamSTT(api_key="sk-test")
    results = list(stt.stream_transcribe([b"RIFF", b"data"]))
    assert results[0].text == "hello" and results[0].language == "en-IN"
    assert captured["url"].endswith("/speech-to-text")
    assert captured["ctype"].startswith("multipart/form-data; boundary=")
    assert captured["has_key"] is True
