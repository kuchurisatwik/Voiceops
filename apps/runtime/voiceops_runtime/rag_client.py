"""HMAC-signed client for the control plane's /internal/knowledge/search endpoint.

Lets the runtime retrieve grounded knowledge chunks without touching the database
(ADR-0004). Same signing scheme as the event publisher. Stdlib-only.
"""
import hashlib
import hmac
import json
import time
import urllib.request


class RagClient:
    def __init__(self, control_plane_url: str, secret: str, *, organization_id: str,
                 knowledge_base_id: str) -> None:
        self._url = control_plane_url.rstrip("/") + "/internal/knowledge/search"
        self._secret = secret.encode("utf-8")
        self._org = organization_id
        self._kb = knowledge_base_id

    def search(self, query: str, *, top_k: int = 3) -> list[str]:
        payload = {
            "organization_id": self._org,
            "knowledge_base_id": self._kb,
            "query": query,
            "top_k": top_k,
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
            data = json.loads(resp.read().decode("utf-8"))
        return [c["content"] for c in data.get("chunks", [])]
