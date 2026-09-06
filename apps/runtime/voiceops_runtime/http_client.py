"""Shared keep-alive HTTP transport for the control plane (P0.5, control-plane transport).

One process-wide ``httpx.Client`` replaces the per-request ``urllib`` one-shots the
runtime used to open. Every signed call (tools, knowledge, agent config, events)
now reuses a pooled TCP connection, runs under a strict per-purpose deadline, and
carries a fresh ``nonce`` so two identical bodies sent within the same second no
longer collide in the control plane's replay cache (app/webhooks.py rejects a
previously seen signature).

Signature scheme is unchanged and matches the control plane's verifier
(app/webhooks.py::compute_signature): HMAC-SHA256 over ``timestamp + "." + body``
with the shared secret, sent as the ``X-Signature`` / ``X-Timestamp`` headers.

Deadlines (seconds), each overridable through its environment variable:

    tools      VOICEOPS_TOOL_TIMEOUT_S       default 2.0
    knowledge  VOICEOPS_KNOWLEDGE_TIMEOUT_S  default 2.0
    config     VOICEOPS_CONFIG_TIMEOUT_S     default 3.0
    events     VOICEOPS_EVENT_TIMEOUT_S      default 5.0

A deadline bounds every phase of a request (pool wait, connect, send, read) rather
than the wall-clock total; for a control plane that simply answers late this is the
same thing, and it is what the runtime cares about.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import threading
import time
import uuid
from typing import Any

import httpx

log = logging.getLogger("voiceops.runtime.http")

DEFAULT_TOOL_TIMEOUT_S = 2.0
DEFAULT_KNOWLEDGE_TIMEOUT_S = 2.0
DEFAULT_CONFIG_TIMEOUT_S = 3.0
DEFAULT_EVENT_TIMEOUT_S = 5.0

MAX_KEEPALIVE_CONNECTIONS = 8
MAX_CONNECTIONS = 16
KEEPALIVE_EXPIRY_S = 30.0


class ControlPlaneError(Exception):
    """Base class for control-plane transport failures (deadline, network, non-2xx)."""


class ControlPlaneTimeout(ControlPlaneError):
    """The deadline elapsed before the control plane answered."""


class ControlPlaneUnavailable(ControlPlaneError):
    """The control plane could not be reached (refused, reset, DNS, TLS, protocol error)."""


class ControlPlaneHTTPError(ControlPlaneError):
    """The control plane answered with a non-2xx status."""

    def __init__(self, status_code: int, detail: str = "") -> None:
        self.status_code = status_code
        self.detail = detail
        suffix = f": {detail}" if detail else ""
        super().__init__(f"control plane returned HTTP {status_code}{suffix}")


def timeout_from_env(name: str, default: float) -> float:
    """Read a positive float deadline from the environment; missing or malformed -> ``default``."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        log.warning("ignoring %s=%r (not a number); using %.1fs", name, raw, default)
        return default
    if value <= 0:
        log.warning("ignoring %s=%r (must be > 0); using %.1fs", name, raw, default)
        return default
    return value


def sign(secret: bytes, timestamp: str, body: bytes) -> str:
    """HMAC-SHA256 over ``timestamp.body`` -- exactly what app/webhooks.py verifies."""
    return hmac.new(secret, timestamp.encode("utf-8") + b"." + body, hashlib.sha256).hexdigest()


# --- process-wide client -------------------------------------------------------

_lock = threading.Lock()
_client: httpx.Client | None = None
_client_pid: int | None = None


def _build_client() -> httpx.Client:
    return httpx.Client(
        limits=httpx.Limits(
            max_keepalive_connections=MAX_KEEPALIVE_CONNECTIONS,
            max_connections=MAX_CONNECTIONS,
            keepalive_expiry=KEEPALIVE_EXPIRY_S,
        ),
        # Safety net only: every call below passes its own explicit deadline.
        timeout=httpx.Timeout(DEFAULT_EVENT_TIMEOUT_S),
        headers={"User-Agent": "voiceops-runtime"},
        follow_redirects=False,
    )


def get_client() -> httpx.Client:
    """The process-wide keep-alive client, created lazily and rebuilt after a fork.

    ``httpx.Client`` is thread-safe, so the worker's executor threads and the event
    publisher's drain thread all share the same pool.
    """
    global _client, _client_pid
    pid = os.getpid()
    with _lock:
        if _client is None or _client_pid != pid:
            # Never close a pool inherited across fork: its sockets belong to the parent.
            _client = _build_client()
            _client_pid = pid
        return _client


def set_client(client: httpx.Client | None) -> None:
    """Replace the process-wide client (tests inject an ``httpx.MockTransport``).

    ``None`` closes the current client; the next ``get_client()`` builds a fresh one.
    """
    global _client, _client_pid
    with _lock:
        old = _client
        _client = client
        _client_pid = os.getpid() if client is not None else None
    if old is not None and old is not client:
        old.close()


def close() -> None:
    """Close the pooled connections (process shutdown)."""
    set_client(None)


# --- signed POST ---------------------------------------------------------------

def signed_post(url: str, payload: dict, secret: bytes | str, timeout: float) -> Any:
    """POST ``payload`` to ``url`` over the shared client, HMAC-signed, within ``timeout`` seconds.

    A fresh ``"nonce": "<uuid4>"`` is added to the body so identical payloads never
    share a signature (the control plane's replay cache would reject the second one
    inside the same second). The API's request models ignore unknown fields.

    Returns the decoded JSON body. Raises ``ControlPlaneTimeout`` when the deadline
    elapses, ``ControlPlaneUnavailable`` when the control plane cannot be reached,
    ``ControlPlaneHTTPError`` for a non-2xx status and ``ControlPlaneError`` for a
    body that is not JSON.
    """
    if isinstance(secret, str):
        secret = secret.encode("utf-8")
    body = json.dumps({**payload, "nonce": str(uuid.uuid4())}).encode("utf-8")
    timestamp = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "X-Signature": sign(secret, timestamp, body),
        "X-Timestamp": timestamp,
    }
    try:
        response = get_client().post(url, content=body, headers=headers, timeout=httpx.Timeout(timeout))
    except httpx.TimeoutException as err:  # must precede TransportError (its parent)
        raise ControlPlaneTimeout(f"control plane did not answer within {timeout:.1f}s ({url})") from err
    except httpx.TransportError as err:
        raise ControlPlaneUnavailable(f"control plane unreachable ({url}): {type(err).__name__}: {err}") from err
    except httpx.HTTPError as err:
        raise ControlPlaneError(f"control plane request failed ({url}): {type(err).__name__}: {err}") from err
    if not response.is_success:
        raise ControlPlaneHTTPError(response.status_code, response.text[:200])
    try:
        return response.json()
    except ValueError as err:
        raise ControlPlaneError(f"control plane returned a non-JSON body (HTTP {response.status_code})") from err
