"""Supervise the LiveKit worker: restart it when it exits, with backoff, forever.

LiveKit's ``dev`` and ``start`` modes give up after 16 failed reconnects ("failed to connect to
livekit after 16 attempts") and the process exits; without a supervisor no call is answered
until someone notices. On Linux use systemd (Restart=always); this script is the equivalent
for Windows hosts and local runs.

    .venv/Scripts/python.exe scripts/run_worker.py            # supervises `worker start`
    .venv/Scripts/python.exe scripts/run_worker.py dev        # supervises `worker dev`

Environment: VOICEOPS_SUPERVISOR_MAX_BACKOFF_S (default 30), VOICEOPS_SUPERVISOR_LOG (log file
path; default apps/runtime/logs/worker.log; empty = inherit the console).
"""
from __future__ import annotations

import datetime as dt
import os
import pathlib
import signal
import subprocess
import sys
import time

RUNTIME_DIR = pathlib.Path(__file__).resolve().parents[1]
MAX_BACKOFF = float(os.environ.get("VOICEOPS_SUPERVISOR_MAX_BACKOFF_S", "30"))
LOG_PATH = os.environ.get("VOICEOPS_SUPERVISOR_LOG", str(RUNTIME_DIR / "logs" / "worker.log"))
HEALTHY_AFTER_S = 60.0  # a run that lasted this long resets the backoff


def _stamp() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else "start"
    cmd = [sys.executable, "-m", "voiceops_runtime.worker", mode, *argv[2:]]
    log_file = None
    if LOG_PATH:
        pathlib.Path(LOG_PATH).parent.mkdir(parents=True, exist_ok=True)
        log_file = open(LOG_PATH, "a", encoding="utf-8", buffering=1)  # noqa: SIM115 - lives for the process
    out = log_file or None
    child: subprocess.Popen | None = None
    stopping = False

    def _stop(signum, _frame):
        nonlocal stopping
        stopping = True
        if child is not None and child.poll() is None:
            child.terminate()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    backoff = 1.0
    while not stopping:
        started = time.monotonic()
        print(f"[{_stamp()}] supervisor: starting {' '.join(cmd[1:])}", file=sys.stderr, flush=True)
        # Above normal priority on Windows: the voice loop is realtime work, and a hidden background
        # process otherwise gets shorter time slices than the caller's own browser on the same laptop.
        flags = getattr(subprocess, "ABOVE_NORMAL_PRIORITY_CLASS", 0) if sys.platform == "win32" else 0
        child = subprocess.Popen(cmd, cwd=str(RUNTIME_DIR), stdout=out, stderr=subprocess.STDOUT if out else None,
                                 creationflags=flags)
        code = child.wait()
        ran_for = time.monotonic() - started
        if stopping:
            break
        if ran_for >= HEALTHY_AFTER_S:
            backoff = 1.0
        print(f"[{_stamp()}] supervisor: worker exited with {code} after {ran_for:.0f}s; restart in {backoff:.0f}s",
              file=sys.stderr, flush=True)
        time.sleep(backoff)
        backoff = min(MAX_BACKOFF, backoff * 2)
    print(f"[{_stamp()}] supervisor: stopped", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
