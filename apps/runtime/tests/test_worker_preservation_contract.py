"""Worker-side preservation tests — clinic-info-lookup-empty-transfer-fix (Task 2).

Property 2 (Preservation), worker/runtime slice: Requirements 3.1, 3.3, 3.6.

WHAT IS PRESERVED
-----------------
The receptionist's observable behaviour around clinic-information questions:

  * no knowledge base configured        -> deflect and offer a message or a person (Req 3.3)
  * knowledge lookup returns nothing    -> deflect and offer a message or a person (3.2 edge)
  * knowledge backend fails             -> degrade gracefully, call stays alive (Req 3.6)
  * caller explicitly asks for a person -> hand over to a human (Req 3.1)

HOW IT IS TESTED
----------------
Knowledge questions are no longer answered by an LLM function tool inside the worker: the
deterministic ``ConversationEngine`` (``voiceops_runtime.conversation.engine``) decides the
turn and the worker only supplies ``search_knowledge`` (a thin closure over ``RagClient``).
So the contract is checked on two faithful levels:

  1. RagClient behaviour (REAL code over a faked httpx transport) - exactly what decides
     which engine branch fires (empty / success / backend error / signed + scoped request).
  2. The REAL engine, driven with the three ``search`` shapes the worker can hand it
     (None, empty, raising), asserting the spoken deflection and the hand-over; plus a
     source-level pin of the worker's ``search_knowledge`` / ``run_tool`` guards so the
     worker cannot silently stop feeding those shapes to the engine.

Validates: Requirements 3.1, 3.3, 3.6 (worker slice)
"""
from __future__ import annotations

import asyncio
import datetime
import json
import pathlib

import httpx
import pytest

from voiceops_runtime import http_client
from voiceops_runtime.conversation import phrases as P
from voiceops_runtime.conversation.engine import ConversationEngine
from voiceops_runtime.conversation.goals import workflow_from_config
from voiceops_runtime.rag_client import RagClient

_WORKER_SRC = (
    pathlib.Path(__file__).resolve().parent.parent / "voiceops_runtime" / "worker.py"
).read_text(encoding="utf-8")


# --- Test doubles for the HTTP transport ------------------------------------

def _patch_transport(monkeypatch, handler):
    """Route the shared control-plane client through ``handler(request)`` (no sockets).

    ``handler`` gets an ``httpx.Request`` and returns an ``httpx.Response`` or raises an
    ``httpx`` transport error, exactly like the real transport RagClient rides on.
    """
    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(http_client, "get_client", lambda: client)


def _client() -> RagClient:
    return RagClient(
        "http://control-plane.local", "insecure-dev-event-secret-change-me",
        organization_id="org-A", knowledge_base_id="kb-1",
    )


# --- RagClient behavior: the real inputs that drive each worker branch -------

def test_search_returns_empty_when_backend_reports_no_chunks(monkeypatch):
    """Empty result set -> the worker's empty-result deflection path (edge of 3.2)."""
    _patch_transport(monkeypatch, lambda req: httpx.Response(200, json={"chunks": []}))
    assert _client().search("Are helicopters allowed here?") == []


def test_search_returns_contents_on_success(monkeypatch):
    """A populated result -> the worker answers from these chunks (normal path)."""
    payload = {"chunks": [
        {"content": "The clinic name is Apex Dental Clinic.", "score": 0.64},
        {"content": "We offer cleanings, fillings, and root canals.", "score": 0.41},
    ]}
    _patch_transport(monkeypatch, lambda req: httpx.Response(200, json=payload))
    assert _client().search("What is the clinic name?") == [
        "The clinic name is Apex Dental Clinic.",
        "We offer cleanings, fillings, and root canals.",
    ]


def test_search_raises_when_backend_unreachable(monkeypatch):
    """Backend unreachable -> search() raises, so the worker's except branch fires (Req 3.6)."""
    def _boom(req):
        raise httpx.ConnectError("connection refused")
    _patch_transport(monkeypatch, _boom)
    with pytest.raises(http_client.ControlPlaneUnavailable):
        _client().search("What are your opening hours?")


def test_search_raises_on_backend_http_error(monkeypatch):
    """Backend 500 -> search() raises, so the worker degrades gracefully (Req 3.6)."""
    _patch_transport(monkeypatch, lambda req: httpx.Response(500, text="Server Error"))
    with pytest.raises(http_client.ControlPlaneHTTPError):
        _client().search("What are your opening hours?")


