r"""Two-sided benchmark for end-of-turn tuning.

Endpointing is a trade, not a dial: every millisecond shaved off the wait before the agent answers
is a millisecond less tolerance for a caller who pauses mid-sentence. A benchmark that reports only
latency will happily recommend a setting that talks over people, so this measures both sides of the
trade for each candidate and refuses to summarise them separately.

For every candidate delay it restarts the worker with that setting and runs two calls:

  fluent   questions asked straight through   -> how fast the agent answers
  halting  the same questions with a mid-sentence pause injected -> whether it cuts the caller off

Reported per candidate: end-of-utterance p50/p90/p95 (worker-side), caller-perceived latency
p50/p90, and the false-interruption rate on the halting call. A candidate is only an improvement
if it is faster AND cuts no one off.

It sweeps any worker environment knob, because the thing that gates end of turn is not always the
one you expect - the endpointing delay stopped being the binding constraint below 0.25 s and the
VAD's own silence requirement took over.

Usage (from apps/runtime, control plane running):

    .venv/Scripts/python.exe scripts/endpointing_bench.py --wav <fluent.wav> --delays 0.4,0.3,0.25
    .venv/Scripts/python.exe scripts/endpointing_bench.py --wav <fluent.wav> \
        --knob VOICEOPS_VAD_MIN_SILENCE --values 0.3,0.2 --repeat 2

The worker is restarted between candidates and left running on the FIRST value listed, so a bad
candidate is never left in place.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
import time

RUNTIME = pathlib.Path(__file__).resolve().parents[1]
ROOT = RUNTIME.parents[1]
PIDFILE = ROOT / ".run" / "worker.pid"
LOG = RUNTIME / "logs" / "worker.log"
PY = RUNTIME / ".venv" / "Scripts" / "python.exe"
DB = ROOT / "apps" / "api" / "voiceops_dev.db"


def _pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * q))]


def stop_worker() -> None:
    if not PIDFILE.exists():
        return
    pid = PIDFILE.read_text(encoding="utf-8").strip()
    if pid:
        # /T because the supervisor owns the worker; killing only the parent orphans the child,
        # which then keeps the LiveKit registration and answers calls with the old setting.
        subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], capture_output=True, check=False)
    PIDFILE.unlink(missing_ok=True)
    time.sleep(2)


def start_worker(knob: str, value: str, timeout_s: float = 60.0) -> bool:
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env[knob] = value
    mark = LOG.stat().st_size if LOG.exists() else 0
    proc = subprocess.Popen([str(PY), "scripts/run_worker.py", "dev"], cwd=str(RUNTIME), env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    PIDFILE.parent.mkdir(parents=True, exist_ok=True)
    PIDFILE.write_text(str(proc.pid), encoding="utf-8")
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        time.sleep(1)
        if LOG.exists() and "registered worker" in LOG.read_bytes()[mark:].decode("utf-8", "replace"):
            return True
        if proc.poll() is not None:
            return False
    return False


def run_probe(wav: str, api: str, pause_ms: int, out_json: pathlib.Path) -> dict | None:
    cmd = [str(PY), "scripts/latency_probe.py", "--wav", wav, "--api", api, "--json", str(out_json)]
    if pause_ms:
        cmd += ["--inject-pause-ms", str(pause_ms)]
    res = subprocess.run(cmd, cwd=str(RUNTIME), capture_output=True, text=True,
                         env=dict(os.environ, PYTHONIOENCODING="utf-8"), check=False)
    if res.returncode != 0 or not out_json.exists():
        print("    probe failed:", (res.stderr or res.stdout)[-300:].replace("\n", " "))
        return None
    return json.loads(out_json.read_text(encoding="utf-8"))


def eou_for_session(session_id: str) -> list[int]:
    """Worker-side end-of-utterance delays recorded for this demo's call."""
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


def measure(value: str, wav: str, api: str, pause_ms: int, repeat: int, tmp: pathlib.Path) -> dict:
    eou: list[int] = []
    perceived: list[int] = []
    asked = cut = 0
    for i in range(repeat):
        fluent = run_probe(wav, api, 0, tmp / f"fluent-{value}-{i}.json")
        if fluent:
            eou += eou_for_session(fluent["demo_session_id"])
            perceived += [r["response_latency_ms"] for r in fluent["results"]
                          if r.get("response_latency_ms") is not None]
        halting = run_probe(wav, api, pause_ms, tmp / f"halting-{value}-{i}.json")
        if halting:
            asked += len(halting["results"])
            cut += sum(1 for r in halting["results"] if r.get("false_interruption"))
    return {"value": value, "eou": eou, "perceived": perceived, "asked": asked, "cut": cut}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wav", required=True, help="fluent questions WAV (16-bit mono PCM)")
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--delays", default="", help="shorthand for --knob VOICEOPS_MIN_ENDPOINTING_DELAY")
    ap.add_argument("--knob", default="VOICEOPS_MIN_ENDPOINTING_DELAY",
                    help="worker environment variable to sweep")
    ap.add_argument("--values", default="0.4,0.3,0.25", help="candidate values for --knob")
    ap.add_argument("--pause-ms", type=int, default=600, help="mid-sentence pause for the halting call")
    ap.add_argument("--repeat", type=int, default=1, help="calls per candidate per style")
    ap.add_argument("--tmp", default="", help="where probe JSON goes (default: a temp dir)")
    args = ap.parse_args()

    raw = args.delays or args.values
    values = [v.strip() for v in raw.split(",") if v.strip()]
    if not values:
        print("no values given")
        return 2
    knob = "VOICEOPS_MIN_ENDPOINTING_DELAY" if args.delays else args.knob
    print(f"sweeping {knob} over {values}")
    tmp = pathlib.Path(args.tmp) if args.tmp else RUNTIME / ".bench"
    tmp.mkdir(parents=True, exist_ok=True)

    rows = []
    for value in values:
        print(f"\n=== {knob} = {value} ===")
        stop_worker()
        if not start_worker(knob, value):
            print("    worker did not register; skipping")
            continue
        rows.append(measure(value, args.wav, args.api, args.pause_ms, args.repeat, tmp))

    print("\n" + "=" * 78)
    print(f"{'value':>7} {'eou p50':>9} {'eou p90':>9} {'eou p95':>9} {'heard p50':>11} "
          f"{'heard p90':>11} {'cut off':>9}")
    print("-" * 78)
    for r in rows:
        f = lambda xs, q: ("-" if _pct(xs, q) is None else f"{_pct(xs, q):.0f}")  # noqa: E731
        cut = f"{r['cut']}/{r['asked']}" if r["asked"] else "-"
        print(f"{r['value']:>7} {f(r['eou'], 0.5):>9} {f(r['eou'], 0.9):>9} {f(r['eou'], 0.95):>9} "
              f"{f(r['perceived'], 0.5):>11} {f(r['perceived'], 0.9):>11} {cut:>9}")
    print("=" * 78)
    print("A candidate is an improvement only if it is faster AND cuts nobody off.")

    # Leave the box on the baseline, never on whatever was tried last.
    print(f"\nrestoring the worker on {knob}={values[0]} ...")
    stop_worker()
    start_worker(knob, values[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
