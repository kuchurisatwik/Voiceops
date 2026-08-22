"""Streaming provider abstractions (STT / LLM / TTS / Telephony) + mocks.

The abstractions are the seam that keeps VoiceOps provider-agnostic (ADR-0002).
They are **streaming** (ADR-0006): incremental STT results, streamed LLM output,
and chunk-level TTS audio, so the runtime can begin speaking on the first safe
chunk and hit the TTFA < 800 ms target.

Production adapters (Sarvam STT, Sarvam Bulbul v3 TTS, Sarvam LLM, and a
telephony/SIP provider) implement these same Protocols and are selected by
configuration — no runtime logic changes. The mock implementations below are
local, deterministic, dependency-free, and used to prove the end-to-end path
before any real credentials exist.
"""
from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol


class Language(StrEnum):
    """Supported languages (ADR-0001). Code-switching reuses these tags per turn."""

    TELUGU = "te"
    HINDI = "hi"
    INDIAN_ENGLISH = "en-IN"


@dataclass(frozen=True)
class STTResult:
    """One incremental speech-to-text result.

    ``is_final`` marks the end of a caller turn; partial results stream before it
    so the orchestrator can react early. ``language`` is the detected/selected
    language for the segment (ADR-0001).
    """

    text: str
    is_final: bool
    language: str = Language.INDIAN_ENGLISH.value


@dataclass(frozen=True)
class TranscriptSegment:
    speaker: str  # "caller" | "agent"
    text: str
    language: str
    start_ms: int
    end_ms: int


# --- Streaming Protocols ----------------------------------------------------

class STTProvider(Protocol):
    def stream_transcribe(self, audio: Iterable[bytes]) -> Iterator[STTResult]:
        """Yield incremental results for a caller turn, ending with is_final=True."""
        ...


class LLMProvider(Protocol):
    def stream_respond(self, system_prompt: str, context: list[dict]) -> Iterator[str]:
        """Yield response text incrementally (sentence/chunk granularity)."""
        ...


class TTSProvider(Protocol):
    def stream_synthesize(self, text: str, *, voice: str, language: str) -> Iterator[bytes]:
        """Yield audio chunks for ``text`` in the given per-language voice."""
        ...


class TelephonyProvider(Protocol):
    def answer(self, call_id: str) -> None: ...
    def play(self, call_id: str, audio_chunks: Iterable[bytes]) -> None: ...
    def hangup(self, call_id: str) -> None: ...


# --- Mock implementations (local, deterministic, no external services) ------

class MockSTT:
    """Streams scripted caller turns as partial → final results.

    Each scripted turn is emitted as a couple of partials (word prefixes) then a
    final result, so the streaming shape is exercised without real audio.
    """

    def __init__(self, scripted_turns: list[tuple[str, str]]) -> None:
        # Each turn is (text, language_tag).
        self._turns = list(scripted_turns)

    def stream_transcribe(self, audio: Iterable[bytes]) -> Iterator[STTResult]:
        # ``audio`` is ignored by the mock; one call yields one turn.
        list(audio)  # drain the (mock) audio iterable
        if not self._turns:
            return
        text, language = self._turns.pop(0)
        words = text.split()
        # Emit growing partials, then the final.
        prefix: list[str] = []
        for w in words[:-1]:
            prefix.append(w)
            yield STTResult(text=" ".join(prefix), is_final=False, language=language)
        yield STTResult(text=text, is_final=True, language=language)

    def has_more(self) -> bool:
        return bool(self._turns)


class MockLLM:
    """Scripted, streaming 'agent' for a dental-clinic FAQ/booking demo.

    Streams its reply sentence by sentence and stays concise (1–2 sentences) to
    honour the response-length policy (ADR-0006 / prompt spec).
    """

    def _reply_for(self, last: str) -> str:
        low = last.lower()
        if "hour" in low or "open" in low or "unnara" in low or "khula" in low:
            return "We're open Monday to Saturday, 9 AM to 6 PM."
        if "book" in low or "appointment" in low or "karna" in low:
            return "Sure, I can book that. What day works for you?"
        if "bye" in low or "thanks" in low or "dhanyavaad" in low:
            return "Happy to help. Goodbye!"
        return "I can help with appointments and clinic questions. How can I help?"

    def stream_respond(self, system_prompt: str, context: list[dict]) -> Iterator[str]:
        last = context[-1]["text"] if context else ""
        reply = self._reply_for(last)
        # Stream sentence by sentence (keep the period).
        buf = ""
        for ch in reply:
            buf += ch
            if ch in ".!?":
                yield buf.strip()
                buf = ""
        if buf.strip():
            yield buf.strip()


class MockTTS:
    """Yields one audio 'chunk' per whitespace-delimited token (stand-in bytes)."""

    def stream_synthesize(self, text: str, *, voice: str, language: str) -> Iterator[bytes]:
        for token in text.split():
            yield token.encode("utf-8")


@dataclass
class MockTelephony:
    played: list[str] = field(default_factory=list)
    answered: bool = False
    hung_up: bool = False

    def answer(self, call_id: str) -> None:
        self.answered = True

    def play(self, call_id: str, audio_chunks: Iterable[bytes]) -> None:
        for chunk in audio_chunks:
            self.played.append(chunk.decode("utf-8", errors="ignore"))

    def hangup(self, call_id: str) -> None:
        self.hung_up = True
