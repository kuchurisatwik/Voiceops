"""Print how many calls are in progress on the local dev database, for demo.ps1.

A redeploy on 2026-09-25 restarted the voice worker in the middle of a caller's conversation: LiveKit
handed the call to the new worker, which greeted the caller again. The launcher now waits for live calls
before stopping the worker. A call counts as live when it has no end and started recently: a call
whose end event was lost (a crash, a killed process) must not block a restart forever.

Usage: python scripts/live_calls.py [--minutes 15] [--db path]
"""
from __future__ import annotations

import argparse
import pathlib
import sqlite3
import sys

DEFAULT_DB = pathlib.Path(__file__).resolve().parents[1] / "voiceops_dev.db"


def live_calls(db_path: pathlib.Path, minutes: int) -> list[str]:
    if not db_path.exists():
        return []
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as db:
        rows = db.execute(
            "SELECT id FROM calls WHERE ended_at IS NULL AND status = 'in_progress' "
            "AND started_at > datetime('now', ?)", (f"-{int(minutes)} minutes",)
        ).fetchall()
    return [r[0] for r in rows]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=15)
    ap.add_argument("--db", default=str(DEFAULT_DB))
    args = ap.parse_args()
    try:
        ids = live_calls(pathlib.Path(args.db), args.minutes)
    except sqlite3.Error:
        ids = []          # an unreadable database must not stop a restart
    print(len(ids))
    return 0


if __name__ == "__main__":
    sys.exit(main())
