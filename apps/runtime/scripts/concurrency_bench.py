r"""What happens to a call when the worker is already busy with others.

Single-call latency is the number everyone quotes and the number nobody experiences: a receptionist
that is fast alone and falls apart at three simultaneous callers is not fast. This runs N real calls
at once against one worker and reports what each caller would have felt.

Measured per concurrency level:

  answer wait   how long a caller sits in silence before the agent says anything - where a cold
                job process shows up, since the worker keeps only num_idle_processes warm
  reply p50/p90 caller-perceived latency across every turn of every concurrent call
  eou p50       worker-side end of utterance, for comparison with the single-call baseline
  VAD lag       Silero "inference is slower than realtime" events during the window, which is how
                CPU contention announces itself
  cut off       false interruptions; a worker under load can also mis-detect turns

Usage (from apps/runtime, control plane and worker running):

    .venv/Scripts/python.exe scripts/concurrency_bench.py --wav <questions.wav> --levels 1,2,3

Demos are created up front, one per call, each from its own client IP - the control plane rate
limits demo creation per IP, and concurrent probes would otherwise collide on it.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
import time
import urllib.request

RUNTIME = pathlib.Path(__file__).resolve().parents[1]
ROOT = RUNTIME.parents[1]
LOG = RUNTIME / "logs" / "worker.log"
PY = RUNTIME / ".venv" / "Scripts" / "python.exe"
DB = ROOT / "apps" / "api" / "voiceops_dev.db"

INFO = ("We are a dental clinic on Kondapur Main Road, Hyderabad, open 10 AM to 8 PM Monday to "
        "Saturday. A consultation costs 400 rupees and a cleaning costs 1200 rupees.")


def _pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * q))]


def make_demo(api: str, ip: str, name: str) -> str | None:
    body = json.dumps({"business_name": name, "business_information": INFO,
                       "language": "en-IN"}).encode()
    req = urllib.request.Request(f"{api}/v1/demos", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "X-Forwarded-For": ip})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.load(r)["demo_session_id"]
    except Exception as err:  # noqa: BLE001 - a rate limit or a provisioning failure both just skip
        print(f"    demo for {name} failed: {str(err)[:120]}")
        return None


def vad_lag_events(since_byte: int) -> tuple[int, float]:
    """(count, worst delay) of Silero falling behind realtime since a point in the log."""
    if not LOG.exists():
        return 0, 0.0
    text = LOG.read_bytes()[since_byte:].decode("utf-8", "replace")
    delays = [float(m) for m in re.findall(r'slower than realtime.*?"delay": ([0-9.]+)', text)]
    return len(delays), max(delays) if delays else 0.0


def eou_for(session_id: str) -> list[int]:
    import sqlite3

    db = sqlite3.connect(str(DB))
    try:
        rows = db.execute(
            "SELECT e.payload_json FROM call_events e JOIN calls c ON c.id = e.call_id "
            "WHERE c.id LIKE ? AND e.event_type = 'turn.metrics'", (f"%{session_id}%",)).fetchall()
    finally:
        db.close()
    out = []
    for (raw,) in rows:
        p = json.loads(raw)
        if p.get("kind") == "eou" and p.get("end_of_utterance_delay_ms"):
            out.append(int(p["end_of_utterance_delay_ms"]))
    return out


def run_level(n: int, wav: str, api: str, tmp: pathlib.Path) -> dict | None:
    print(f"\n=== {n} concurrent call{'s' if n > 1 else ''} ===")
    sessions = []
    for i in range(n):
        sid = make_demo(api, f"198.51.100.{10 + i}", f"Load Test {n}-{i}")
        if sid:
            sessions.append(sid)
    if len(sessions) < n:
        print(f"    only {len(sessions)}/{n} demos available; skipping this level")
        return None

    mark = LOG.stat().st_size if LOG.exists() else 0
    procs = []
    for i, sid in enumerate(sessions):
        out = tmp / f"c{n}-{i}.json"
        out.unlink(missing_ok=True)
        procs.append((out, subprocess.Popen(
            [str(PY), "scripts/latency_probe.py", "--wav", wav, "--api", api,
             "--demo-session", sid, "--json", str(out)],
            cwd=str(RUNTIME), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)))
    started = time.monotonic()
    for _, proc in procs:
        proc.wait()
    wall = time.monotonic() - started

    waits, replies, eou = [], [], []
    asked = cut = answered = 0
    for out, _ in procs:
        if not out.exists():
            continue
        answered += 1
        j = json.loads(out.read_text(encoding="utf-8"))
        if j.get("answer_wait_s") is not None:
            waits.append(j["answer_wait_s"])
        replies += [r["response_latency_ms"] for r in j["results"]
                    if r.get("response_latency_ms") is not None]
        asked += len(j["results"])
        cut += sum(1 for r in j["results"] if r.get("false_interruption"))
        eou += eou_for(j["demo_session_id"])
    lag_n, lag_worst = vad_lag_events(mark)
    print(f"    {answered}/{n} calls completed in {wall:.0f}s")
    return {"n": n, "completed": answered, "waits": waits, "replies": replies, "eou": eou,
            "asked": asked, "cut": cut, "lag_n": lag_n, "lag_worst": lag_worst}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wav", required=True)
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--levels", default="1,2,3", help="concurrent calls per level")
    ap.add_argument("--tmp", default="")
    args = ap.parse_args()

    tmp = pathlib.Path(args.tmp) if args.tmp else RUNTIME / ".bench"
    tmp.mkdir(parents=True, exist_ok=True)
    rows = [r for r in (run_level(int(x), args.wav, args.api, tmp)
                        for x in args.levels.split(",") if x.strip()) if r]

    print("\n" + "=" * 86)
    print(f"{'calls':>6} {'done':>6} {'answer wait':>13} {'reply p50':>11} {'reply p90':>11} "
          f"{'eou p50':>9} {'VAD lag':>9} {'cut off':>9}")
    print("-" * 86)
    for r in rows:
        g = lambda xs, q, unit="": ("-" if _pct(xs, q) is None else f"{_pct(xs, q):.0f}{unit}")  # noqa: E731
        lag = f"{r['lag_n']}" + (f"/{r['lag_worst']:.1f}s" if r["lag_n"] else "")
        print(f"{r['n']:>6} {r['completed']:>6} {g(r['waits'], 0.5, 's'):>13} "
              f"{g(r['replies'], 0.5):>11} {g(r['replies'], 0.9):>11} {g(r['eou'], 0.5):>9} "
              f"{lag:>9} {str(r['cut']) + '/' + str(r['asked']):>9}")
    print("=" * 86)
    print("answer wait = silence before the agent's first word. VAD lag = Silero behind realtime")
    print("(count / worst), which is how CPU contention shows up.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
