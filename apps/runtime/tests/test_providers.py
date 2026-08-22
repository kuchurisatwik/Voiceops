"""Streaming provider interfaces + mocks (R1, ADR-0006) and voice mapping (ADR-0001)."""
from voiceops_runtime.providers import (
    Language,
    MockLLM,
    MockSTT,
    MockTelephony,
    MockTTS,
    STTResult,
)
from voiceops_runtime.voices import DEFAULT_VOICE_MAP, VoiceChoice, VoiceMap

# --- STT streaming ----------------------------------------------------------

def test_mock_stt_streams_partials_then_final():
    stt = MockSTT([("what are your hours", Language.INDIAN_ENGLISH.value)])
    results = list(stt.stream_transcribe([b"<audio>"]))
    assert all(isinstance(r, STTResult) for r in results)
    assert [r.is_final for r in results] == [False, False, False, True]
    assert results[-1].text == "what are your hours"
    assert results[-1].language == "en-IN"


def test_mock_stt_carries_language_tag():
    stt = MockSTT([("doctor gaaru unnara", Language.TELUGU.value)])
    final = [r for r in stt.stream_transcribe([b""]) if r.is_final][0]
    assert final.language == "te"


def test_mock_stt_exhausts_turns():
    stt = MockSTT([("hi", "en-IN")])
    assert stt.has_more() is True
    list(stt.stream_transcribe([b""]))
    assert stt.has_more() is False
    assert list(stt.stream_transcribe([b""])) == []  # no more turns


# --- LLM streaming ----------------------------------------------------------

def test_mock_llm_streams_sentences_and_stays_concise():
    llm = MockLLM()
    chunks = list(llm.stream_respond("sys", [{"role": "caller", "text": "what are your hours?"}]))
    assert chunks  # streamed at least one sentence
    assert "9 AM to 6 PM" in " ".join(chunks)
    # Concise: 1-2 sentences (response-length policy).
    assert len(chunks) <= 2


def test_mock_llm_booking_intent():
    text = " ".join(MockLLM().stream_respond("sys", [{"role": "caller", "text": "I want to book an appointment"}]))
    assert "book" in text.lower()


# --- TTS streaming ----------------------------------------------------------

def test_mock_tts_streams_chunks():
    tts = MockTTS()
    chunks = list(tts.stream_synthesize("hello there friend", voice="v", language="en-IN"))
    assert [c.decode() for c in chunks] == ["hello", "there", "friend"]


# --- Telephony --------------------------------------------------------------

def test_mock_telephony_records_playback():
    tel = MockTelephony()
    tel.answer("c1")
    tel.play("c1", [b"hello", b"world"])
    tel.hangup("c1")
    assert tel.answered and tel.hung_up
    assert tel.played == ["hello", "world"]


# --- Voice mapping (ADR-0001) ----------------------------------------------

def test_voice_map_resolves_per_language():
    # Real Bulbul v3 speaker names.
    assert DEFAULT_VOICE_MAP.resolve("te").voice == "ritu"
    assert DEFAULT_VOICE_MAP.resolve("hi").voice == "shubh"
    assert DEFAULT_VOICE_MAP.resolve("en-IN").voice == "aditya"


def test_voice_map_falls_back_to_default():
    # An unmapped language falls back to the default voice, never crashes.
    assert DEFAULT_VOICE_MAP.resolve("fr").voice == "aditya"


def test_voice_map_from_config():
    vm = VoiceMap.from_config(
        {
            "default_language": "hi",
            "languages": {
                "hi": {"voice": "v-hi", "provider": "sarvam"},
                "te": {"voice": "v-te"},
            },
        }
    )
    assert vm.resolve("te") == VoiceChoice(voice="v-te", provider="sarvam")
    assert vm.resolve("unknown").voice == "v-hi"  # default is hi
    assert set(vm.languages) == {"hi", "te"}
