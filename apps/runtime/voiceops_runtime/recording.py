"""Best-effort local call recording (Track C) - OFF by default.

Enabled only when the worker env ``VOICEOPS_RECORDINGS_DIR`` is set. It captures
the CALLER's inbound microphone audio to a local WAV under that directory (no
LiveKit egress, no cloud object storage), so it works locally and is testable via
the browser Agents Playground. The control plane serves that file through its
signed-URL download endpoint (point VOICEOPS_RECORDINGS_DIR at the API's
``recordings_dir`` so both processes share the file on one machine).

Design constraints:
  * Best-effort: every failure is swallowed and simply yields no recording (the UI
    then shows "not available"). It must NEVER affect or break the live call.
  * OFF by default: when the env var is unset, no recorder is created and the
    existing call path is completely unchanged.

Limitation: this captures the caller's inbound audio only. A full caller+agent
audio mix requires LiveKit egress + object storage (production).
"""
from __future__ import annotations

import asyncio
import contextlib
import pathlib
import wave

from livekit import rtc

_SAMPLE_RATE = 16000
_CHANNELS = 1


class CallRecorder:
    """Capture a participant's microphone audio to a local 16-bit PCM WAV."""

    def __init__(self, out_path: pathlib.Path) -> None:
        self._out_path = out_path
        self._task: asyncio.Task | None = None
        self._wav: wave.Wave_write | None = None
        self._frames = 0

    def start(self, participant) -> None:
        """Launch capture as a fire-and-forget task. Never raises."""
        try:
            self._task = asyncio.create_task(self._run(participant))
        except Exception:  # noqa: BLE001 - recording must never break the call
            self._task = None

    async def _run(self, participant) -> None:
        stream = None
        try:
            self._out_path.parent.mkdir(parents=True, exist_ok=True)
            self._wav = wave.open(str(self._out_path), "wb")
            self._wav.setnchannels(_CHANNELS)
            self._wav.setsampwidth(2)  # int16 PCM
            self._wav.setframerate(_SAMPLE_RATE)
            stream = rtc.AudioStream.from_participant(
                participant=participant,
                track_source=rtc.TrackSource.SOURCE_MICROPHONE,
                sample_rate=_SAMPLE_RATE,
                num_channels=_CHANNELS,
            )
            async for event in stream:
                frame = getattr(event, "frame", None)
                if frame is not None and self._wav is not None:
                    self._wav.writeframes(bytes(frame.data))
                    self._frames += 1
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001 - best-effort; swallow everything
            pass
        finally:
            if stream is not None:
                with contextlib.suppress(Exception):
                    await stream.aclose()

    async def stop(self) -> bool:
        """Stop capture and finalize the WAV. Returns True if any audio was written."""
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(Exception, asyncio.CancelledError):
                await self._task
        if self._wav is not None:
            with contextlib.suppress(Exception):
                self._wav.close()
        return self._frames > 0
