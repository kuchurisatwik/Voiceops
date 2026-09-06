"""Build a caller WAV for scripts/latency_probe.py from a list of spoken lines.

Each line is synthesised with Sarvam TTS (a voice different from the agent's), the clips are
joined with a fixed silence gap so the probe can segment them, and the result is written as
16-bit mono PCM. Example (a booking scenario the deterministic engine should finish without
calling the model):

    .venv/Scripts/python.exe scripts/make_probe_wav.py booking.wav --gap 9 \
        "I want to book a root canal tomorrow at 4 pm" "My name is Ravi Kumar" \
        "nine eight four eight zero one two three four five" "yes that is correct" "no that is all thank you"

A ``--pause`` value inserts that much silence in the middle of every line, which is how the
false-interruption rate is measured (the agent must not answer during the pause).
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import pathlib
import sys
import urllib.request
import wave

import numpy as np
from dotenv import load_dotenv

load_dotenv(pathlib.Path(__file__).resolve().parents[1] / ".env")
SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"


def synthesize(text: str, language: str, speaker: str, sample_rate: int) -> np.ndarray:
    body = json.dumps({"text": text, "target_language_code": language, "speaker": speaker, "model": "bulbul:v3",
                       "speech_sample_rate": sample_rate, "output_audio_codec": "wav", "pace": 1.0}).encode()
    req = urllib.request.Request(SARVAM_TTS_URL, data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "api-subscription-key": os.environ["SARVAM_API_KEY"]})
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - fixed provider URL
        data = json.load(resp)
    with wave.open(io.BytesIO(base64.b64decode(data["audios"][0])), "rb") as w:
        assert w.getnchannels() == 1 and w.getsampwidth() == 2 and w.getframerate() == sample_rate
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("lines", nargs="+")
    ap.add_argument("--gap", type=float, default=9.0, help="seconds of silence between lines")
    ap.add_argument("--lead", type=float, default=1.0, help="seconds of silence before the first line")
    ap.add_argument("--pause", type=float, default=0.0, help="silence inserted mid-line (false-interruption test)")
    ap.add_argument("--language", default="en-IN")
    ap.add_argument("--speaker", default="aditya", help="a bulbul:v3 voice unlike the agent's")
    ap.add_argument("--rate", type=int, default=16000)
    args = ap.parse_args()

    sr = args.rate
    parts = [np.zeros(int(sr * args.lead), dtype=np.int16)]
    for line in args.lines:
        clip = synthesize(line, args.language, args.speaker, sr)
        if args.pause > 0:
            mid = len(clip) // 2
            clip = np.concatenate([clip[:mid], np.zeros(int(sr * args.pause), dtype=np.int16), clip[mid:]])
        parts.append(clip)
        parts.append(np.zeros(int(sr * args.gap), dtype=np.int16))
        print(f"  {len(clip) / sr:5.1f}s  {line}")
    pcm = np.concatenate(parts)
    with wave.open(args.out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    print(f"wrote {args.out}: {len(pcm) / sr:.1f}s @ {sr} Hz, {len(args.lines)} lines")
    return 0


if __name__ == "__main__":
    sys.exit(main())
