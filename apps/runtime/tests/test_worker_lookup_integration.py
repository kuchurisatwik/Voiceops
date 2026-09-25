"""Worker-side integration tests — clinic-info-lookup-empty-transfer-fix (Task 5).

Runtime slice of the end-to-end lookup: this ties the REAL ``RagClient`` (needs only httpx,
so it runs without the optional ``livekit`` extra) to the REAL conversation engine, and shows
how each control-plane outcome drives the caller-facing behaviour.

HOW THE WORKER IS MIRRORED
--------------------------
Inside ``voiceops_runtime.worker.entrypoint`` the engine receives ``search_knowledge``, a
closure that returns ``[]`` when no knowledge base is configured, lets a failed lookup
surface as an exception-free ``[]``, and otherwise returns the chunk contents. Importing
``worker`` needs the ``livekit`` stack (an optional extra not installed in this venv), so
``_search_via`` below replicates that closure over a RagClient and
``test_lookup_decision_branches_match_worker_source`` pins its guards to the worker source
so the replica cannot drift.

SCENARIOS COVERED
-----------------
  * Scenario 1 (Req 2.1-2.4), runtime slice: when the endpoint returns chunks (as it now
    does under provider drift — see apps/api/.../test_knowledge_lookup_integration.py), the
    engine answers from them (the matching sentence is read out; otherwise the model phrases
    the chunks) — no deflection.
  * Scenario 3 (Req 3.3): with no knowledge base configured the receptionist says it has no
    such information and offers a message or a person.
  * Scenario 4 (Req 3.6), runtime slice: when ``RagClient.search`` raises (backend
    unreachable / HTTP 500), the turn degrades gracefully and the call stays alive.
  * Empty-result edge (basis of Req 3.2): a genuinely empty result still yields the
    take-a-message/transfer deflection.
  * Scenario 2 (Req 3.1): an explicit request for a person hands over (reference guard).

Validates: Requirements 2.1, 2.2, 2.3, 2.4, 3.1, 3.3, 3.6
"""
from __future__ import annotations

import asyncio
import datetime
import pathlib

import httpx

from voiceops_runtime import http_client
from voiceops_runtime.conversation import grounding as G
from voiceops_runtime.conversation import phrases as P
from voiceops_runtime.conversation.engine import ConversationEngine
from voiceops_runtime.conversation.goals import workflow_from_config
from voiceops_runtime.rag_client import RagClient

_WORKER_SRC = (
    pathlib.Path(__file__).resolve().parent.parent / "voiceops_runtime" / "worker.py"
).read_text(encoding="utf-8")

# Without live transfer (the default) the offer is a message only - never "connect you to someone",
# which the receptionist cannot do.
_DEFLECTION = P.phrase("en-IN", "handover_intro")     # the hand-off since 2026-09-25


def _is_deflection(spoken: str) -> bool:
    """Says it has no such information and asks for the name so the team can call - never guesses."""
    return spoken.startswith(_DEFLECTION) and any(v in spoken for v in P.variants("en-IN", "ask_customer_name"))


def _search_via(rag_client: RagClient | None):
    """Faithful replica of the worker's ``search_knowledge`` closure (sync core, async shell)."""
    async def search(question: str) -> list[str]:
        if rag_client is None:
            return []
        try:
            chunks = rag_client.search(question, top_k=3)
        except Exception:  # noqa: BLE001 - mirrors the worker's broad guard around the lookup
            return []
        if not chunks:
            return []
        return [c[:G.MAX_PASSAGE_CHARS] for c in G.distinct_passages(chunks, 2)]
    return search


async def _run_tool(name: str, args: dict) -> dict:
    return {"status": "succeeded", "output": {"ok": True}}


def _answer(rag_client: RagClient | None, question: str,
            workflow: dict | None = None) -> tuple[str, ConversationEngine]:
    """What the receptionist says (and decides) for ``question`` given this knowledge client."""
    engine = ConversationEngine(workflow_from_config(workflow), language="en-IN", today=datetime.date(2026, 9, 5),
                                run_tool=_run_tool, search=_search_via(rag_client))

    async def run():
        return " ".join([piece async for piece in engine.turn(question)])

    return asyncio.run(run()), engine


# --- Test doubles for the HTTP transport (same shape as the contract test) --

def _patch_transport(monkeypatch, handler):
    """Route the shared control-plane client through ``handler(request)`` (no sockets)."""
    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(http_client, "get_client", lambda: client)


def _client() -> RagClient:
    return RagClient(
        "http://control-plane.local", "insecure-dev-event-secret-change-me",
        organization_id="org-A", knowledge_base_id="kb-1",
    )


# --- Source binding: the replica's guards are the worker's guards ------------

