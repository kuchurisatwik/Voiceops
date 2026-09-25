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
import uuid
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


# --- Pure helpers (unit-tested without network) -----------------------------

def build_multipart(fields: dict[str, str], *, file_field: str, filename: str,
                    file_bytes: bytes, file_content_type: str = "audio/wav") -> tuple[bytes, str]:
    """Build a multipart/form-data body. Returns (body, content_type_header).

    Pure and dependency-free so the request encoding is testable.
    """
    boundary = f"----voiceops{uuid.uuid4().hex}"
    crlf = b"\r\n"
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(f"--{boundary}".encode())
        parts.append(f'Content-Disposition: form-data; name="{name}"'.encode())
        parts.append(b"")
        parts.append(str(value).encode("utf-8"))
    parts.append(f"--{boundary}".encode())
    parts.append(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"'.encode()
    )
    parts.append(f"Content-Type: {file_content_type}".encode())
    parts.append(b"")
    body = crlf.join(parts) + crlf + file_bytes + crlf + f"--{boundary}--".encode() + crlf
    return body, f"multipart/form-data; boundary={boundary}"


def parse_sse_stream(lines: Iterable[str]) -> Iterator[str]:
    """Parse an OpenAI-style SSE chat stream into content deltas.

    Each event is a ``data: {json}`` line; ``data: [DONE]`` ends the stream.
    Non-content / keep-alive lines are ignored. Pure and testable.
    """
    for raw in lines:
        line = raw.strip()
        if not line or not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload == "[DONE]":
            break
        try:
            obj = json.loads(payload)
            delta = obj["choices"][0].get("delta", {})
            content = delta.get("content")
        except (ValueError, KeyError, IndexError):
            continue
        if content:
            yield content


class _SarvamBase:
    def __init__(self, *, api_key: str | None, base_url: str = "https://api.sarvam.ai") -> None:
        if not api_key:
            raise ProviderNotConfigured(
                "SARVAM_API_KEY is not set but a Sarvam provider was selected. "
                "Set the key or use the mock provider."
            )
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")

    def _auth_headers(self) -> dict[str, str]:
        return {"api-subscription-key": self._api_key}

    def _post_json(self, path: str, payload: dict) -> dict:
        """POST JSON and return the parsed JSON response. Overridable in tests."""
        data = json.dumps(payload).encode("utf-8")
        headers = {**self._auth_headers(), "Content-Type": "application/json"}
        req = urllib.request.Request(f"{self._base_url}{path}", data=data, method="POST", headers=headers)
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
                "target_language_code": _bcp47(language),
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
        """POST audio (multipart/form-data) to /speech-to-text; return parsed JSON.

        Overridable in tests. Sends the audio as a WAV file part plus the model
        field. Sarvam returns {transcript, language_code, request_id}.
        """
        body, content_type = build_multipart(
            {"model": self._model},
            file_field="file",
            filename="audio.wav",
            file_bytes=audio_bytes,
            file_content_type="audio/wav",
        )
        headers = {**self._auth_headers(), "Content-Type": content_type}
        req = urllib.request.Request(
            f"{self._base_url}/speech-to-text", data=body, method="POST", headers=headers
        )
        # Trusted provider URL from config (https); body is our own audio upload.
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310  # nosec B310
            return json.loads(resp.read().decode("utf-8"))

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
                 model: str = "sarvam-105b-conversations") -> None:
        super().__init__(api_key=api_key, base_url=base_url)
        self._model = model

    def _chat(self, messages: list[dict]) -> Iterator[str]:
        """POST /v1/chat/completions (stream=true); yield content deltas.

        Overridable in tests. Opens the streaming connection and delegates SSE
        parsing to ``parse_sse_stream`` (pure + tested).
        """
        payload = {"model": self._model, "messages": messages, "stream": True, "max_tokens": 256}
        data = json.dumps(payload).encode("utf-8")
        headers = {**self._auth_headers(), "Content-Type": "application/json", "Accept": "text/event-stream"}
        req = urllib.request.Request(
            f"{self._base_url}/v1/chat/completions", data=data, method="POST", headers=headers
        )
        # Trusted provider URL from config (https); body is our own JSON.
        with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310  # nosec B310
            lines = (raw.decode("utf-8", errors="ignore") for raw in resp)
            yield from parse_sse_stream(lines)

    def stream_respond(self, system_prompt: str, context: list[dict]) -> Iterator[str]:
        messages = [{"role": "system", "content": system_prompt}]
        for turn in context:
            role = "user" if turn.get("role") == "caller" else "assistant"
            messages.append({"role": role, "content": turn.get("text", "")})
        yield from self._chat(messages)
