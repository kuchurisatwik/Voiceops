"""HMAC-signed client for the control plane's /internal/tools/execute endpoint.

Lets the runtime orchestrator invoke the Tool Gateway without touching a database
(ADR-0004). Same signing scheme as the event publisher. Stdlib-only.
"""
import hashlib
import hmac
import json
import time
import urllib.request


class ToolClient:
    def __init__(self, control_plane_url: str, secret: str, *, organization_id: str) -> None:
        self._url = control_plane_url.rstrip("/") + "/internal/tools/execute"
        self._secret = secret.encode("utf-8")
        self._org = organization_id

    def execute(self, tool_name: str, arguments: dict, *, call_id: str | None = None,
                idempotency_key: str | None = None, confirmed: bool = False) -> dict:
        payload = {
            "organization_id": self._org,
            "tool_name": tool_name,
            "arguments": arguments,
            "call_id": call_id,
            "idempotency_key": idempotency_key,
            "confirmed": confirmed,
        }
        body = json.dumps(payload).encode("utf-8")
        ts = str(int(time.time()))
        sig = hmac.new(self._secret, ts.encode() + b"." + body, hashlib.sha256).hexdigest()
        req = urllib.request.Request(
            self._url, data=body, method="POST",
            headers={"Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts},
        )
        # Trusted internal control-plane URL; body is HMAC-signed.
        with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310  # nosec B310
            return json.loads(resp.read().decode("utf-8"))
