"""Transport tests for the P0.5 control-plane client.

``voiceops_runtime.http_client`` (one process-wide keep-alive ``httpx.Client``, HMAC
signing, per-body nonce, strict deadlines) and the signed clients built on it are
exercised against a REAL local HTTP/1.1 server running in a thread, so connection
reuse, deadlines, ordering and back-pressure are observed end to end, not mocked.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import socket
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from voiceops_runtime import http_client
from voiceops_runtime.agent_config_client import AgentConfigClient
from voiceops_runtime.http_client import (
    ControlPlaneHTTPError,
    ControlPlaneTimeout,
    ControlPlaneUnavailable,
    signed_post,
)
from voiceops_runtime.publisher import EventPublisher
from voiceops_runtime.rag_client import RagClient
from voiceops_runtime.tool_client import ToolClient, ToolTimeout

SECRET = "insecure-dev-event-secret-change-me"
SLOW_S = 1.5  # how long the fake control plane stalls a "slow" request (well past every test deadline)
DRAIN_THREAD = "voiceops-event-publisher"


def compute_signature(secret: str, timestamp: str, body: bytes) -> str:
    """Re-implementation of apps/api/app/webhooks.py::compute_signature -- the verifier's side."""
    signed_payload = timestamp.encode("utf-8") + b"." + body
    return hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()


# --- fake control plane -----------------------------------------------------------

