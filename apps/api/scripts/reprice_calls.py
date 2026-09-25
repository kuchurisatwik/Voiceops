r"""Recompute stored per-call cost estimates from the usage each call actually reported.

A call's ``cost_estimate`` is written once, when the call ends, at the rates configured at that
moment - which is right when rates *change*, and wrong when they were *incorrect*. On 2026-09-13
the model rates were found to be 7.3x low on input and 4.6x low on output, and a per-invocation
tool fee was charged for tools that only write to our own database. Every call priced before that
carries those errors.

This reprices calls from their stored ``call.ended`` usage. It never invents usage: a call whose
usage was not recorded is left exactly as it is and counted as skipped.

    python scripts/reprice_calls.py --dry-run          # show what would change, touch nothing
    python scripts/reprice_calls.py --apply            # write the new estimates
    python scripts/reprice_calls.py --apply --since 2026-09-01

Run it from apps/api with APP_DATABASE_URL pointing at the database you mean to change.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import SessionLocal  # noqa: E402
from app.models import Call, CallEvent  # noqa: E402
from app.services.call_service import cost_breakdown  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="report only; change nothing")
    mode.add_argument("--apply", action="store_true", help="write the recomputed estimates")
    ap.add_argument("--since", default="", help="only calls created on or after this date (YYYY-MM-DD)")
    ap.add_argument("--limit", type=int, default=0, help="stop after this many calls (0 = all)")
    args = ap.parse_args()

    since = None
    if args.since:
        since = datetime.strptime(args.since, "%Y-%m-%d").replace(tzinfo=UTC)

    db = SessionLocal()
    changed = skipped = same = 0
    before = after = 0.0
    try:
        q = db.query(Call).filter(Call.cost_estimate.isnot(None))
        if since is not None:
            q = q.filter(Call.created_at >= since)
        q = q.order_by(Call.created_at.asc())
        if args.limit:
            q = q.limit(args.limit)

        for call in q.all():
            event = (
                db.query(CallEvent)
                .filter(CallEvent.call_id == call.id, CallEvent.event_type == "call.ended")
                .order_by(CallEvent.created_at.asc())
                .first()
            )
            usage = {}
            if event is not None:
                try:
                    usage = (json.loads(event.payload_json or "{}") or {}).get("usage") or {}
                except ValueError:
                    usage = {}
            if not usage:
                skipped += 1       # no measured usage: repricing would be a guess
                continue

            old = float(call.cost_estimate or 0.0)
            new = float(cost_breakdown(db, call.organization_id, usage, call.id)["total_inr"])
            before += old
            after += new
            if abs(new - old) < 5e-5:
                same += 1
                continue
            changed += 1
            if abs(new - old) >= 0.05:
                print(f"  {call.id[-16:]}  {old:9.4f} -> {new:9.4f}  ({new - old:+.4f})")
            if args.apply:
                call.cost_estimate = round(new, 4)

        if args.apply:
            db.commit()
    finally:
        db.close()

    verb = "repriced" if args.apply else "would reprice"
    print(f"\n{verb} {changed} calls; {same} already correct; {skipped} skipped (no usage recorded)")
    print(f"stored total {before:.2f} INR -> {after:.2f} INR ({after - before:+.2f})")
    if not args.apply:
        print("\nnothing was written. Re-run with --apply to keep these numbers.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
