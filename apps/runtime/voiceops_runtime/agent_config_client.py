"""HMAC-signed client for the control plane's /internal/agents/runtime-config endpoint.

Lets the realtime worker fetch an agent's live config (prompt, voice/model settings,
enabled tool names, knowledge base) at call start so the worker is config-driven
instead of hardcoded. Rides the shared keep-alive transport (http_client) under a
strict deadline (VOICEOPS_CONFIG_TIMEOUT_S, default 3.0 s) so a slow control plane
delays the greeting by a bounded amount at most.
"""
from __future__ import annotations

import logging

from voiceops_runtime import http_client

TIMEOUT_ENV = "VOICEOPS_CONFIG_TIMEOUT_S"

log = logging.getLogger("voiceops.runtime.config")


class AgentConfigClient:
    def __init__(self, control_plane_url: str, secret: str, *, organization_id: str,
                 timeout_s: float | None = None) -> None:
        self._url = control_plane_url.rstrip("/") + "/internal/agents/runtime-config"
        self._secret = secret.encode("utf-8")
        self._org = organization_id
        self.timeout_s = (
            timeout_s if timeout_s is not None
            else http_client.timeout_from_env(TIMEOUT_ENV, http_client.DEFAULT_CONFIG_TIMEOUT_S)
        )

    def fetch(self, agent_id: str) -> dict:
        """Fetch this agent's runtime config. Returns the parsed config dict
        (agent_id, prompt, voice_settings, model_settings, tool_names, knowledge_base_id).

        Best-effort: on ANY error (deadline, network, HTTP, bad JSON) returns {} so the
        worker falls back to its env defaults instead of failing the call."""
        payload = {
            "organization_id": self._org,
            "agent_id": agent_id,
        }
        try:
            data = http_client.signed_post(self._url, payload, self._secret, self.timeout_s)
        except Exception as err:  # noqa: BLE001 - config is best-effort; caller falls back to env defaults
            log.warning("agent config fetch failed for agent %s; using env defaults: %s", agent_id, err)
            return {}
        return data if isinstance(data, dict) else {}