def test_search_request_is_org_and_kb_scoped_and_signed(monkeypatch):
    """The signed request carries the caller's org + KB + query (Req 3.4 boundary)."""
    captured: dict = {}

    def _capture(req):
        captured["url"] = str(req.url)
        captured["body"] = json.loads(req.content.decode("utf-8"))
        captured["headers"] = {k.lower(): v for k, v in req.headers.items()}
        return httpx.Response(200, json={"chunks": [{"content": "ok", "score": 0.9}]})

    _patch_transport(monkeypatch, _capture)
    out = _client().search("What are your hours?", top_k=3)

    assert out == ["ok"]
    assert captured["url"].endswith("/internal/knowledge/search")
    assert captured["body"]["organization_id"] == "org-A"
    assert captured["body"]["knowledge_base_id"] == "kb-1"
    assert captured["body"]["query"] == "What are your hours?"
    assert captured["body"]["top_k"] == 3
    # HMAC-signed like the rest of the internal channel.
    assert captured["headers"].get("x-signature")
    assert captured["headers"].get("x-timestamp")


# --- The engine's caller-facing contract for each lookup outcome ------------

class _Tools:
    """Records the typed tool calls the engine makes (the worker's run_tool contract)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def __call__(self, name: str, args: dict) -> dict:
        self.calls.append((name, args))
        return {"status": "succeeded", "output": {"ok": True}}


def _engine(search, tools=None, workflow=None) -> ConversationEngine:
    return ConversationEngine(workflow_from_config(workflow), language="en-IN", today=datetime.date(2026, 9, 5),
                              run_tool=tools or _Tools(), search=search)


def _say(engine: ConversationEngine, utterance: str) -> str:
    async def run():
        return " ".join([piece async for piece in engine.turn(utterance)])
    return asyncio.run(run())


# Without live transfer (the default) the offer is a message only - never "connect you to someone",
# which the receptionist cannot do.
_DEFLECTION = P.phrase("en-IN", "handover_intro")     # the hand-off since 2026-09-25


def _is_deflection(spoken: str) -> bool:
    """Says it has no such information and asks for the name so the team can call - never guesses."""
    return spoken.startswith(_DEFLECTION) and any(v in spoken for v in P.variants("en-IN", "ask_customer_name"))


def test_no_knowledge_base_response_is_preserved():
    """Req 3.3: with no KB configured the receptionist says so and offers a message or a person."""
    # The worker hands the engine no search function when there is no org + KB pair.
    assert 'if (org and kb_id) else None' in _WORKER_SRC
    assert 'if rag_client is None:' in _WORKER_SRC
    e = _engine(search=None)
    spoken = _say(e, "what are your opening hours?")
    assert _is_deflection(spoken)
    # Without a live transfer the honest offer is the team calling back - never "connect you".
    assert "call you" in spoken and "connect" not in spoken
    assert e.decision.kind == "say"  # never handed to the model to guess
    assert e.state.awaiting == "customer_name" and e.state.handover_pending  # the name, asked straight away


def test_no_knowledge_base_offer_includes_a_person_when_the_business_can_transfer():
    e = _engine(search=None, workflow={"live_transfer": True})
    spoken = _say(e, "what are your opening hours?")
    assert spoken == P.phrase("en-IN", "no_info")
    assert "message" in spoken and "connect" in spoken


def test_empty_result_deflection_is_preserved():
    """Empty lookup still offers to take a message or transfer (basis of 3.2 preservation)."""
    assert 'if not chunks:' in _WORKER_SRC

    async def empty(_q):
        return []

    e = _engine(search=empty)
    assert _is_deflection(_say(e, "do you have parking?"))


def test_backend_failure_deflection_is_preserved():
    """Req 3.6: a raised lookup error degrades gracefully rather than crashing the call."""
    async def boom(_q):
        raise http_client.ControlPlaneUnavailable("connection refused")

    e = _engine(search=boom)
    assert _is_deflection(_say(e, "do you accept insurance?"))
    # ...and the deflection's own offers work: a message is taken as a lead.
    follow_up = _say(e, "please take a message")
    # The deflection offers a message, so "please take a message" accepts it and is acknowledged
    # ("Got it. May I have your name?"); the contract is that the name is asked for next.
    assert P.undecorate(follow_up) in P.variants("en-IN", "ask_customer_name")


def test_explicit_human_transfer_is_preserved():
    """Req 3.1: an explicit request for a person still routes to a human transfer - for a business
    that can transfer calls. Without live_transfer it becomes a callback (next test)."""
    assert 'if name == "transfer_to_human":' in _WORKER_SRC
    assert '"human.transfer_requested"' in _WORKER_SRC
    tools = _Tools()
    e = _engine(search=None, tools=tools, workflow={"live_transfer": True})
    spoken = _say(e, "I want to talk to a person")
    assert spoken == P.phrase("en-IN", "transfer")
    assert [name for name, _ in tools.calls] == ["transfer_to_human"]
    assert e.decision.kind == "transfer" and e.decision.end_call
    assert e.outcome() == "human_transfer"


def test_without_live_transfer_a_person_request_is_an_honest_callback():
    """No SIP transfer exists yet, so 'please hold' would cut the caller off with nothing kept."""
    tools = _Tools()
    e = _engine(search=None, tools=tools)
    spoken = _say(e, "I want to talk to a person")
    assert spoken.startswith(P.phrase("en-IN", "handover_person"))
    assert not tools.calls and not e.decision.end_call
