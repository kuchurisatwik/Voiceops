"""Call session orchestrator (Phase 1 skeleton).

Runs the streaming pipeline shape for a single call:

  answer -> DISCLOSURE (non-skippable) -> [STT -> LLM -> TTS -> play]* -> hangup

and publishes durable events at each meaningful step. The disclosure step is
mandatory (decision Q-004): the agent announces it is an AI assistant and that
the call may be recorded, before any conversation. This is enforced structurally
here — the conversation loop cannot start until disclosure has played.
"""
import uuid

from voiceops_runtime.providers import (
    LLMProvider,
    STTProvider,
    TelephonyProvider,
    TranscriptSegment,
    TTSProvider,
)
from voiceops_runtime.publisher import EventPublisher

DISCLOSURE_TEXT = (
    "Hello, you're speaking with an AI assistant for the clinic. "
    "This call may be recorded for quality and record-keeping. How can I help you today?"
)


class CallSession:
    def __init__(
        self,
        *,
        organization_id: str,
        agent_id: str,
        from_number: str,
        to_number: str,
        stt: STTProvider,
        llm: LLMProvider,
        tts: TTSProvider,
        telephony: TelephonyProvider,
        publisher: EventPublisher,
        system_prompt: str = "You are a helpful dental clinic assistant.",
    ) -> None:
        self.call_id = str(uuid.uuid4())
        self.org = organization_id
        self.agent_id = agent_id
        self.from_number = from_number
        self.to_number = to_number
        self.stt, self.llm, self.tts = stt, llm, tts
        self.telephony = telephony
        self.publisher = publisher
        self.system_prompt = system_prompt
        self.history: list[dict] = []
        self.segments: list[TranscriptSegment] = []
        self._clock = 0

    def _emit(self, event_type: str, payload: dict | None = None, **extra) -> None:
        self.publisher.publish(
            {
                "organization_id": self.org,
                "call_id": self.call_id,
                "agent_id": self.agent_id,
                "from_number": self.from_number,
                "to_number": self.to_number,
                "direction": "inbound",
                "event_type": event_type,
                "payload": payload or {},
                **extra,
            }
        )

    def _speak(self, speaker: str, text: str) -> None:
        start = self._clock
        self._clock += max(1, len(text) * 40)  # rough ms estimate
        self.segments.append(TranscriptSegment(speaker, text, start, self._clock))
        if speaker == "agent":
            self.telephony.play(self.call_id, self.tts.synthesize(text))

    def run(self, max_turns: int = 6) -> str:
        self.telephony.answer(self.call_id)
        self._emit("call.started")

        # Mandatory disclosure before any conversation (Q-004).
        self._speak("agent", DISCLOSURE_TEXT)
        self._emit("call.disclosure_played")

        for _ in range(max_turns):
            caller_text = self.stt.transcribe(b"<audio>")
            if not caller_text:
                break
            self.history.append({"role": "caller", "text": caller_text})
            self._speak("caller", caller_text)

            reply = self.llm.respond(self.system_prompt, self.history)
            self.history.append({"role": "agent", "text": reply})
            self._speak("agent", reply)

            if "goodbye" in reply.lower():
                break

        # Publish transcript + recording metadata, then end the call.
        self._emit(
            "call.transcript.ready",
            {
                "language": "en",
                "segments": [
                    {"speaker": s.speaker, "text": s.text, "start_ms": s.start_ms, "end_ms": s.end_ms}
                    for s in self.segments
                ],
            },
        )
        self._emit("recording.ready", {"duration_ms": self._clock})
        self.telephony.hangup(self.call_id)
        self._emit(
            "call.ended",
            {"status": "completed", "outcome": "handled"},
            cost_estimate=round(self._clock / 60000 * 3.0, 4),  # toy cost model
        )
        return self.call_id
