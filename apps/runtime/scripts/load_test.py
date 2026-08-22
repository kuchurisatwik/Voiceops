r"""Drive concurrent mock calls through a running control plane (R4).

Runs the streaming CallSession with mock providers (no credentials) at each
concurrency level and prints a latency/throughput/failure report. Point it at a
running control plane.

Usage (from apps/runtime, control plane running + org/agent created):
    ..\api\.venv\Scripts\python.exe scripts\load_test.py --org <org> --agent <agent> \
        --control-plane http://localhost:8000 --secret <APP_INTERNAL_EVENT_SECRET>
"""
from __future__ import annotations

import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from voiceops_runtime.loadtest import run_load  # noqa: E402
from voiceops_runtime.providers import MockLLM, MockSTT, MockTelephony, MockTTS  # noqa: E402
from voiceops_runtime.publisher import EventPublisher  # noqa: E402
from voiceops_runtime.session import CallSession  # noqa: E402

_TURNS = [("what are your opening hours", "en-IN"), ("thanks bye", "en-IN")]


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--org", required=True)
    p.add_argument("--agent", required=True)
    p.add_argument("--control-plane", default="http://localhost:8000")
    p.add_argument("--secret", default="insecure-dev-event-secret-change-me")
    p.add_argument("--levels", default="1,5,10,25,50")
    p.add_argument("--calls-per-level", type=int, default=None)
    args = p.parse_args()

    def run_one(_i: int) -> None:
        CallSession(
            organization_id=args.org, agent_id=args.agent,
            from_number="+919000000001", to_number="+911140000000",
            stt=MockSTT(list(_TURNS)), llm=MockLLM(), tts=MockTTS(), telephony=MockTelephony(),
            publisher=EventPublisher(args.control_plane, args.secret),
        ).run()

    print(f"{'concurrency':>11}{'calls':>7}{'ok':>5}{'fail':>6}{'p50 ms':>9}{'p95 ms':>9}{'calls/s':>9}")
    print("-" * 56)
    for level in (int(x) for x in args.levels.split(",")):
        total = args.calls_per_level or level * 2
        r = run_load(run_one, concurrency=level, total=total)
        print(f"{r['concurrency']:>11}{r['total_calls']:>7}{r['succeeded']:>5}{r['failed']:>6}"
              f"{r['latency_ms_p50']:>9}{r['latency_ms_p95']:>9}{r['throughput_calls_per_sec']:>9}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
