r"""Ad-hoc local smoke: drive the full journey against a running control plane.

Run the API first (see docs/09-devops/feature-guide.md), then from apps/api:
    .\.venv\Scripts\python.exe scripts\local_demo.py

Prints each stage so you can watch the platform work over real HTTP, and leaves
data behind so http://localhost:8000/dashboard has something to show.
"""
import json
import pathlib
import sys
import time

import httpx

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.webhooks import compute_signature  # noqa: E402

BASE = "http://localhost:8000"


def main() -> int:
    secret = get_settings().internal_event_secret
    c = httpx.Client(base_url=BASE, timeout=10.0)

    # 1. signup
    email = f"demo-{int(time.time())}@clinic.example.com"
    r = c.post("/v1/auth/signup", json={
        "email": email, "password": "supersecret123", "organization_name": "Local Demo Clinic",
    })
    r.raise_for_status()
    tok = r.json()["access_token"]
    org = r.json()["organization_id"]
    hdr = {"Authorization": f"Bearer {tok}"}
    print(f"[1] signup ok  org={org[:8]}  user={email}")

    # 2. phone number + 3. agent + 4. deploy
    num = c.post("/v1/phone-numbers", json={"provider": "mock", "number": "+911140000000"}, headers=hdr).json()
    agent = c.post("/v1/agents", json={"name": "Front Desk", "description": "Receptionist"}, headers=hdr).json()
    dep = c.post(f"/v1/agents/{agent['id']}/deploy", json={"phone_number_id": num["id"]}, headers=hdr).json()
    print(f"[2-4] agent deployed  status={dep['status']}  version={dep['version']}")

    # 5. knowledge base + doc + search
    kb = c.post("/v1/knowledge-bases", json={"name": "Clinic FAQ", "agent_id": agent["id"]}, headers=hdr).json()
    doc = c.post(f"/v1/knowledge-bases/{kb['id']}/documents", json={
        "title": "Opening hours",
        "text": "The clinic is open Monday to Saturday from 9 AM to 8 PM. Closed on Sundays.",
    }, headers=hdr).json()
    hits = c.post(f"/v1/knowledge-bases/{kb['id']}/search",
                  json={"query": "what are your opening hours", "top_k": 3}, headers=hdr).json()
    print(f"[5] knowledge doc status={doc['status']}  search_hits={len(hits)}")

    # 6. tool + dry-run
    tool = c.post("/v1/tools", json={
        "name": "book_appointment", "kind": "calendar",
        "input_schema": {"required": ["date", "slot"]},
        "output_schema": {"properties": {"booking_id": {}, "confirmed": {}}},
        "cost_inr": 0.2,
    }, headers=hdr).json()
    dry = c.post(f"/v1/tools/{tool['id']}/test",
                 json={"arguments": {"date": "2026-09-05", "slot": "11:30"}}, headers=hdr).json()
    print(f"[6] tool dry-run status={dry['status']}")

    # 7. goal
    c.post("/v1/goals", json={"agent_id": agent["id"], "name": "book_appointment"}, headers=hdr)
    print("[7] goal defined")

    # 8. drive a mock streaming call through the signed ingress
    try:
        from voiceops_runtime.providers import (
            Language,
            MockLLM,
            MockSTT,
            MockTelephony,
            MockTTS,
        )
        from voiceops_runtime.session import CallSession
    except ImportError:
        print("[8] runtime not importable — skipping call")
        return _finish(c, hdr)

    class Publisher:
        def publish(self, event: dict) -> dict:
            body = json.dumps(event).encode()
            ts = str(int(time.time()))
            sig = compute_signature(secret, ts, body)
            resp = c.post("/internal/events", content=body, headers={
                "Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts,
            })
            resp.raise_for_status()
            return resp.json()

    session = CallSession(
        organization_id=org, agent_id=agent["id"],
        from_number="+919000000001", to_number="+911140000000",
        stt=MockSTT([("what are your opening hours", "en-IN"), ("thanks bye", "en-IN")]),
        llm=MockLLM(), tts=MockTTS(), telephony=MockTelephony(),
        publisher=Publisher(), greeting_language=Language.INDIAN_ENGLISH.value,
    )
    call_id = session.run()
    call = c.get(f"/v1/calls/{call_id}", headers=hdr).json()
    print(f"[8] call {call_id[:8]} status={call['status']} "
          f"disclosure={call['disclosure_played']} cost_inr={call['cost_estimate']}")

    return _finish(c, hdr)


def _finish(c: httpx.Client, hdr: dict) -> int:
    ov = c.get("/v1/analytics/overview", headers=hdr).json()
    rt = c.get("/v1/analytics/routing", headers=hdr).json()
    print(f"[9] analytics: calls={ov['call_count']} cost_inr={ov['total_cost_inr']} "
          f"cost/min={ov['avg_cost_per_minute_inr']} | turns={rt['total_turns']} "
          f"llm_skip%={rt['llm_skip_pct']}")
    print("Done. Open http://localhost:8000/dashboard and sign in with the demo account above.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
