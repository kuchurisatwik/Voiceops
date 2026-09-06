"""HMAC-signed client for the control plane's /internal/knowledge/search endpoint.

Lets the runtime retrieve grounded knowledge chunks without touching the database
(ADR-0004). Rides the shared keep-alive transport (http_client) under a strict
deadline (VOICEOPS_KNOWLEDGE_TIMEOUT_S, default 2.0 s). Transport failures raise
``http_client.ControlPlaneError`` subclasses; the worker's lookup guard turns any
exception into its graceful deflection.
"""
from __future__ import annotations

from voiceops_runtime import http_client

TIMEOUT_ENV = "VOICEOPS_KNOWLEDGE_TIMEOUT_S"


class RagClient:
    def __init__(self, control_plane_url: str, secret: str, *, organization_id: str,
                 knowledge_base_id: str, timeout_s: float | None = None) -> None:
        self._url = control_plane_url.rstrip("/") + "/internal/knowledge/search"
        self._secret = secret.encode("utf-8")
        self._org = organization_id
        self._kb = knowledge_base_id
        self.timeout_s = (
            timeout_s if timeout_s is not None
            else http_client.timeout_from_env(TIMEOUT_ENV, http_client.DEFAULT_KNOWLEDGE_TIMEOUT_S)
        )

    def search(self, query: str, *, top_k: int = 3) -> list[str]:
        payload = {
            "organization_id": self._org,
            "knowledge_base_id": self._kb,
            "query": query,
            "top_k": top_k,
        }
        data = http_client.signed_post(self._url, payload, self._secret, self.timeout_s)
        chunks = data.get("chunks", []) if isinstance(data, dict) else []
        return [c["content"] for c in chunks]
