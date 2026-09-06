"""HMAC-signed client for the control plane's /internal/tools/execute endpoint.

Lets the realtime worker run tenant-scoped tools through the Tool Gateway
(authorization, schema validation, idempotency, audit, and cost all happen
server-side). Rides the shared keep-alive transport (http_client) under a strict
deadline (VOICEOPS_TOOL_TIMEOUT_S, default 2.0 s) so a slow tool can never stall
the caller's turn: on deadline ``execute`` raises ``ToolTimeout`` and the worker
speaks a fallback instead.
"""
from __future__ import annotations

from voiceops_runtime import http_client
from voiceops_runtime.http_client import ControlPlaneTimeout

TIMEOUT_ENV = "VOICEOPS_TOOL_TIMEOUT_S"


class ToolTimeout(ControlPlaneTimeout):
    """The Tool Gateway did not answer within the tool deadline."""


class ToolClient:
    def __init__(self, control_plane_url: str, secret: str, *, organization_id: str,
                 timeout_s: float | None = None) -> None:
        self._url = control_plane_url.rstrip("/") + "/internal/tools/execute"
        self._secret = secret.encode("utf-8")
        self._org = organization_id
        self.timeout_s = (
            timeout_s if timeout_s is not None
            else http_client.timeout_from_env(TIMEOUT_ENV, http_client.DEFAULT_TOOL_TIMEOUT_S)
        )

    def execute(self, tool_name: str, arguments: dict, *, call_id: str | None = None,
                idempotency_key: str | None = None, confirmed: bool = True) -> dict:
        """Run a tool via the gateway. Returns the gateway result dict
        (status, output, latency_ms, cost_estimate, error, execution_id).

        Raises ``ToolTimeout`` when the gateway does not answer within ``timeout_s``;
        other transport failures raise ``http_client.ControlPlaneError`` subclasses.
        """
        payload = {
            "organization_id": self._org,
            "tool_name": tool_name,
            "arguments": arguments,
            "call_id": call_id,
            "idempotency_key": idempotency_key,
            "confirmed": confirmed,
        }
        try:
            return http_client.signed_post(self._url, payload, self._secret, self.timeout_s)
        except ControlPlaneTimeout as err:
            raise ToolTimeout(f"tool {tool_name!r} did not answer within {self.timeout_s:.1f}s") from err
