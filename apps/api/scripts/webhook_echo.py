"""A local endpoint to test webhook tools against: verifies the signature, prints what arrived,
answers like an order system would.

    .venv/Scripts/python.exe scripts/webhook_echo.py --secret my-secret --port 8099

Then point a webhook tool at http://127.0.0.1:8099/hook with the same secret (private hosts are
allowed only while APP_ENVIRONMENT=local, which the dev API runs with).
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.stdout.reconfigure(encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--secret", default="")
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--fail", action="store_true", help="answer 500 (to see the agent retry and hand over)")
    args = ap.parse_args()
    counter = {"n": 0}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            ts = self.headers.get("X-VoiceOps-Timestamp", "")
            sig = self.headers.get("X-VoiceOps-Signature", "")
            verdict = "unsigned"
            if args.secret:
                digest = hmac.new(args.secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
                expected = "sha256=" + digest
                verdict = "signature OK" if hmac.compare_digest(expected, sig) else "SIGNATURE MISMATCH"
            try:
                payload = json.loads(body)
            except ValueError:
                payload = {"raw": body[:200].decode(errors="replace")}
            counter["n"] += 1
            print(f"\n#{counter['n']} {self.path}  {verdict}  idempotency={self.headers.get('Idempotency-Key')}")
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            if args.fail:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(b"boom")
                return
            # Answer with every field the shipped templates read back, so any job can be tried.
            n = 100 + counter["n"]
            reply = {"order_id": f"A{n}", "ticket_id": f"T-{n}", "lead_id": f"L-{n}",
                     "status": "out for delivery", "eta_min": 40, "received": payload.get("arguments")}
            data = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):  # quiet
            return

    print(f"webhook echo listening on http://127.0.0.1:{args.port}/hook  (secret {'set' if args.secret else 'none'})",
          flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
