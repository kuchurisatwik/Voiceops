r"""Run the data-retention purge headless (R5, DPDP).

Intended to run on a schedule (cron / ECS scheduled task). Deletes recordings and
transcripts past their retention window across all tenants and prints the counts.

Run from apps/api (with the same env as the API):
    .\.venv\Scripts\python.exe scripts\run_retention.py
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.db import SessionLocal  # noqa: E402
from app.retention import run_retention  # noqa: E402


def main() -> int:
    db = SessionLocal()
    try:
        result = run_retention(db)
    finally:
        db.close()
    print(f"retention: recordings_deleted={result['recordings_deleted']} "
          f"transcripts_deleted={result['transcripts_deleted']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
