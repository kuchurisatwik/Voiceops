"""Provider abstractions (STT / LLM / TTS / Telephony) and mock implementations.

The abstractions are the seam that keeps VoiceOps provider-agnostic. Production
adapters (Deepgram Flux, GPT-4.1 mini, Cartesia, Twilio/Exotel) implement these
same Protocols and are selected by configuration — no runtime logic changes.
"""
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class TranscriptSegment:
    speaker: str  # "caller" | "agent"
    text: str
    start_ms: int
    end_ms: int


class STTProvider(Protocol):
    def transcribe(self, audio_chunk: bytes) -> str: ...


class LLMProvider(Protocol):
    def respond(self, system_prompt: str, history: list[dict]) -> str: ...


class TTSProvider(Protocol):
    def synthesize(self, text: str) -> bytes: ...


class TelephonyProvider(Protocol):
    def answer(self, call_id: str) -> None: ...
    def play(self, call_id: str, audio: bytes) -> None: ...
    def hangup(self, call_id: str) -> None: ...


# --- Mock implementations (local, no external services) ---------------------

class MockSTT:
    def __init__(self, scripted_caller_turns: list[str]) -> None:
        self._turns = list(scripted_caller_turns)

    def transcribe(self, audio_chunk: bytes) -> str:
        return self._turns.pop(0) if self._turns else ""


class MockLLM:
    """Very small scripted 'agent' for a dental-clinic FAQ/booking demo."""

    def respond(self, system_prompt: str, history: list[dict]) -> str:
        last = history[-1]["text"].lower() if history else ""
        if "hour" in last or "open" in last:
            return "We're open Monday to Saturday, 9 AM to 6 PM."
        if "book" in last or "appointment" in last:
            return "Sure, I can help book an appointment. What day works for you?"
        if "bye" in last or "thanks" in last:
            return "Happy to help. Goodbye!"
        return "I can help with appointments and clinic questions. How can I help?"


class MockTTS:
    def synthesize(self, text: str) -> bytes:
        return text.encode("utf-8")  # stand-in for audio bytes


@dataclass
class MockTelephony:
    played: list[str] = field(default_factory=list)

    def answer(self, call_id: str) -> None: ...

    def play(self, call_id: str, audio: bytes) -> None:
        self.played.append(audio.decode("utf-8", errors="ignore"))

    def hangup(self, call_id: str) -> None: ...