class _Recorder:
    """Everything the fake control plane saw, in arrival order."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests: list[dict] = []  # {"path", "headers", "body", "conn"}
        self.connections = 0
        self.gate = threading.Event()  # cleared -> /internal/events responses are held back
        self.gate.set()

    def bodies(self, path: str) -> list[dict]:
        with self.lock:
            return [json.loads(r["body"]) for r in self.requests if r["path"] == path]

    def wait_for_requests(self, n: int, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self.lock:
                if len(self.requests) >= n:
                    return
            time.sleep(0.01)
        raise AssertionError(f"fake control plane saw fewer than {n} requests within {timeout}s")


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # keep-alive, like the real control plane (uvicorn)
    recorder: _Recorder

    def handle(self) -> None:  # one call per TCP connection; requests loop inside
        with self.recorder.lock:
            self.recorder.connections += 1
            self._conn = self.recorder.connections
        super().handle()

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        with self.recorder.lock:
            self.recorder.requests.append({
                "path": self.path, "body": body, "conn": self._conn,
                "headers": {k.lower(): v for k, v in self.headers.items()},
            })
        data = json.loads(body) if body else {}
        if "slow" in (data.get("tool_name"), data.get("query"), data.get("agent_id"), data.get("event_type")):
            time.sleep(SLOW_S)
        if self.path == "/internal/events":
            self.recorder.gate.wait(10)
        status, reply = self._route(data)
        out = json.dumps(reply).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
        except OSError:
            pass  # the client gave up on us (deadline tests)

    def _route(self, data: dict) -> tuple[int, dict]:
        if self.path == "/internal/tools/execute":
            return 200, {"status": "ok", "output": {"echo": data.get("arguments")}, "execution_id": "exec-1"}
        if self.path == "/internal/knowledge/search":
            return 200, {"chunks": [{"content": f"chunk for {data.get('query')}", "score": 0.9}]}
        if self.path == "/internal/agents/runtime-config":
            return 200, {"agent_id": data.get("agent_id"), "prompt": "Be brief."}
        if self.path == "/internal/events":
            return 200, {"status": "accepted"}
        if self.path == "/boom":
            return 500, {"detail": "kaboom"}
        return 404, {"detail": "not found"}

    def log_message(self, *args) -> None:  # keep pytest output clean
        pass


@pytest.fixture
def control_plane():
    """A real HTTP/1.1 server on 127.0.0.1 (never ``localhost``: Windows IPv6 stall)."""
    rec = _Recorder()
    handler = type("Handler", (_Handler,), {"recorder": rec})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, name="fake-control-plane", daemon=True,
    )
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", rec
    finally:
        rec.gate.set()
        server.shutdown()
        server.server_close()


@pytest.fixture(autouse=True)
def fresh_client():
    """Each test starts with an empty connection pool so connection counts are exact."""
    http_client.set_client(None)
    yield
    http_client.set_client(None)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _event(seq: int, event_type: str = "turn.metrics") -> dict:
    return {"organization_id": "org-A", "call_id": "call-1", "event_type": event_type, "payload": {"seq": seq}}


def _drain_threads() -> int:
    return sum(t.name == DRAIN_THREAD for t in threading.enumerate())


# --- keep-alive --------------------------------------------------------------------

def test_signed_posts_share_one_keepalive_connection(control_plane):
    base, rec = control_plane
    assert http_client.get_client() is http_client.get_client()  # one process-wide client
    for i in range(5):
        signed_post(f"{base}/internal/events", _event(i), SECRET, timeout=5.0)
    assert len(rec.requests) == 5
    assert rec.connections == 1, "every request should ride the same pooled TCP connection"
    assert {r["conn"] for r in rec.requests} == {1}


def test_all_signed_clients_share_the_pool(control_plane):
    base, rec = control_plane
    tool = ToolClient(base, SECRET, organization_id="org-A")
    rag = RagClient(base, SECRET, organization_id="org-A", knowledge_base_id="kb-1")
    cfg = AgentConfigClient(base, SECRET, organization_id="org-A")
    pub = EventPublisher(base, SECRET)

    assert tool.execute("book", {"a": 1}, call_id="c1", idempotency_key="k1")["status"] == "ok"
    assert rag.search("What are your hours?") == ["chunk for What are your hours?"]
    assert cfg.fetch("agent-1") == {"agent_id": "agent-1", "prompt": "Be brief."}
    assert pub.publish(_event(0)) == {"status": "accepted"}

    assert [r["path"] for r in rec.requests] == [
        "/internal/tools/execute", "/internal/knowledge/search",
        "/internal/agents/runtime-config", "/internal/events",
    ]
    assert rec.connections == 1


def test_client_is_process_wide_and_rebuildable():
    first = http_client.get_client()
    assert http_client.get_client() is first
    http_client.set_client(None)
    assert first.is_closed
    second = http_client.get_client()
    assert second is not first and not second.is_closed


# --- signing + nonce ------------------------------------------------------------------

def test_signature_verifies_and_body_carries_a_fresh_nonce(control_plane):
    base, rec = control_plane
    payload = {"organization_id": "org-A", "call_id": "call-1", "event_type": "call.started", "payload": {}}
    signed_post(f"{base}/internal/events", payload, SECRET, timeout=5.0)
    signed_post(f"{base}/internal/events", payload, SECRET, timeout=5.0)  # identical payload, same second

    first, second = rec.requests
    for r in (first, second):
        ts = r["headers"]["x-timestamp"]
        assert abs(int(ts) - time.time()) < 5
        assert r["headers"]["x-signature"] == compute_signature(SECRET, ts, r["body"])
        assert r["headers"]["content-type"] == "application/json"
        body = json.loads(r["body"])
        assert {k: v for k, v in body.items() if k != "nonce"} == payload
        assert uuid.UUID(body["nonce"]).version == 4
    # Same payload twice -> different nonce -> different signature: no replay-cache collision.
    assert json.loads(first["body"])["nonce"] != json.loads(second["body"])["nonce"]
    assert first["headers"]["x-signature"] != second["headers"]["x-signature"]


# --- tool client -------------------------------------------------------------------

def test_tool_execute_round_trip_carries_gateway_fields(control_plane):
    base, rec = control_plane
    client = ToolClient(base, SECRET, organization_id="org-A")
    out = client.execute("book_appointment", {"slot": "10:00"}, call_id="call-1", idempotency_key="idem-1")
    assert out == {"status": "ok", "output": {"echo": {"slot": "10:00"}}, "execution_id": "exec-1"}

    (body,) = rec.bodies("/internal/tools/execute")
    assert body["organization_id"] == "org-A"
    assert body["tool_name"] == "book_appointment"
    assert body["arguments"] == {"slot": "10:00"}
    assert body["call_id"] == "call-1"
    assert body["idempotency_key"] == "idem-1"
    assert body["confirmed"] is True
    assert "nonce" in body


def test_tool_deadline_raises_tool_timeout_promptly(control_plane):
    base, _ = control_plane
    client = ToolClient(base, SECRET, organization_id="org-A", timeout_s=0.3)
    t0 = time.perf_counter()
    with pytest.raises(ToolTimeout) as excinfo:
        client.execute("slow", {})
    elapsed = time.perf_counter() - t0
    assert 0.25 <= elapsed < SLOW_S - 0.3, f"deadline fired after {elapsed:.2f}s"
    assert isinstance(excinfo.value, ControlPlaneTimeout)  # generic transport handlers still catch it
    assert "0.3s" in str(excinfo.value)


def test_knowledge_and_config_deadlines(control_plane):
    base, _ = control_plane
    rag = RagClient(base, SECRET, organization_id="org-A", knowledge_base_id="kb-1", timeout_s=0.3)
    t0 = time.perf_counter()
    with pytest.raises(ControlPlaneTimeout):
        rag.search("slow")
    assert time.perf_counter() - t0 < SLOW_S - 0.3

    cfg = AgentConfigClient(base, SECRET, organization_id="org-A", timeout_s=0.3)
    t0 = time.perf_counter()
    assert cfg.fetch("slow") == {}  # best-effort: deadline -> env defaults
    assert time.perf_counter() - t0 < SLOW_S - 0.3


def test_deadlines_come_from_env_with_documented_defaults(monkeypatch):
    names = ("VOICEOPS_TOOL_TIMEOUT_S", "VOICEOPS_KNOWLEDGE_TIMEOUT_S",
             "VOICEOPS_CONFIG_TIMEOUT_S", "VOICEOPS_EVENT_TIMEOUT_S")
    for name in names:
        monkeypatch.delenv(name, raising=False)
    base = "http://127.0.0.1:9"
    assert ToolClient(base, SECRET, organization_id="o").timeout_s == 2.0
    assert RagClient(base, SECRET, organization_id="o", knowledge_base_id="k").timeout_s == 2.0
    assert AgentConfigClient(base, SECRET, organization_id="o").timeout_s == 3.0
    assert EventPublisher(base, SECRET).timeout_s == 5.0

    monkeypatch.setenv("VOICEOPS_TOOL_TIMEOUT_S", "0.75")
    monkeypatch.setenv("VOICEOPS_KNOWLEDGE_TIMEOUT_S", "1.5")
    monkeypatch.setenv("VOICEOPS_CONFIG_TIMEOUT_S", "4")
    monkeypatch.setenv("VOICEOPS_EVENT_TIMEOUT_S", "not-a-number")  # malformed -> default
    assert ToolClient(base, SECRET, organization_id="o").timeout_s == 0.75
    assert RagClient(base, SECRET, organization_id="o", knowledge_base_id="k").timeout_s == 1.5
    assert AgentConfigClient(base, SECRET, organization_id="o").timeout_s == 4.0
    assert EventPublisher(base, SECRET).timeout_s == 5.0
    monkeypatch.setenv("VOICEOPS_EVENT_TIMEOUT_S", "0")  # non-positive -> default
    assert EventPublisher(base, SECRET).timeout_s == 5.0
    # An explicit constructor value always wins over the environment.
    assert ToolClient(base, SECRET, organization_id="o", timeout_s=1.25).timeout_s == 1.25


def test_transport_failures_map_to_clear_exceptions(control_plane):
    base, _ = control_plane
    with pytest.raises(ControlPlaneHTTPError) as excinfo:
        signed_post(f"{base}/boom", {"x": 1}, SECRET, timeout=5.0)
    assert excinfo.value.status_code == 500
    assert "HTTP 500" in str(excinfo.value)

    dead = f"http://127.0.0.1:{_free_port()}"
    with pytest.raises(ControlPlaneUnavailable):
        signed_post(f"{dead}/internal/events", {"x": 1}, SECRET, timeout=5.0)

    # Every mapped error is a plain Exception: the worker's broad guards keep working unchanged.
    for exc in (ControlPlaneHTTPError, ControlPlaneUnavailable, ControlPlaneTimeout, ToolTimeout):
        assert issubclass(exc, http_client.ControlPlaneError) and issubclass(exc, Exception)


# --- event publisher ----------------------------------------------------------------

def test_publish_async_posts_in_order_and_flush_waits(control_plane):
    base, rec = control_plane
    threads_before = _drain_threads()
    pub = EventPublisher(base, SECRET, timeout_s=10.0)
    rec.gate.clear()  # hold every /internal/events response

    for i in range(20):
        assert pub.publish_async(_event(i)) is True
    assert _drain_threads() == threads_before + 1  # ONE drain thread, however many events
    assert pub.flush(timeout=0.2) is False  # still held by the control plane
    assert pub.pending == 20

    rec.gate.set()
    assert pub.flush(timeout=10.0) is True
    assert [b["payload"]["seq"] for b in rec.bodies("/internal/events")] == list(range(20))
    assert rec.connections == 1  # sequential posts over one keep-alive connection
    assert pub.stats() == {"published": 20, "failed": 0, "dropped": 0, "pending": 0}
    assert pub.close() is True
    assert _drain_threads() == threads_before


def test_publish_async_drops_beyond_500_and_counts(control_plane):
    base, rec = control_plane
    assert EventPublisher.DEFAULT_MAX_QUEUE == 500
    pub = EventPublisher(base, SECRET, timeout_s=15.0)
    rec.gate.clear()

    assert pub.publish_async(_event(0)) is True
    rec.wait_for_requests(1)  # the drain thread is now parked inside the held first post
    assert all(pub.publish_async(_event(i)) for i in range(1, 501))  # fills the 500-slot queue
    assert [pub.publish_async(_event(i)) for i in range(501, 504)] == [False, False, False]
    assert pub.dropped == 3
    assert pub.pending == 501

    rec.gate.set()
    assert pub.flush(timeout=30.0) is True
    seqs = [b["payload"]["seq"] for b in rec.bodies("/internal/events")]
    assert seqs == list(range(501))  # nothing reordered or duplicated; the 3 extras are gone
    assert pub.stats() == {"published": 501, "failed": 0, "dropped": 3, "pending": 0}
    assert pub.close() is True


def test_publish_async_never_raises_when_control_plane_is_down():
    dead = f"http://127.0.0.1:{_free_port()}"
    pub = EventPublisher(dead, SECRET, timeout_s=1.0)
    assert pub.publish_async(_event(0)) is True  # accepted into the queue; the failure happens off-thread
    assert pub.flush(timeout=10.0) is True  # drained: the post failed fast (connection refused)
    assert pub.stats() == {"published": 0, "failed": 1, "dropped": 0, "pending": 0}
    # The synchronous path still reports failures. Either subclass is a correct "down" outcome:
    # Linux refuses a loopback connect instantly (Unavailable); Windows retries the SYN for ~2 s,
    # so a shorter deadline expires first (Timeout).
    with pytest.raises(http_client.ControlPlaneError):
        pub.publish(_event(1))
    assert pub.close() is True
    assert pub.publish_async(_event(2)) is False  # after close: dropped, never raised
    assert pub.dropped == 1


def test_publish_async_survives_a_bad_event(control_plane):
    base, rec = control_plane
    pub = EventPublisher(base, SECRET, timeout_s=10.0)
    assert pub.publish_async({"event_type": "bad", "payload": object()}) is True  # not JSON-serialisable
    assert pub.publish_async(_event(1)) is True
    assert pub.flush(timeout=10.0) is True
    assert pub.stats() == {"published": 1, "failed": 1, "dropped": 0, "pending": 0}
    assert [b["payload"]["seq"] for b in rec.bodies("/internal/events")] == [1]  # the drain thread kept going
    assert pub.close() is True
