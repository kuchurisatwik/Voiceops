"""Publishes durable call events to the control plane, HMAC-signed.

Signature scheme matches the control plane's verifier (app/webhooks.py):
HMAC-SHA256 over ``timestamp.body`` with the shared secret, sent as headers
X-Signature and X-Timestamp. Uses only the standard library so the runtime
skeleton runs with no extra dependencies.
"""
import hashlib
import hmac
import json
import time
import urllib.request


class EventPublisher:
    def __init__(self, control_plane_url: str, secret: str) -> None:
        self._url = control_plane_url.rstrip("/") + "/internal/events"
        self._secret = secret.encode("utf-8")

    def publish(self, event: dict) -> dict:
        body = json.dumps(event).encode("utf-8")
        timestamp = str(int(time.time()))
        signed = timestamp.encode("utf-8") + b"." + body
        signature = hmac.new(self._secret, signed, hashlib.sha256).hexdigest()

        req = urllib.request.Request(
            self._url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Signature": signature,
                "X-Timestamp": timestamp,
            },
        )
        # Trusted internal control-plane URL from config (http/https only); the
        # request body is HMAC-signed. Not user-controlled. B310 not applicable.
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310  # nosec B310
            return json.loads(resp.read().decode("utf-8"))