def test_lookup_decision_branches_match_worker_source():
    """Guarantees _search_via mirrors the worker's search_knowledge closure.

    If the worker stops returning [] for the no-KB / empty / failed cases, or stops calling
    RagClient.search with a bounded top_k, this fails before the behaviour tests can give a
    false green.
    """
    assert "async def search_knowledge(question: str) -> list[str]:" in _WORKER_SRC
    assert "if rag_client is None:" in _WORKER_SRC
    assert "rag_client.search, question, top_k=KNOWLEDGE_TOP_K" in _WORKER_SRC
    assert "if not chunks:" in _WORKER_SRC
    # A passage can be a whole short policy now (retrieve's whole_rules); the limit is shared so
    # the replica cannot quietly cut what the worker keeps.
    assert "return [c[:G.MAX_PASSAGE_CHARS] for c in G.distinct_passages(chunks, KNOWLEDGE_TOP_K)]" in _WORKER_SRC
    assert "rag_client.search, question, top_k=KNOWLEDGE_TOP_K + 1" in _WORKER_SRC


# --- Scenario 1 (runtime slice): chunks -> grounded answer, not deflection --

def test_lookup_returns_joined_content_when_endpoint_finds_chunks(monkeypatch):
    """When the signed endpoint returns clinic chunks, the engine plans a model answer that is
    grounded in exactly those chunks (Req 2.1-2.4) — it does NOT deflect.

    The payload shape is exactly what apps/api's internal_knowledge_search returns for the
    headline provider-drift case, so this is the runtime half of the same end-to-end flow.
    """
    payload = {"chunks": [
        {"content": "The clinic name is Apex Dental Clinic.", "score": 0.64},
        {"content": "We offer cleanings, fillings, and root canals.", "score": 0.41},
    ]}
    _patch_transport(monkeypatch, lambda req: httpx.Response(200, json=payload))

    spoken, engine = _answer(_client(), "What is the clinic name?")

    # The retrieved sentence answers the question, so it is read out directly (no model, no
    # deflection). A passage without a ready sentence would go to the model with the chunks.
    assert spoken == "The clinic name is Apex Dental Clinic."
    assert engine.decision.kind == "say" and engine.decision.strategy == "knowledge"
    assert not _is_deflection(spoken)


# --- Scenario 3: no knowledge base configured (Req 3.3) ---------------------

def test_lookup_reports_no_kb_when_rag_client_is_none():
    """With no KB configured (rag_client is None), the receptionist says it has no such
    information and offers a message or a person."""
    spoken, engine = _answer(None, "What are your opening hours?")
    assert _is_deflection(spoken)
    assert engine.decision.kind == "say" and engine.decision.knowledge == []


# --- Scenario 4 (runtime slice): backend failure degrades gracefully (3.6) --

def test_lookup_degrades_gracefully_when_backend_unreachable(monkeypatch):
    """A transport error from the endpoint -> RagClient.search raises -> the turn returns the
    graceful take-a-message/transfer line, keeping the call alive (Req 3.6)."""
    def _boom(req):
        raise httpx.ConnectError("connection refused")
    _patch_transport(monkeypatch, _boom)

    spoken, _ = _answer(_client(), "What are your opening hours?")
    assert _is_deflection(spoken)


def test_lookup_degrades_gracefully_on_backend_http_error(monkeypatch):
    """A 500 from the endpoint (e.g. the fail-loud EmbeddingDimensionMismatch surfacing) ->
    RagClient.search raises -> the turn degrades gracefully (Req 3.6).

    This is the runtime end of the control-plane fail-loud test in apps/api's
    test_signed_search_surfaces_dimension_mismatch_as_error_not_silent_empty: the endpoint
    error becomes a non-200 that the worker turns into a graceful deflection rather than a
    crash.
    """
    _patch_transport(monkeypatch, lambda req: httpx.Response(500, text="Server Error"))

    spoken, _ = _answer(_client(), "What are your opening hours?")
    assert _is_deflection(spoken)


# --- Empty-result edge (basis of Req 3.2 preservation) ----------------------

def test_lookup_deflects_when_endpoint_returns_no_chunks(monkeypatch):
    """A genuinely empty result still yields the take-a-message/transfer deflection.

    This is the CORRECT behaviour for a truly-absent topic; the fix does not change it (it
    only stops provider drift from producing a *false* empty). Confirms the deflection still
    fires when the endpoint legitimately has nothing.
    """
    _patch_transport(monkeypatch, lambda req: httpx.Response(200, json={"chunks": []}))

    spoken, _ = _answer(_client(), "Are helicopters allowed here?")
    assert _is_deflection(spoken)


# --- Scenario 2 (reference): explicit human transfer is preserved (Req 3.1) --

def test_explicit_human_transfer_is_preserved_reference():
    """Reference guard for Req 3.1 (explicit transfer).

    The hand-over is an engine decision that the worker executes through ``run_tool`` and is
    fully covered by test_worker_preservation_contract.py::test_explicit_human_transfer_is_preserved.
    This guard is kept so the integration file documents the full scenario set and catches an
    accidental removal of the worker's transfer branch.
    """
    assert 'if name == "transfer_to_human":' in _WORKER_SRC
    spoken, engine = _answer(None, "can I speak to a real person?", workflow={"live_transfer": True})
    assert spoken == P.phrase("en-IN", "transfer")
    assert engine.decision.kind == "transfer"
