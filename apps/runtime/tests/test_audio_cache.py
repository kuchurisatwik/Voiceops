"""The pre-synthesised opening must belong to the agent that configured it.

The cache exists so the first thing a caller hears does not wait on synthesis. That is only safe
while cached audio is identified by everything that changes how it sounds: two agents can share a
greeting, a language and a voice and still be set to speak at different speeds.
"""
from __future__ import annotations

import base64
import io
import json
import wave

import pytest

from voiceops_runtime import audio_cache
from voiceops_runtime.audio_cache import SpeechCache, cache_key

TEXT = "Thanks for calling. How can I help?"
LANG = "en-IN"
VOICE = "ritu"


def _wav_bytes(seconds: float = 0.1, sample_rate: int = 22050) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(b"\x11\x22" * int(sample_rate * seconds))
    return buf.getvalue()


@pytest.fixture()
def fake_sarvam(monkeypatch):
    """Record what was sent to the synthesiser and hand back a valid WAV."""
    sent: list[dict] = []

    class _Resp:
        def __init__(self, payload: bytes) -> None:
            self._payload = payload

        def read(self):
            return self._payload

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def _urlopen(req, timeout=None):  # noqa: ARG001
        sent.append(json.loads(req.data))
        body = json.dumps({"audios": [base64.b64encode(_wav_bytes()).decode()]}).encode()
        return _Resp(body)

    monkeypatch.setattr(audio_cache.json, "load", lambda r: json.loads(r.read()))
    monkeypatch.setattr(audio_cache.urllib.request, "urlopen", _urlopen)
    return sent


# --- identity ----------------------------------------------------------------

def test_delivery_is_part_of_the_identity():
    base = cache_key(TEXT, LANG, VOICE)
    assert cache_key(TEXT, LANG, VOICE, pace=0.8) != base
    assert cache_key(TEXT, LANG, VOICE, temperature=0.3) != base
    assert cache_key(TEXT, LANG, VOICE, pitch=0.5) != base
    # Same delivery, same identity - otherwise nothing would ever be reused.
    assert cache_key(TEXT, LANG, VOICE, pace=0.8) == cache_key(TEXT, LANG, VOICE, pace=0.8)


def test_a_slower_agent_does_not_inherit_a_faster_ones_recording(tmp_path, fake_sarvam):
    cache = SpeechCache("key", cache_dir=tmp_path)
    cache.synthesize(TEXT, LANG, VOICE, pace=1.2)

    # The same greeting in the same voice, but this agent was configured to speak slowly.
    assert cache.get(TEXT, LANG, VOICE, pace=0.8) is None
    assert cache.get(TEXT, LANG, VOICE, pace=1.2) is not None


def test_expressiveness_also_separates_recordings(tmp_path, fake_sarvam):
    cache = SpeechCache("key", cache_dir=tmp_path)
    cache.synthesize(TEXT, LANG, VOICE, temperature=1.0)
    assert cache.get(TEXT, LANG, VOICE, temperature=0.3) is None
    assert cache.get(TEXT, LANG, VOICE, temperature=1.0) is not None


# --- what reaches the synthesiser -------------------------------------------

def test_the_requested_pace_is_sent_to_the_synthesiser(tmp_path, fake_sarvam):
    SpeechCache("key", cache_dir=tmp_path).synthesize(TEXT, LANG, VOICE, pace=0.8, pitch=0.25)
    body = fake_sarvam[-1]
    assert body["pace"] == 0.8 and body["pitch"] == 0.25
    # Cached audio that ignored the setting would be worse than no cache at all.
    assert body["text"] == TEXT and body["speaker"] == VOICE


def test_a_cached_entry_survives_a_new_process(tmp_path, fake_sarvam):
    """The disk copy is keyed the same way, so a restart keeps the fast opening."""
    SpeechCache("key", cache_dir=tmp_path).synthesize(TEXT, LANG, VOICE, pace=0.8)
    fresh = SpeechCache("key", cache_dir=tmp_path)
    assert fresh.get(TEXT, LANG, VOICE, pace=0.8) is not None
    assert fresh.get(TEXT, LANG, VOICE, pace=1.0) is None


def test_get_never_synthesises(tmp_path, fake_sarvam):
    assert SpeechCache("key", cache_dir=tmp_path).get(TEXT, LANG, VOICE) is None
    assert fake_sarvam == []


def test_without_an_api_key_nothing_is_synthesised(tmp_path, fake_sarvam):
    assert SpeechCache(None, cache_dir=tmp_path).synthesize(TEXT, LANG, VOICE) is None
    assert fake_sarvam == []


# --- serving a repeated line from disk ---------------------------------------
# Measured over 70 calls: 61% of everything the agent says it has said before - the greeting 38
# times, the opening hours 35, the price line 34. Each repeat was synthesised and paid for again.

def test_a_line_said_twice_is_only_ever_synthesised_once(tmp_path, fake_sarvam):
    cache = SpeechCache("key", cache_dir=tmp_path)
    line = "We are open Monday to Saturday from 10 AM to 7 PM."

    assert cache.get(line, LANG, VOICE) is None          # first call: nothing to play
    cache.synthesize(line, LANG, VOICE)
    assert len(fake_sarvam) == 1

    for _ in range(5):                                   # every later call
        assert cache.get(line, LANG, VOICE) is not None
    assert len(fake_sarvam) == 1, "a repeated line must not reach the synthesiser again"


def test_the_cached_audio_is_the_whole_line(tmp_path, fake_sarvam):
    """Half a line played from cache would be worse than paying to synthesise it."""
    import asyncio

    from voiceops_runtime.audio_cache import frames_from_pcm

    cache = SpeechCache("key", cache_dir=tmp_path)
    sr, pcm = cache.synthesize(TEXT, LANG, VOICE)

    async def collect():
        return [f async for f in frames_from_pcm(sr, pcm)]

    frames = asyncio.run(collect())
    played = sum(f.samples_per_channel for f in frames) / sr
    assert abs(played - len(pcm) / 2 / sr) < 0.03, "cached playback must cover the whole recording"


def test_each_voice_and_language_is_cached_separately(tmp_path, fake_sarvam):
    """The same words in another language or voice are a different recording, never a substitute."""
    cache = SpeechCache("key", cache_dir=tmp_path)
    cache.synthesize(TEXT, LANG, VOICE)
    assert cache.get(TEXT, "hi-IN", VOICE) is None
    assert cache.get(TEXT, LANG, "shubh") is None
    assert cache.get(TEXT, LANG, VOICE) is not None
