"""End-to-end integration tests — clinic-info-lookup-empty-transfer-fix (Task 5).

These tests exercise the fix through the REAL signed knowledge-search endpoint
(``POST /internal/knowledge/search`` in ``app.routers.events``) rather than calling
``retrieve()`` directly. That HTTP path is the one the live runtime actually uses
(``RagClient.search`` -> this endpoint -> ``retrieve()``), so proving the fix here proves
the whole control-plane slice of the failure chain is repaired.

WHAT'S NEW HERE (vs. the rest of the suite)
-------------------------------------------
The unit/property suites already cover ``retrieve()`` in isolation
(``test_knowledge_embedding_binding.py``, ``test_knowledge_provider_mismatch_bug.py``) and
the preservation suite already covers the endpoint's *gate* and *generic backend failure*
(``test_knowledge_preservation.py``). Task 5 adds the genuinely-new END-TO-END coverage:

  1. HEADLINE FIX (Req 2.1-2.4): a KB seeded by the ``mock`` provider is queried through the
     signed endpoint while the *ambient/server* embedding provider has drifted to a DIFFERENT
     dimension. Before the fix this returned ``{"chunks": []}`` (the caller then transferred);
     after the fix the endpoint returns the matching clinic content, because ``retrieve()``
     binds the query embedder to the KB's recorded provider. This is asserted at the full HTTP
     boundary and is NOT covered anywhere else end-to-end.
  2. FAIL-LOUD THROUGH HTTP (Req 3.6, control-plane side): a genuine, irreconcilable dimension
     mismatch (a legacy KB with no recorded provider + ambient drift) surfaces from the
     endpoint as a raised ``EmbeddingDimensionMismatch`` — an ERROR, NOT a silent empty result.
     In production this becomes a non-200 that ``RagClient`` turns into an exception, driving
     the worker's graceful except branch. This complements (does not duplicate) the
     preservation test that patches ``retrieve`` to raise a generic error: here the real
     fail-loud code path is exercised through the wire.

Scenarios 2 (explicit transfer, Req 3.1) and 3 (no-KB, Req 3.3) are worker-level and live in
``apps/runtime/tests/test_worker_lookup_integration.py``; the runtime slice of scenario 4 is
there too.

Validates: Requirements 2.1, 2.2, 2.3, 2.4, 3.6
"""
from __future__ import annotations

import json
import time

import pytest

from app.config import get_settings
from app.knowledge.embeddings import EmbeddingDimensionMismatch, MockEmbedding
from app.knowledge.ingest import ingest_document
from app.knowledge.retrieve import clear_cache
from app.models import Document, DocumentStatus, KnowledgeBase
from app.webhooks import compute_signature

_ORG = "org-e2e-lookup"

# Keyword-rich clinic content mirroring seed_demo_clinic.py + the rest of the suite, so a
# matched-provider mock retrieval comfortably clears min_score (0.05) for covered questions.
_CLINIC_DOCS: list[tuple[str, str]] = [
    (
        "About",
        "The clinic name is Apex Dental Clinic. "
        "Apex Dental Clinic is a friendly neighbourhood dental clinic in the city centre.",
    ),
    (
        "Services",
        "We offer a wide range of dental services. "
        "Our dental services include cleanings, fillings, root canal treatment, crowns, "
        "braces, and teeth whitening.",
    ),
    (
        "Pricing",
        "Our pricing is transparent and upfront. "
        "A root canal costs about 8000 rupees. A routine cleaning costs 1500 rupees.",
    ),
]

# Covered question -> a distinctive keyword the returned content must contain.
_COVERED_QUESTIONS: list[tuple[str, str]] = [
    ("What is the clinic name?", "clinic"),
    ("What dental services do you offer?", "services"),
    ("How much is a root canal?", "canal"),
]

# The clinic name the headline scenario expects the agent to be able to answer with.
_CLINIC_NAME = "apex dental clinic"

# Stored chunks are mock/96. The server's ambient provider has drifted to one of these
# larger dimensions (simulates VOICEOPS_EMBED_PROVIDER differing on the serving process).
_DRIFT_DIMS: list[int] = [384, 768]


def _seed_clinic_kb(client, *, record_provider: bool = True) -> str:
    """Seed a populated, correctly-scoped clinic KB into the DB the endpoint reads.

    Uses the client's own session factory so the seeded rows share the in-memory SQLite
    engine backing the app under test. Ingest uses the default provider (mock, 96 dims),
    which also records ``embed_provider='mock'`` / ``embed_dim=96`` on the KB.

    ``record_provider=False`` simulates a *legacy* KB (ingested before the fix): the
    recorded provider is cleared so retrieval falls back to the ambient default — used to
    exercise the fail-loud path.
    """
    clear_cache()
    session = client.app.state.session_factory()
    try:
        kb = KnowledgeBase(organization_id=_ORG, name="Clinic FAQ")
        session.add(kb)
        session.flush()
        for title, body in _CLINIC_DOCS:
            doc = Document(
                organization_id=_ORG,
                knowledge_base_id=kb.id,
                title=title,
                source="text",
                language="en-IN",
                status=DocumentStatus.PENDING.value,
            )
            session.add(doc)
            session.flush()
            ingest_document(session, doc, body)  # default provider == mock (96 dims)
        if record_provider:
            assert (kb.embed_provider, kb.embed_dim) == ("mock", 96)
        else:
            kb.embed_provider = None
            kb.embed_dim = None
        session.commit()
        return kb.id
    finally:
        session.close()


