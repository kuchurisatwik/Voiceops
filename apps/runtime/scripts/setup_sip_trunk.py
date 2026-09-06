"""Configure LiveKit Cloud to accept inbound SIP calls and dispatch our agent.

Creates (idempotently) two things in your LiveKit project:

  1. a SIP *inbound trunk*  - accepts calls that Exotel forwards over SIP
  2. a SIP *dispatch rule*  - puts each inbound call in its own room and
     dispatches the "voiceops-inbound" agent (matching worker.py)

Safe by default: it LISTS what already exists and only creates what is missing.
Use ``--dry-run`` to preview without changing anything.

Usage (from apps/runtime):
    .venv/Scripts/python.exe scripts/setup_sip_trunk.py --dry-run
    .venv/Scripts/python.exe scripts/setup_sip_trunk.py --numbers +914012345678

Requires .env with LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import pathlib
import sys

from dotenv import load_dotenv
from livekit import api

_RUNTIME_DIR = pathlib.Path(__file__).resolve().parent.parent
load_dotenv(_RUNTIME_DIR / ".env")

AGENT_NAME = "voiceops-inbound"
ROOM_PREFIX = "voiceops-call-"
TRUNK_NAME = "voiceops-exotel-inbound"
RULE_NAME = "voiceops-inbound-dispatch"


def _sip_address(livekit_url: str) -> str:
    """Best-effort LiveKit Cloud SIP signaling host derived from the ws URL.

    e.g. wss://voiceops-abcd.livekit.cloud -> voiceops-abcd.sip.livekit.cloud
    Confirm the exact value in the LiveKit Cloud dashboard (Telephony > SIP).
    """
    host = livekit_url.replace("wss://", "").replace("ws://", "").rstrip("/")
    label = host.split(".")[0]
    return f"{label}.sip.livekit.cloud"


async def _run(numbers: list[str], dry_run: bool) -> int:
    url = os.environ.get("LIVEKIT_URL")
    key = os.environ.get("LIVEKIT_API_KEY")
    secret = os.environ.get("LIVEKIT_API_SECRET")
    if not (url and key and secret):
        print("ERROR: LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET must be set in .env")
        return 0 if dry_run else 1

    lk = api.LiveKitAPI(url, key, secret)
    try:
        # --- list existing ---
        trunks = (await lk.sip.list_inbound_trunk(api.ListSIPInboundTrunkRequest())).items
        rules = (await lk.sip.list_dispatch_rule(api.ListSIPDispatchRuleRequest())).items

        print(f"Existing inbound trunks: {len(trunks)}")
        for t in trunks:
            print(f"  - {t.sip_trunk_id}  name={t.name!r}  numbers={list(t.numbers)}")
        print(f"Existing dispatch rules: {len(rules)}")
        for r in rules:
            print(f"  - {r.sip_dispatch_rule_id}  name={r.name!r}  trunks={list(r.trunk_ids)}")

        sip_addr = _sip_address(url)

        if dry_run:
            print("\n[DRY RUN] Would ensure:")
            print(f"  trunk  name={TRUNK_NAME!r} numbers={numbers or '(any)'}")
            print(f"  rule   name={RULE_NAME!r} -> room prefix {ROOM_PREFIX!r} -> agent {AGENT_NAME!r}")
            print(f"\nGive Exotel this LiveKit SIP address (confirm in dashboard): {sip_addr}")
            return 0

        # --- ensure trunk ---
        existing_trunk = next((t for t in trunks if t.name == TRUNK_NAME), None)
        if existing_trunk is None:
            print(f"\nCreating inbound trunk {TRUNK_NAME!r} ...")
            trunk = api.SIPInboundTrunkInfo(name=TRUNK_NAME, numbers=numbers or [])
            created = await lk.sip.create_inbound_trunk(
                api.CreateSIPInboundTrunkRequest(trunk=trunk)
            )
            trunk_id = created.sip_trunk_id
            print(f"  created trunk {trunk_id}")
        else:
            trunk_id = existing_trunk.sip_trunk_id
            print(f"\nInbound trunk already exists: {trunk_id}")

        # --- ensure dispatch rule (routes to a per-call room + our agent) ---
        has_rule = any(r.name == RULE_NAME for r in rules)
        if not has_rule:
            print(f"Creating dispatch rule {RULE_NAME!r} -> agent {AGENT_NAME!r} ...")
            rule = api.SIPDispatchRule(
                dispatch_rule_individual=api.SIPDispatchRuleIndividual(room_prefix=ROOM_PREFIX)
            )
            room_config = api.RoomConfiguration(
                agents=[api.RoomAgentDispatch(agent_name=AGENT_NAME)]
            )
            created_rule = await lk.sip.create_dispatch_rule(
                api.CreateSIPDispatchRuleRequest(
                    name=RULE_NAME,
                    rule=rule,
                    trunk_ids=[trunk_id],
                    room_config=room_config,
                )
            )
            print(f"  created dispatch rule {created_rule.sip_dispatch_rule_id}")
        else:
            print(f"Dispatch rule {RULE_NAME!r} already exists.")

        print(f"\nDone. Give Exotel this LiveKit SIP address (confirm in dashboard): {sip_addr}")
        return 0
    except Exception as exc:  # noqa: BLE001 - surface a clear message, do not traceback-dump
        print(f"\nLiveKit API call failed: {exc}")
        print("Check LIVEKIT_URL/API_KEY/API_SECRET and network access to LiveKit Cloud.")
        return 0 if dry_run else 1
    finally:
        await lk.aclose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Set up LiveKit inbound SIP trunk + agent dispatch.")
    parser.add_argument("--numbers", default="", help="comma-separated E.164 numbers (e.g. +914012345678)")
    parser.add_argument("--dry-run", action="store_true", help="list + preview only; create nothing")
    args = parser.parse_args()
    numbers = [n.strip() for n in args.numbers.split(",") if n.strip()]
    return asyncio.run(_run(numbers, args.dry_run))


if __name__ == "__main__":
    sys.exit(main())
