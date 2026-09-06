"""Recompute every call's cost estimate from its stored usage with the current rate card.

Usage (from apps/api, with APP_DATABASE_URL pointing at the database):
    .venv/Scripts/python.exe scripts/recompute_call_costs.py [--org ORG_ID] [--dry-run]

Reads the ``call.ended`` event of each call (the runtime's measured usage), prices it with
``cost_breakdown`` (connected STT seconds, estimated tokens, tenant/env rates) and updates
``calls.cost_estimate`` plus the call's ``usage_events`` row, so dashboards reflect the corrected
metering for past calls too.
"""
from __future__ import annotations

import argparse
import json
import sys

from app.db import SessionLocal
from app.models import Call, CallEvent, UsageEvent
from app.services.call_service import cost_breakdown


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--org", default=None, help="only this organization")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--fix-durations", action="store_true",
                    help="when the stored duration is more than twice the worker-measured connected time (a room "
                         "that was reused for several calls), set it to the measured time")
    args = ap.parse_args()
    db = SessionLocal()
    changed = skipped = 0
    try:
        q = db.query(Call)
        if args.org:
            q = q.filter(Call.organization_id == args.org)
        for call in q.all():
            ended = (
                db.query(CallEvent)
                .filter(CallEvent.call_id == call.id, CallEvent.event_type == "call.ended")
                .order_by(CallEvent.created_at.asc())
                .first()
            )
            usage = {}
            if ended is not None:
                try:
                    usage = (json.loads(ended.payload_json or "{}") or {}).get("usage") or {}
                except (TypeError, ValueError):
                    usage = {}
            if not usage:
                skipped += 1
                continue
            measured_ms = int(float(usage.get("telephony_minutes") or 0) * 60000)
            if args.fix_durations and measured_ms > 0 and (call.duration_ms or 0) > 2 * measured_ms:
                print(f"{call.id[:36]}  duration {call.duration_ms} ms -> {measured_ms} ms (measured connected time)")
                if not args.dry_run:
                    call.duration_ms = measured_ms
                changed += 1
            total = cost_breakdown(db, call.organization_id, usage, call.id)["total_inr"]
            if call.cost_estimate != total:
                print(f"{call.id[:36]}  {call.cost_estimate} -> {total}")
                if not args.dry_run:
                    call.cost_estimate = total
                    for ue in db.query(UsageEvent).filter(UsageEvent.call_id == call.id).all():
                        ue.cost_inr = total
                changed += 1
        if not args.dry_run:
            db.commit()
    finally:
        db.close()
    print(f"{'would update' if args.dry_run else 'updated'} {changed} calls; {skipped} without usage")
    return 0


if __name__ == "__main__":
    sys.exit(main())
