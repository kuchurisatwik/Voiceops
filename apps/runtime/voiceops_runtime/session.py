"""Streaming call-session orchestrator (R1, ADR-0006).

Runs the streaming pipeline for a single call:

  answer -> DISCLOSURE (per-language, non-skippable)
         -> [ streaming STT -> route -> streamed LLM -> chunk TTS -> play ]*
         -> transcript.ready / recording.ready -> hangup -> call.ended

and publishes fine-grained durable events at each stage. Two invariants:

* **Disclosure first (ADR-0001 / Q-004).** The per-language AI + recording
  disclosure is played before any conversation; the loop cannot start until it
  has played.
* **Speak on the first chunk (ADR-0006).** TTS audio is streamed to telephony as
  soon as the first response chunk is ready, and TTFA (final transcript -> first
  audio) is measured per turn.

Usage (STT seconds, TTS characters, LLM tokens, telephony minutes, tool calls)
is accumulated and sent on ``call.ended`` so the control plane derives cost from
usage at configured rates (ADR-0005) — the runtime never prices anything itself.

R1 routing note: the full routing hierarchy (ADR-0004) lands in R2. In R1 the
runtime uses the LLM per turn but already records a ``routing_strategy`` on
``intent.detected`` so the event contract is stable when routing arrives.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from voiceops_runtime.guards import CostGuard
from voiceops_runtime.providers import (
    Language,
    LLMProvider,
    STTProvider,
    TelephonyProvider,
    TranscriptSegment,
    TTSProvider,
)
from voiceops_runtime.publisher import EventPublisher
from voiceops_runtime.routing import Orchestrator, RoutingDecision, RoutingStrategy
from voiceops_runtime.voices import DEFAULT_VOICE_MAP, VoiceMap

# Per-language spoken AI + recording disclosure (ADR-0001, Q-004). Configuration
# in production (resolved per tenant/agent/language); illustrative defaults here.
DISCLOSURE_BY_LANGUAGE = {
    Language.INDIAN_ENGLISH.value: (
        "Hi, you're speaking with an AI assistant for the clinic. "
        "This call may be recorded. How can I help you today?"
    ),
    Language.HINDI.value: (
        "Namaste, main clinic ka AI assistant hoon. "
        "Yeh call record ho sakti hai. Main aapki kaise madad karun?"
    ),
    Language.TELUGU.value: (
        "Namaskaram, nenu clinic AI assistant ni. "
        "Ee call record avvachu. Meeku ela sahayam cheyagalanu?"
    ),
}


def _word_count(text: str) -> int:
    return len(text.split())


_SENTENCE_ENDINGS = ".!?।"  # includes the Devanagari danda (।) for Hindi


def _drain_sentences(buffer: str) -> tuple[list[str], str]:
    """Split a streamed buffer into complete sentences + a trailing remainder.

    The LLM provider streams token-level deltas; the runtime aggregates them into
    sentences before chunk-level TTS (ADR-0006), so TTS is called once per
    sentence (not per token) and never on an empty fragment.
    """
    sentences: list[str] = []
    start = 0
    for i, ch in enumerate(buffer):
        if ch in _SENTENCE_ENDINGS:
            piece = buffer[start:i + 1].strip()
            if piece:
                sentences.append(piece)
            start = i + 1
    return sentences, buffer[start:]


@dataclass
class _Usage:
    """Raw measured usage, sent to the control plane for pricing (ADR-0005)."""

    stt_seconds: float = 0.0
    tts_characters: int = 0
    llm_input_tokens: int = 0
    llm_output_tokens: int = 0
    telephony_minutes: float = 0.0
    infra_minutes: float = 0.0
    tool_invocations: int = 0

    def as_payload(self) -> dict:
        return {
            "stt_seconds": round(self.stt_seconds, 3),
            "tts_characters": self.tts_characters,
            "llm_input_tokens": self.llm_input_tokens,
            "llm_output_tokens": self.llm_output_tokens,
            "telephony_minutes": round(self.telephony_minutes, 3),
            "infra_minutes": round(self.infra_minutes, 3),
            "tool_invocations": self.tool_invocations,
        }


@dataclass
class CallSession:
    organization_id: str
    agent_id: str
    from_number: str
    to_number: str
    stt: STTProvider
    llm: LLMProvider
    tts: TTSProvider
    telephony: TelephonyProvider
    publisher: EventPublisher
    voice_map: VoiceMap = field(default_factory=lambda: DEFAULT_VOICE_MAP)
    greeting_language: str = Language.INDIAN_ENGLISH.value
    system_prompt: str = "You are a helpful dental clinic assistant. Keep replies to 1-2 short sentences."
    # Optional Agent Orchestrator (ADR-0004). When set, each turn is routed
    # through the hierarchy and the LLM is used only for open turns. When None,
    # every turn goes to the LLM (legacy behaviour).
    orchestrator: Orchestrator | None = None
    # Per-call cost-amplification guard (ADR-0003). Bounds runaway LLM/tool/TTS use.
    cost_guard: CostGuard = field(default_factory=CostGuard)

    def __post_init__(self) -> None:
        self.call_id = str(uuid.uuid4())
        self.session_id = str(uuid.uuid4())
        self.history: list[dict] = []
        self.segments: list[TranscriptSegment] = []
        self.usage = _Usage()
        self._clock = 0  # deterministic virtual clock (ms)
        self.last_ttfa_ms: int | None = None
        self.turn_strategies: list[str] = []  # routing strategy used per caller turn

    # --- event helper -------------------------------------------------------

    def _emit(self, event_type: str, payload: dict | None = None, *, latency_ms: int | None = None) -> None:
        self.publisher.publish(
            {
                "event_id": str(uuid.uuid4()),
                "organization_id": self.organization_id,
                "call_id": self.call_id,
                "session_id": self.session_id,
                "agent_id": self.agent_id,
                "from_number": self.from_number,
                "to_number": self.to_number,
                "direction": "inbound",
                "event_type": event_type,
                "payload": payload or {},
                "latency_ms": latency_ms,
            }
        )

    def _tick(self, ms: int) -> None:
        self._clock += ms

    # --- speaking (streamed TTS -> telephony) -------------------------------

    def _speak(self, text: str, language: str) -> int:
        """Synthesize + play ``text`` streaming; return ms to first audio chunk."""
        voice = self.voice_map.resolve(language)
        self._emit("tts.started", {"provider": voice.provider, "voice": voice.voice, "language": language})
        chunks = self.tts.stream_synthesize(text, voice=voice.voice, language=language)

        first_audio_ms: int | None = None
        played: list[bytes] = []
        for chunk in chunks:
            if first_audio_ms is None:
                self._tick(120)  # time to first synthesized chunk (virtual)
                first_audio_ms = self._clock
                self._emit("tts.first_audio", {"provider": voice.provider}, latency_ms=120)
            else:
                self._tick(20)
            played.append(chunk)

        self.telephony.play(self.call_id, played)
        self.usage.tts_characters += len(text)
        start = first_audio_ms if first_audio_ms is not None else self._clock
        self.segments.append(
            TranscriptSegment("agent", text, language, start, self._clock)
        )
        self._emit("tts.completed", {"provider": voice.provider, "chars": len(text)})
        return first_audio_ms if first_audio_ms is not None else 0

    # --- main loop ----------------------------------------------------------

    def run(self, max_turns: int = 6) -> str:
        self.telephony.answer(self.call_id)
        self._emit("call.started", {"from_number": self.from_number, "to_number": self.to_number})
        self._emit("call.connected", {"provider": "telephony-sip"})

        # Mandatory per-language disclosure before any conversation.
        self._speak(DISCLOSURE_BY_LANGUAGE[self.greeting_language], self.greeting_language)
        self._emit("call.disclosure_played", {"language": self.greeting_language})

        for _ in range(max_turns):
            # 1) Streaming STT for the caller turn.
            self._emit("stt.started")
            language = self.greeting_language
            got_final = False
            for res in self.stt.stream_transcribe([b"<audio>"]):
                if res.is_final:
                    got_final = True
                    language = res.language
                    self._tick(200)  # STT finalization (virtual)
                    self.usage.stt_seconds += max(1.0, _word_count(res.text) * 0.4)
                    self.segments.append(
                        TranscriptSegment("caller", res.text, language, self._clock, self._clock)
                    )
                    self.history.append({"role": "caller", "text": res.text})
                    self._emit(
                        "stt.completed",
                        {"language": language, "text_len": len(res.text)},
                        latency_ms=200,
                    )
            if not got_final:
                break  # caller had nothing more to say
            turn_end_clock = self._clock

            # 2) Route the turn through the hierarchy (ADR-0004). Without an
            # orchestrator, every turn goes to the fast LLM (legacy behaviour).
            caller_text = self.history[-1]["text"]
            decision = (
                self.orchestrator.route(caller_text, language)
                if self.orchestrator is not None
                else RoutingDecision(strategy=RoutingStrategy.FAST_LLM.value)
            )
            self._emit("intent.detected", {"routing_strategy": decision.strategy, "language": language})
            self.turn_strategies.append(decision.strategy)

            first_audio_at: int | None = None

            if not decision.needs_llm:
                # 3a) Resolved without the LLM — speak the deterministic answer.
                reply = decision.response or ""
                first_audio_at = self._speak(reply, language)
                self.history.append({"role": "agent", "text": reply})
            elif not self.cost_guard.try_llm_call():
                # Cost guard tripped (runaway LLM use) → degrade to human transfer
                # rather than spending without bound (ADR-0003).
                self._emit("human.transfer_requested",
                           {"reason": "cost_guard", "tripped": self.cost_guard.tripped})
                self._emit("call.ended", {"status": "transferred", "outcome": "cost_guard_transfer",
                                          "duration_ms": self._clock, "usage": self.usage.as_payload()})
                self.telephony.hangup(self.call_id)
                return self.call_id
            else:
                # 3b) Streamed LLM -> chunk-level TTS. Speak on the first sentence.
                self._emit("llm.started", {"provider": "sarvam-llm", "route": "fast"})
                self.usage.llm_input_tokens += int(sum(_word_count(m["text"]) for m in self.history) * 1.3)
                reply_parts: list[str] = []
                # Aggregate streamed token deltas into sentences before TTS
                # (ADR-0006): the provider streams tokens; we speak once per
                # complete sentence and never send an empty fragment to TTS.
                buffer = ""
                for delta in self.llm.stream_respond(self.system_prompt, self.history):
                    buffer += delta
                    sentences, buffer = _drain_sentences(buffer)
                    for sentence in sentences:
                        reply_parts.append(sentence)
                        audio_ms = self._speak(sentence, language)
                        if first_audio_at is None:
                            first_audio_at = audio_ms
                remainder = buffer.strip()
                if remainder:  # flush any trailing partial sentence
                    reply_parts.append(remainder)
                    audio_ms = self._speak(remainder, language)
                    if first_audio_at is None:
                        first_audio_at = audio_ms
                reply = " ".join(reply_parts)
                self.usage.llm_output_tokens += int(_word_count(reply) * 1.3)
                self.history.append({"role": "agent", "text": reply})
                self._emit("llm.completed", {"provider": "sarvam-llm", "route": "fast"})

            # TTFA for the turn = first agent audio - caller turn end.
            if first_audio_at is not None:
                self.last_ttfa_ms = first_audio_at - turn_end_clock

            if "goodbye" in reply.lower():
                break
            if hasattr(self.stt, "has_more") and not self.stt.has_more():
                break

        # Finalize: telephony minutes from the virtual clock, then durable records.
        self.usage.telephony_minutes = round(self._clock / 60000, 3)
        self.usage.infra_minutes = self.usage.telephony_minutes

        self._emit(
            "call.transcript.ready",
            {
                "language": self.greeting_language,
                "segments": [
                    {"speaker": s.speaker, "text": s.text, "language": s.language,
                     "start_ms": s.start_ms, "end_ms": s.end_ms}
                    for s in self.segments
                ],
            },
        )
        self._emit("recording.ready", {"duration_ms": self._clock})
        self.telephony.hangup(self.call_id)
        self._emit(
            "call.ended",
            {
                "status": "completed",
                "outcome": "handled",
                "duration_ms": self._clock,
                "usage": self.usage.as_payload(),
            },
        )
        return self.call_id
