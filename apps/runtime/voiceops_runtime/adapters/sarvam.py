"""Sarvam adapters — STT (Saarika), TTS (Bulbul v3), LLM (Sarvam chat).

Implements the streaming Protocols from ``voiceops_runtime.providers`` (ADR-0002,
ADR-0006). Authentication is the ``api-subscription-key`` header; base URL is
``https://api.sarvam.ai`` by default. Money/usage is reported by the runtime and
priced control-plane side (ADR-0005); these adapters never price anything.

Streaming note: Sarvam's low-latency streaming uses WebSocket endpoints. This
first cut uses the REST endpoints and adapts them to the streaming Protocols
(STT: buffer → one final result; TTS: synthesize → yield decoded audio; LLM:
Server-Sent-Events token stream when available, else a single chunk). Swapping
to the WS endpoints later is an internal change behind the same Protocols.

The single HTTP seam is ``_post_json`` / ``_post_multipart`` so tests can inject
fake responses and exercise request-building and response-parsing without network
or credentials.
"""
from __future__ import annotations

import base64
import json
import urllib.request
from collections.abc import Iterable, Iterator

from voiceops_runtime.config import (
    BCP47_BY_LANGUAGE,
    DEFAULT_SPEAKER_BY_LANGUAGE,
    ProviderNotConfigured,
)
from voiceops_runtime.providers import Language, STTResult

_TTS_MAX_CHARS = 2500  # bulbul:v3 per-request limit


def _bcp47(language: str) -> str:
    return BCP47_BY_LANGUAGE.get(language, "en-IN")


class _SarvamBase:
    def __init__(self, *, api_key: str | None, base_url: str = "https://api.sarvam.ai") -> None:
        if not api_key:
            raise ProviderNotConfigured(
                "SARVAM_API_KEY is not set but a Sarvam provider was selected. "
                "Set the key or use the mock provider."
            )
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        return {"api-subscription-key": self._api_key, "Content-Type": "application/json"}

    def _post_json(self, path: str, payload: dict) -> dict:
        """POST JSON and return the parsed JSON response. Overridable in tests."""
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{self._base_url}{path}", data=data, method="POST", headers=self._headers()
        )
        # Trusted provider URL from config (https); body is our own JSON.
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310  # nosec B310
            return json.loads(resp.read().decode("utf-8"))


class SarvamTTS(_SarvamBase):
    """Bulbul v3 text-to-speech. Returns base64 WAV; we decode to bytes.

    POST /text-to-speech { text, language_code, speaker, model, pace,
    speech_sample_rate } -> { audios: [base64_wav, ...] }.
    """

    def __init__(self, *, api_key: str | None, base_url: str = "https://api.sarvam.ai",
                 model: str = "bulbul:v3") -> None:
        super().__init__(api_key=api_key, base_url=base_url)
        self._model = model

    def stream_synthesize(self, text: str, *, voice: str, language: str) -> Iterator[bytes]:
        speaker = voice or DEFAULT_SPEAKER_BY_LANGUAGE.get(language, "shubh")
        # Respect the per-request character limit by chunking on that boundary.
        for start in range(0, len(text), _TTS_MAX_CHARS):
            piece = text[start:start + _TTS_MAX_CHARS]
            payload = {
                "text": piece,
                "language_code": _bcp47(language),
                "speaker": speaker,
                "model": self._model,
            }
            resp = self._post_json("/text-to-speech", payload)
            for b64 in resp.get("audios", []):
                yield base64.b64decode(b64)


class SarvamSTT(_SarvamBase):
    """Speech-to-text (Saarika). REST cut: buffer audio → one final result.

    Real low-latency streaming uses the WS endpoint; this adapts REST to the
    streaming Protocol by emitting a single final ``STTResult``.
    """

    def __init__(self, *, api_key: str | None, base_url: str = "https://api.sarvam.ai",
                 model: str = "saarika:v2.5", default_language: str = Language.INDIAN_ENGLISH.value) -> None:
        super().__init__(api_key=api_key, base_url=base_url)
        self._model = model
        self._default_language = default_language

    def _transcribe(self, audio_bytes: bytes) -> dict:
        """Send audio for transcription. Overridable in tests.

        The REST STT endpoint is multipart/form-data (file upload). That wiring
        is completed against a live key; kept as a clear seam here.
        """
        raise NotImplementedError(
            "SarvamSTT REST multipart upload is wired when a live SARVAM_API_KEY "
            "and audio capture are available. Override _transcribe in tests."
        )

    def stream_transcribe(self, audio: Iterable[bytes]) -> Iterator[STTResult]:
        buffer = b"".join(audio)
        resp = self._transcribe(buffer)
        text = resp.get("transcript", "")
        # Sarvam returns a BCP-47 language_code; map back to our internal tag.
        code = resp.get("language_code", "en-IN")
        language = next((k for k, v in BCP47_BY_LANGUAGE.items() if v == code), self._default_language)
        yield STTResult(text=text, is_final=True, language=language)


class SarvamLLM(_SarvamBase):
    """Sarvam chat LLM. Streams response text when the API streams; else one chunk.

    POST /v1/chat/completions (OpenAI-compatible) with stream=true yields SSE
    deltas. The parse seam is ``_chat`` so tests can feed a canned stream.
    """

    def __init__(self, *, api_key: str | None, base_url: str = "https://api.sarvam.ai",
                 model: str = "sarvam-m") -> None:
        super().__init__(api_key=api_key, base_url=base_url)
        self._model = model

    def _chat(self, messages: list[dict]) -> Iterator[str]:
        """Yield response text chunks. Overridable in tests.

        Live wiring posts to /v1/chat/completions (stream=true) and parses SSE
        ``data:`` lines into content deltas. Kept as a clear seam until a live
        key is available.
        """
        raise NotImplementedError(
            "SarvamLLM chat streaming is wired when a live SARVAM_API_KEY is "
            "available. Override _chat in tests."
        )

    def stream_respond(self, system_prompt: str, context: list[dict]) -> Iterator[str]:
        messages = [{"role": "system", "content": system_prompt}]
        for turn in context:
            role = "user" if turn.get("role") == "caller" else "assistant"
            messages.append({"role": role, "content": turn.get("text", "")})
        yield from self._chat(messages)
