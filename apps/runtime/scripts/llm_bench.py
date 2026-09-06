r"""Benchmark Sarvam chat models the way the voice worker uses them (streaming, short answers).

Reports time-to-first-token and tokens/second per model for a receptionist-style prompt,
so the model choice in the worker is made on measured numbers. Reads SARVAM_API_KEY
from apps/runtime/.env (never printed).

    .venv\Scripts\python.exe scripts\llm_bench.py
    .venv\Scripts\python.exe scripts\llm_bench.py --models sarvam-m,sarvam-105b-conversations --runs 3
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time
import urllib.request

from dotenv import load_dotenv

load_dotenv(pathlib.Path(__file__).resolve().parents[1] / ".env")

BASE = os.environ.get("SARVAM_LLM_BASE_URL", "https://api.sarvam.ai/v1")
SYSTEM = (
    "You are the warm, efficient AI voice receptionist for Sunrise Dental Clinic. Reply in 1-2 short, "
    "natural sentences. Approved knowledge: Sunrise Dental Clinic is open Monday to Saturday from 10 AM "
    "to 7 PM and closed on Sundays. A consultation costs 400 rupees and teeth cleaning costs 1200 rupees."
)
QUESTIONS = ["What are your opening hours?", "How much does a consultation cost?"]


def stream_once(model: str, question: str, key: str) -> dict:
    body = json.dumps({
        "model": model, "stream": True, "max_tokens": 80,
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}],
    }).encode()
    req = urllib.request.Request(
        BASE.rstrip("/") + "/chat/completions", data=body, method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    t0 = time.perf_counter()
    first = None
    tokens = 0
    text = []
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - fixed provider URL
        for raw in resp:
            line = raw.decode("utf-8", "ignore").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                delta = json.loads(payload)["choices"][0]["delta"].get("content") or ""
            except (ValueError, KeyError, IndexError):
                continue
            if not delta:
                continue
            if first is None:
                first = time.perf_counter()
            tokens += 1
            text.append(delta)
    end = time.perf_counter()
    gen = max(1e-6, end - (first or end))
    return {
        "ttft_ms": None if first is None else int((first - t0) * 1000),
        "total_ms": int((end - t0) * 1000),
        "chunks": tokens,
        "chunks_per_s": round(tokens / gen, 1) if first else None,
        "answer": "".join(text).strip()[:120],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="sarvam-105b-conversations,sarvam-m,sarvam-30b")
    ap.add_argument("--runs", type=int, default=2)
    args = ap.parse_args()
    key = os.environ.get("SARVAM_API_KEY", "")
    if not key:
        print("SARVAM_API_KEY not set")
        return 2
    for model in args.models.split(","):
        model = model.strip()
        rows = []
        for i in range(args.runs):
            q = QUESTIONS[i % len(QUESTIONS)]
            try:
                rows.append(stream_once(model, q, key))
            except Exception as err:  # noqa: BLE001 - report and continue with the next model
                rows.append({"error": f"{type(err).__name__}: {str(err)[:120]}"})
        print(f"\n== {model}")
        for r in rows:
            if "error" in r:
                print("   ", r["error"])
            else:
                print(f"   ttft={r['ttft_ms']} ms  total={r['total_ms']} ms  chunks={r['chunks']} "
                      f"({r['chunks_per_s']} chunks/s)  -> {r['answer']!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
