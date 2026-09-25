"""Pre-synthesised speech for lines the receptionist says on every call.

The opening disclosure and the short acknowledgements are constant per (text, language, voice),
so they are synthesised once through Sarvam's REST endpoint, kept on disk as WAV, and played
straight into the room. That removes the synthesis first-byte (0.3-1.1 s measured, 3.7 s worst)
from the very first thing the caller hears.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import pathlib
import urllib.request
import wave
from collections.abc import AsyncIterator

SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"
DEFAULT_CACHE_DIR = pathlib.Path(__file__).resolve().parent.parent / ".cache" / "tts"
FRAME_MS = 20


DEFAULT_PACE = 1.0
DEFAULT_TEMPERATURE = 0.7
DEFAULT_PITCH = 0.0


def cache_key(text: str, language: str, speaker: str, model: str = "bulbul:v3", *,
              pace: float = DEFAULT_PACE, temperature: float = DEFAULT_TEMPERATURE,
              pitch: float = DEFAULT_PITCH) -> str:
    """Identify cached audio by everything that changes how it sounds.

    Delivery belongs in the key: two agents can share a greeting, a language and a voice and still
    be configured to speak at different speeds, and keying without it hands the second agent the
    first one's recording.
    """
    raw = json.dumps([text.strip(), language, speaker, model, round(pace, 3),
                      round(temperature, 3), round(pitch, 3)], ensure_ascii=False).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()


class SpeechCache:
    """Disk + memory cache of synthesised PCM (16-bit mono) keyed by text, language and voice."""

    def __init__(self, api_key: str | None, cache_dir: pathlib.Path | None = None, model: str = "bulbul:v3") -> None:
        self._api_key = api_key
        self._dir = cache_dir or DEFAULT_CACHE_DIR
        self._model = model
        self._mem: dict[str, tuple[int, bytes]] = {}
        self.hits = 0
        self.misses = 0

    def _path(self, key: str) -> pathlib.Path:
        return self._dir / f"{key}.wav"

    def get(self, text: str, language: str, speaker: str, *, pace: float = DEFAULT_PACE,
            temperature: float = DEFAULT_TEMPERATURE, pitch: float = DEFAULT_PITCH,
            ) -> tuple[int, bytes] | None:
        """(sample_rate, pcm16 bytes) if cached, else None. Never synthesises."""
        key = cache_key(text, language, speaker, self._model, pace=pace, temperature=temperature,
                        pitch=pitch)
        if key in self._mem:
            self.hits += 1
            return self._mem[key]
        path = self._path(key)
        if path.exists():
            try:
                with wave.open(str(path), "rb") as w:
                    sr, pcm = w.getframerate(), w.readframes(w.getnframes())
                self._mem[key] = (sr, pcm)
                self.hits += 1
                return self._mem[key]
            except (wave.Error, OSError):
                pass
        self.misses += 1
        return None

    def synthesize(self, text: str, language: str, speaker: str, sample_rate: int = 22050,
                   timeout: float = 20.0, *, pace: float = DEFAULT_PACE,
                   temperature: float = DEFAULT_TEMPERATURE, pitch: float = DEFAULT_PITCH,
                   ) -> tuple[int, bytes] | None:
        """Blocking REST synthesis; stores the result. Returns None (and logs nothing) on failure."""
        if not self._api_key:
            return None
        # pace and pitch are documented on this endpoint; temperature is not, and sending an
        # unknown field would fail the request and cost every call its cached opening. It still
        # belongs in the key above, so a differently-configured agent never inherits this audio.
        body = json.dumps({"text": text, "target_language_code": language, "speaker": speaker, "model": self._model,
                           "speech_sample_rate": sample_rate, "output_audio_codec": "wav",
                           "pace": pace, "pitch": pitch}).encode("utf-8")
        headers = {"Content-Type": "application/json", "api-subscription-key": self._api_key}
        req = urllib.request.Request(SARVAM_TTS_URL, data=body, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed provider URL
                data = json.load(resp)
            raw = base64.b64decode(data["audios"][0])
            with wave.open(io.BytesIO(raw), "rb") as w:
                sr, pcm = w.getframerate(), w.readframes(w.getnframes())
                channels, width = w.getnchannels(), w.getsampwidth()
        except Exception:  # noqa: BLE001 - the caller falls back to live synthesis
            return None
        if channels != 1 or width != 2:
            return None
        key = cache_key(text, language, speaker, self._model, pace=pace, temperature=temperature,
                        pitch=pitch)
        self._mem[key] = (sr, pcm)
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            with wave.open(str(self._path(key)), "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(sr)
                out.writeframes(pcm)
        except OSError:
            pass
        return sr, pcm

    def seen_before(self, text: str, language: str, speaker: str, *, pace: float = DEFAULT_PACE,
                    temperature: float = DEFAULT_TEMPERATURE, pitch: float = DEFAULT_PITCH) -> bool:
        """True from a line's second sighting on; the first sighting leaves an empty marker.

        Every new engine line used to be synthesised a second time (over REST) just to store it, and
        lines that only ever fit one caller - their number read back - were kept on disk. A stock
        phrase is stored from its second use in any call; a one-caller line never is. The marker's
        name is the line's hash, so it holds nothing of what was said.
        """
        key = cache_key(text, language, speaker, self._model, pace=pace, temperature=temperature, pitch=pitch)
        marker = self._dir / f"{key}.seen"
        if marker.exists():
            return True
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            marker.touch()
        except OSError:
            pass
        return False

    def get_or_synthesize(self, text: str, language: str, speaker: str, *, pace: float = DEFAULT_PACE,
                          temperature: float = DEFAULT_TEMPERATURE, pitch: float = DEFAULT_PITCH,
                          ) -> tuple[int, bytes] | None:
        delivery = {"pace": pace, "temperature": temperature, "pitch": pitch}
        return self.get(text, language, speaker, **delivery) or \
            self.synthesize(text, language, speaker, **delivery)


# Frames handed over between two yields of the event loop (5 x 20 ms = 100 ms of audio).
YIELD_EVERY_FRAMES = 5


async def frames_from_pcm(sample_rate: int, pcm: bytes) -> AsyncIterator:
    """Yield 20 ms LiveKit audio frames from raw PCM16 mono (import of livekit deferred for tests).

    The loop gets control back every 100 ms of audio. Handing LiveKit a whole recorded line in one
    step made its transcript synchronizer analyse the line's speaking rate in one run (about 15 ms of
    CPU per second of audio) right after the first frame reached the room's 200 ms audio queue: the
    caller heard the first syllable, a 150-300 ms hole, then the rest - on nearly every greeting.
    """
    import asyncio

    from livekit import rtc

    hop = sample_rate * FRAME_MS // 1000
    step = hop * 2
    for n, i in enumerate(range(0, len(pcm) - step + 1, step), start=1):
        yield rtc.AudioFrame(pcm[i:i + step], sample_rate, 1, hop)
        if n % YIELD_EVERY_FRAMES == 0:
            await asyncio.sleep(0)
    await asyncio.sleep(0)
    tail = len(pcm) % step
    if tail >= 2:
        chunk = pcm[len(pcm) - tail:]
        chunk = chunk + b"\x00" * (step - len(chunk))
        yield rtc.AudioFrame(chunk, sample_rate, 1, hop)


def opening_lines_to_prewarm(openings: dict[str, str], speakers: list[str]) -> list[tuple[str, str, str]]:
    """(text, language, speaker) combinations worth synthesising before any call arrives."""
    return [(text, lang, spk) for lang, text in openings.items() for spk in speakers]


def cache_dir_from_env() -> pathlib.Path:
    return pathlib.Path(os.environ.get("VOICEOPS_TTS_CACHE_DIR", str(DEFAULT_CACHE_DIR)))
