"""Streaming CallSession end-to-end with mock providers (R1, ADR-0006).

No network: a capturing publisher records emitted events. Verifies the disclosure
runs first, the fine-grained lifecycle events are emitted, transcript segments
carry language, usage is reported for cost derivation, and TTFA is measured.
"""
from voiceops_runtime.providers import (
    Language,
    MockLLM,
    MockSTT,
    MockTelephony,
    MockTTS,
)
from voiceops_runtime.session import DISCLOSURE_BY_LANGUAGE, CallSession


class CapturingPublisher:
    def __init__(self) -> None:
        self.events: list[dict] = []

    def publish(self, event: dict) -> dict:
        self.events.append(event)
        return {"status": "accepted"}


def _run(caller_turns, greeting_language=Language.INDIAN_ENGLISH.value):
    pub = CapturingPublisher()
    tel = MockTelephony()
    session = CallSession(
        organization_id="org-1",
        agent_id="agent-1",
        from_number="+919000000001",
        to_number="+911140000000",
        stt=MockSTT(caller_turns),
        llm=MockLLM(),
        tts=MockTTS(),
        telephony=tel,
        publisher=pub,
        greeting_language=greeting_language,
    )
    call_id = session.run()
    return session, pub, tel, call_id


def _types(pub):
    return [e["event_type"] for e in pub.events]


def test_disclosure_played_before_any_stt():
    _, pub, tel, _ = _run([("what are your hours", "en-IN"), ("thanks bye", "en-IN")])
    types = _types(pub)
    assert "call.disclosure_played" in types
    # Disclosure must precede the first STT event.
    assert types.index("call.disclosure_played") < types.index("stt.started")
    # The English disclosure text was actually spoken to telephony.
    assert " ".join(tel.played).startswith("Hi,")


def test_full_lifecycle_events_emitted():
    _, pub, _, _ = _run([("what are your hours", "en-IN"), ("thanks bye", "en-IN")])
    types = set(_types(pub))
    for expected in {
        "call.started", "call.connected", "call.disclosure_played",
        "stt.started", "stt.completed", "intent.detected",
        "llm.started", "llm.completed", "tts.started", "tts.first_audio",
        "tts.completed", "call.transcript.ready", "recording.ready", "call.ended",
    }:
        assert expected in types, f"missing event: {expected}"


def test_call_ended_carries_usage_for_cost_derivation():
    session, pub, _, _ = _run([("i want to book an appointment", "en-IN"), ("thanks bye", "en-IN")])
    ended = [e for e in pub.events if e["event_type"] == "call.ended"][0]
    usage = ended["payload"]["usage"]
    assert usage["tts_characters"] > 0
    assert usage["telephony_minutes"] > 0
    assert usage["llm_output_tokens"] > 0
    # No tools in R1.
    assert usage["tool_invocations"] == 0


def test_transcript_segments_carry_language():
    _, pub, _, _ = _run([("doctor gaaru unnara", "te"), ("thanks bye", "te")], greeting_language="te")
    transcript = [e for e in pub.events if e["event_type"] == "call.transcript.ready"][0]
    segs = transcript["payload"]["segments"]
    # Caller Telugu turn is captured with its language tag.
    assert any(s["speaker"] == "caller" and s["language"] == "te" for s in segs)


def test_ttfa_is_measured():
    session, _, _, _ = _run([("what are your hours", "en-IN"), ("thanks bye", "en-IN")])
    assert session.last_ttfa_ms is not None
    assert session.last_ttfa_ms >= 0


def test_hindi_disclosure_selected():
    _, _, tel, _ = _run([("namaste", "hi"), ("dhanyavaad", "hi")], greeting_language="hi")
    spoken = " ".join(tel.played)
    assert spoken.startswith(DISCLOSURE_BY_LANGUAGE["hi"].split()[0])  # "Namaste,"
