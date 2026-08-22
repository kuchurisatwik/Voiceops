r"""Live Sarvam smoke test — proves the real STT/TTS/LLM path with your key.

It does NOT need a phone number. With a valid SARVAM_API_KEY it will:
  1. TTS  : synthesize a Hindi + English line via Bulbul v3 → writes a .wav file
  2. LLM  : stream one short chat reply from the Sarvam chat model
  3. STT  : (optional) transcribe a .wav you pass with --wav

Config is read from the environment. It also loads apps/runtime/.env if present
(simple KEY=VALUE lines) so you can paste your key there. If no key is set, the
script prints how to set one and exits without failing.

Usage (from apps/runtime):
    ..\api\.venv\Scripts\python.exe scripts\sarvam_smoke.py
    ..\api\.venv\Scripts\python.exe scripts\sarvam_smoke.py --wav sample.wav
"""
from __future__ import annotations

import argparse
import os
import pathlib
import sys

# Make the package importable when run directly from apps/runtime.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


def _load_dotenv(path: pathlib.Path) -> None:
    """Minimal .env loader (stdlib only): KEY=VALUE lines into os.environ."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--wav", help="optional path to a .wav file to transcribe")
    parser.add_argument("--out", default="sarvam_smoke_out.wav", help="TTS output wav path")
    parser.add_argument("--language", default="hi", choices=["te", "hi", "en-IN"])
    args = parser.parse_args()

    _load_dotenv(pathlib.Path(__file__).resolve().parents[1] / ".env")

    from voiceops_runtime.adapters.sarvam import SarvamLLM, SarvamSTT, SarvamTTS
    from voiceops_runtime.config import ProviderNotConfigured, RuntimeConfig

    cfg = RuntimeConfig.from_env()
    if not cfg.sarvam_api_key or cfg.sarvam_api_key.startswith("paste-"):
        print(
            "No SARVAM_API_KEY set.\n"
            "  1. Copy apps/runtime/.env.example to apps/runtime/.env\n"
            "  2. Paste your key into the SARVAM_API_KEY line\n"
            "  3. Re-run this script.\n"
            "(Get a key at https://dashboard.sarvam.ai — API Keys.)"
        )
        return 0

    print(f"Using Sarvam base={cfg.sarvam_base_url} tts={cfg.sarvam_tts_model} llm={cfg.sarvam_llm_model}")

    # 1) TTS → wav
    try:
        tts = SarvamTTS(api_key=cfg.sarvam_api_key, base_url=cfg.sarvam_base_url, model=cfg.sarvam_tts_model)
        text = {"hi": "Namaste, main clinic ka AI assistant hoon.",
                "te": "Namaskaram, nenu clinic AI assistant ni.",
                "en-IN": "Hi, I'm the clinic's AI assistant."}[args.language]
        audio = b"".join(tts.stream_synthesize(text, voice="shubh", language=args.language))
        pathlib.Path(args.out).write_bytes(audio)
        print(f"TTS OK: wrote {len(audio)} bytes to {args.out}")
    except ProviderNotConfigured as e:
        print(f"TTS not configured: {e}")
    except Exception as e:  # noqa: BLE001 - smoke test surfaces any live error
        print(f"TTS FAILED (check model/endpoint names in .env): {e!r}")

    # 2) LLM streamed reply
    try:
        llm = SarvamLLM(api_key=cfg.sarvam_api_key, base_url=cfg.sarvam_base_url, model=cfg.sarvam_llm_model)
        chunks = list(llm.stream_respond(
            "You are a concise clinic assistant. Reply in one short sentence.",
            [{"role": "caller", "text": "What are your opening hours?"}],
        ))
        print("LLM OK:", "".join(chunks) or "(empty response)")
    except Exception as e:  # noqa: BLE001
        print(f"LLM FAILED (confirm chat endpoint/model name): {e!r}")

    # 3) Optional STT
    if args.wav:
        try:
            stt = SarvamSTT(api_key=cfg.sarvam_api_key, base_url=cfg.sarvam_base_url, model=cfg.sarvam_stt_model)
            results = list(stt.stream_transcribe([pathlib.Path(args.wav).read_bytes()]))
            print("STT OK:", results[-1].text if results else "(no transcript)")
        except Exception as e:  # noqa: BLE001
            print(f"STT FAILED (confirm STT endpoint/model name): {e!r}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