def _signed_search(client, payload: dict):
    """POST a signed request to the internal knowledge-search endpoint.

    Mirrors the runtime's signing scheme (app.webhooks.compute_signature over
    ``timestamp.body``). Uses a sub-second ``repr(time.time())`` timestamp so each
    signature is unique — the endpoint's replay cache is a module-level singleton shared
    across tests, and a duplicate signature would be rejected as a replay.
    """
    body = json.dumps(payload).encode()
    ts = repr(time.time())
    sig = compute_signature(get_settings().internal_event_secret, ts, body)
    return client.post(
        "/internal/knowledge/search",
        content=body,
        headers={"Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts},
    )


# ---------------------------------------------------------------------------
# Scenario 1 (HEADLINE) — end-to-end lookup under provider drift (Req 2.1-2.4).
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("drift_dim", _DRIFT_DIMS, ids=lambda d: f"ambient{d}d")
@pytest.mark.parametrize(
    "question,keyword", _COVERED_QUESTIONS, ids=lambda q: q if isinstance(q, str) else q
)
def test_signed_search_returns_clinic_content_under_provider_drift(
    client, monkeypatch, drift_dim, question, keyword
):
    """The signed endpoint returns matching clinic content even when the server's ambient
    embedding provider differs from the one that seeded the KB (the headline fix).

    Setup reproduces the confirmed root cause end-to-end: chunks embedded at 96 dims (mock),
    server ambient provider drifted to ``drift_dim`` (384/768). Because ``retrieve()`` binds
    the query embedder to the KB's *recorded* provider, the query is embedded at 96 dims and
    matches the stored chunks — so the endpoint returns a NON-empty ``chunks`` array with
    relevant content. Before the fix this path returned ``{"chunks": []}`` and the agent
    transferred.
    """
    # Ambient/server provider drifts to a different dimension. retrieve() must ignore this in
    # favour of the KB's recorded provider; setting it here proves the binding takes precedence.
    monkeypatch.setattr(
        "app.knowledge.retrieve.default_embedding_provider",
        lambda: MockEmbedding(dim=drift_dim),
    )
    kb_id = _seed_clinic_kb(client)

    resp = _signed_search(
        client,
        {"organization_id": _ORG, "knowledge_base_id": kb_id, "query": question, "top_k": 3},
    )

    assert resp.status_code == 200, resp.text
    chunks = resp.json()["chunks"]
    # The fix: a non-empty, relevant result (NOT the empty set that drove the transfer).
    assert chunks, (
        f"BUG NOT FIXED: signed search for {question!r} returned no chunks with a 96-dim KB "
        f"and a {drift_dim}-dim ambient provider — the agent would transfer instead of answer."
    )
    joined = " ".join(c["content"].lower() for c in chunks)
    assert keyword in joined
    # Every returned chunk carries a real (non-zero) score — proof the vectors actually matched
    # rather than all collapsing to 0.0 as they did under the silent-mismatch bug.
    assert all(c["score"] > 0.0 for c in chunks)


def test_signed_search_answers_clinic_name_instead_of_transferring(client, monkeypatch):
    """The exact live-run failure ('What is the clinic name?') now returns the clinic name.

    This is the concrete case from the bug report: with a real KB attached the agent called
    lookup, got nothing, and transferred. Through the real endpoint under provider drift the
    lookup now yields content containing 'Apex Dental Clinic', so the agent can answer.
    """
    monkeypatch.setattr(
        "app.knowledge.retrieve.default_embedding_provider",
        lambda: MockEmbedding(dim=768),
    )
    kb_id = _seed_clinic_kb(client)

    resp = _signed_search(
        client,
        {
            "organization_id": _ORG,
            "knowledge_base_id": kb_id,
            "query": "What is the clinic name?",
            "top_k": 3,
        },
    )

    assert resp.status_code == 200, resp.text
    chunks = resp.json()["chunks"]
    assert chunks, "lookup returned empty — the agent would transfer instead of answering"
    joined = " ".join(c["content"].lower() for c in chunks)
    assert _CLINIC_NAME in joined


# ---------------------------------------------------------------------------
# Scenario 4 (control-plane side) — fail loud through HTTP (Req 3.6).
# ---------------------------------------------------------------------------

def test_signed_search_surfaces_dimension_mismatch_as_error_not_silent_empty(client, monkeypatch):
    """An irreconcilable dimension mismatch surfaces from the endpoint as an ERROR.

    A legacy KB (no recorded provider) holds 96-dim mock chunks; the server's ambient
    provider has drifted to 768 dims. Retrieval embeds the query at 768, cannot reconcile it
    with the 96-dim chunks, and raises ``EmbeddingDimensionMismatch`` — instead of letting
    ``cosine_similarity`` silently score every chunk 0.0 and return ``{"chunks": []}``.

    Surfacing the failure (rather than masking it as an empty result) is what lets the runtime
    tell "backend broke" apart from "topic genuinely absent": in production the raised error
    becomes a non-200 that ``RagClient`` re-raises, driving the worker's graceful except branch
    (Req 3.6). The generic-failure variant is covered by the preservation suite; this exercises
    the real fail-loud code path end-to-end through the wire.
    """
    monkeypatch.setattr(
        "app.knowledge.retrieve.default_embedding_provider",
        lambda: MockEmbedding(dim=768),
    )
    kb_id = _seed_clinic_kb(client, record_provider=False)  # legacy KB -> ambient fallback

    # TestClient re-raises server-side exceptions, so the raised fail-loud error is observable
    # here (in production it would be a 500). The key contract: it is NOT a silent empty result.
    with pytest.raises(EmbeddingDimensionMismatch):
        _signed_search(
            client,
            {
                "organization_id": _ORG,
                "knowledge_base_id": kb_id,
                "query": "What is the clinic name?",
                "top_k": 3,
            },
        )
