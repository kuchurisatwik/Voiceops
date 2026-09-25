r"""Does a callback the agent promises reach the business? Check it against the running stack.

The one flow where "the agent said it" and "the business has it" parted company: on 2026-09-25
the agent had promised 5 callbacks and 0 existed anywhere the business looks. This drives two
calls end to end - a phone call with caller ID and a browser demo call without it - and then
looks where the owner looks: the Requests page and the Overview's "waiting for a callback" count.

Real everywhere except the phone line (PSTN is not live yet): the real ConversationEngine, the
worker's own _event() builder, EventPublisher and ToolClient over the signed internal channel,
and the running control plane. The tool path mirrors the worker's run_tool exactly (it lives in
the entrypoint closure and cannot be imported).

    python scripts\callback_check.py --email owner@example.com --password ... --business "Name"

Exit 0 only when every promised callback is on the Requests page with the caller's number.
It creates real test calls and requests in that workspace: point it at a test workspace.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import os
import sys
import time
import uuid

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from voiceops_runtime import http_client  # noqa: E402
from voiceops_runtime.conversation import phrases as P  # noqa: E402
from voiceops_runtime.conversation.engine import ConversationEngine  # noqa: E402
from voiceops_runtime.conversation.goals import workflow_from_config  # noqa: E402
from voiceops_runtime.publisher import EventPublisher  # noqa: E402
from voiceops_runtime.tool_client import ToolClient  # noqa: E402
from voiceops_runtime.worker import CONTROL_PLANE_URL, INTERNAL_SECRET, _digits, _event, idempotency_key  # noqa: E402

AGENT_NUMBER = "+914045001234"
SCENARIOS = [
    {"name": "phone call, caller ID +91 98480 12345", "key": "phone", "from_number": "+919848012345",
     "say": ["please ask your team to call me back about braces", "my name is Satwik", "yes"]},
    {"name": "browser demo call, no caller ID", "key": "demo", "from_number": None,
     "say": ["please ask your team to call me back about braces", "my name is Satwik", "98480 12345"]},
]


def owner(base: str, email: str, password: str) -> tuple[httpx.Client, str]:
    c = httpx.Client(base_url=base, timeout=30)
    r = c.post("/v1/auth/login", json={"email": email, "password": password})
    r.raise_for_status()
    body = r.json()
    c.headers["authorization"] = f"Bearer {body['access_token']}"
    return c, body["organization_id"]


def run_call(scenario: dict, org: str, agent_id: str, workflow: dict | None) -> dict:
    call_id = f"check-callback-{scenario['key']}-{uuid.uuid4().hex[:8]}"
    session_id = str(uuid.uuid4())
    publisher = EventPublisher(CONTROL_PLANE_URL, INTERNAL_SECRET)
    tool_client = ToolClient(CONTROL_PLANE_URL, INTERNAL_SECRET, organization_id=org)

    def ev(event_type, payload=None):
        return _event(event_type, org=org, agent_id=agent_id, call_id=call_id, session_id=session_id,
                      from_number=scenario["from_number"], to_number=AGENT_NUMBER, payload=payload)

    publisher.publish(ev("call.started", {"from_number": scenario["from_number"], "to_number": AGENT_NUMBER}))
    results: list[dict] = []

    async def run_tool(name: str, args: dict) -> dict:           # worker.run_tool, same order of steps
        res = await asyncio.to_thread(tool_client.execute, name, args, call_id=call_id,
                                      idempotency_key=idempotency_key(call_id, name, args))
        if name == "take_message" and res.get("status") == "succeeded":
            content = f"Callback for {args.get('caller_name')} ({args.get('phone')}): {args.get('message')}"
            publisher.publish(ev("memory.record", {"kind": "callback", "content": content, "metadata": {
                "caller_name": args.get("caller_name"), "phone": args.get("phone"),
                "reference": (res.get("output") or {}).get("reference")}}))
        results.append({"tool": name, "status": res.get("status"), "error": res.get("error"),
                        "reference": (res.get("output") or {}).get("reference")})
        return res

    P.reset_variation()
    engine = ConversationEngine(workflow_from_config(workflow), language="en-IN", today=dt.date.today(),
                                run_tool=run_tool, search=None, ack_after_ms=400)
    caller_phone = _digits(scenario["from_number"])
    if caller_phone:
        engine.preload_customer(phone=caller_phone)
    transcript = []
    for line in scenario["say"]:
        async def turn(text: str = line) -> str:
            return " ".join([p async for p in engine.turn(text)])
        transcript.append((line, asyncio.run(turn())))
    publisher.publish(ev("call.ended", {"status": "completed", "outcome": engine.outcome(), "duration_ms": 60_000}))
    return {"call_id": call_id, "transcript": transcript, "tools": results}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--business", required=True, help="the workspace's agent is '<business> Receptionist'")
    args = ap.parse_args()

    c, org = owner(CONTROL_PLANE_URL, args.email, args.password)
    agents = sorted((a for a in c.get("/v1/agents").json() if a["name"] == f"{args.business} Receptionist"),
                    key=lambda a: a.get("created_at") or "", reverse=True)
    if not agents:
        print(f"no agent named '{args.business} Receptionist' in this workspace")
        return 2
    agent_id = agents[0]["id"]
    cfg = http_client.signed_post(CONTROL_PLANE_URL + "/internal/agents/runtime-config",
                                  {"organization_id": org, "agent_id": agent_id}, INTERNAL_SECRET.encode(), 5.0)
    before = c.get("/v1/analytics/business").json()

    ok = True
    for scenario in SCENARIOS:
        out = run_call(scenario, org, agent_id, cfg.get("workflow"))
        time.sleep(0.3)
        rows = c.get("/v1/requests", params={"call_id": out["call_id"]}).json()
        promised = any("call you back on" in said for _, said in out["transcript"])
        saved = [r for r in rows if r.get("kind") == "callback" and "9848012345" in (r.get("contact") or "")]
        verdict = "OK" if (not promised or saved) and saved else "FAIL"
        ok = ok and verdict == "OK"
        print("=" * 90)
        print(f"[{verdict}] {scenario['name']}   ({out['call_id']})")
        for caller, said in out["transcript"]:
            print(f"   caller: {caller}\n    agent: {said}")
        print(f"   tool results        : {out['tools']}")
        listed = [(r.get("reference"), r.get("kind"), r.get("contact")) for r in rows]
        print(f"   Requests page rows  : {listed or 'NONE'}")

    after = c.get("/v1/analytics/business").json()

    def count(o):
        if isinstance(o, dict):
            if "callbacks_requested" in o:
                return o["callbacks_requested"]
            return next((x for x in (count(v) for v in o.values()) if x is not None), None)
        return None
    print("=" * 90)
    print(f"Overview 'callers waiting for a callback': {count(before)} -> {count(after)}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
