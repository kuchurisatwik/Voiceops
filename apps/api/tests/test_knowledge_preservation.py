"""Preservation tests — clinic-info-lookup-empty-transfer-fix (Task 2).

Property 2 (Preservation): Non-buggy inputs behave EXACTLY as before.

WHY THIS TEST EXISTS
--------------------
The upcoming fix binds the embedding provider to the knowledge base and makes
dimension mismatches loud (see design.md). It must NOT change behavior for any
input where the bug condition is false. This module captures that baseline on the
CURRENT (unfixed) code so re-running it after the fix (task 3.6) proves no
regression:

    for all input where NOT isBugCondition(input):  retrieve_fixed == retrieve_original

METHODOLOGY: OBSERVATION-FIRST
------------------------------
Every expected value here was produced by running the UNFIXED code and recording
the ACTUAL output, then asserting it. The mock embedding is deterministic
(md5-hashed bag-of-words, see embeddings._stable_bucket), so a fixed seed + fixed
query yields a fixed result across runs and platforms. That determinism is what
makes an exact-equivalence baseline meaningful.

SCOPED PROPERTY-BASED STYLE
---------------------------
Preservation is a universal claim, so each concern is exercised across many
generated cases (parametrized queries, provider dims, org/KB scope pairs) rather
than a single example — matching the scoped-PBT convention established by the
task-1 bug test (``hypothesis`` is not a project dependency).

COVERAGE (all must PASS on unfixed code)
----------------------------------------
  * Matched-provider equivalence  — retrieve() returns a specific, deterministic
    chunk set (baseline snapshot) that the fix must reproduce identically.
  * Genuinely-absent topic (Req 3.2) — covered questions the KB does not answer
    still return [] (the deflection path is preserved).
  * Tenant/KB scoping (Req 3.4) — retrieval never leaks across org or KB.
  * Non-knowledge utterance gate (Req 3.5) — "okay"/"yes please" skip retrieval;
    the signed search endpoint returns {"chunks": []} without running retrieve().
  * Backend failure (Req 3.6, control-plane side) — a genuinely failing retrieve()
    surfaces as an error, NOT a silent empty result (failure stays distinguishable
    from an absent topic).

Requirements 3.1 (explicit human request) and 3.3 (no KB configured) are
worker-level and covered in apps/runtime/tests/test_worker_preservation_contract.py.

Validates: Requirements 3.2, 3.4, 3.5, 3.6 (and the matched-provider baseline)
"""
from __future__ import annotations

import json
import time

import pytest

from app.config import get_settings
from app.knowledge.ingest import ingest_document
from app.knowledge.retrieve import clear_cache, is_knowledge_query, retrieve
from app.models import Document, DocumentChunk, DocumentStatus, KnowledgeBase
from app.webhooks import compute_signature

# --- Seed data (mirrors the task-1 bug test for consistency) ----------------

_ORG_A = "org-preserve-A"
_ORG_B = "org-preserve-B"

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

# Chunk bodies as ingest_document produces them (each doc becomes one chunk here).
_ABOUT = _CLINIC_DOCS[0][1]
_SERVICES = _CLINIC_DOCS[1][1]
_PRICING = _CLINIC_DOCS[2][1]


def _seed_clinic_kb(db, *, org: str, name: str = "Clinic FAQ") -> KnowledgeBase:
    """Seed a populated, correctly-scoped clinic KB embedded by the mock provider."""
    clear_cache()
    kb = KnowledgeBase(organization_id=org, name=name)
    db.add(kb)
    db.flush()
    for title, body in _CLINIC_DOCS:
        doc = Document(
            organization_id=org,
            knowledge_base_id=kb.id,
            title=title,
            source="text",
            language="en-IN",
            status=DocumentStatus.PENDING.value,
        )
        db.add(doc)
        db.flush()
        ingest_document(db, doc, body)  # default provider == mock (96 dims)
    db.commit()
    return kb


# ---------------------------------------------------------------------------
# Matched-provider equivalence — the exact chunk set the fix must reproduce.
# Captured from the UNFIXED code (mock ingest + mock retrieval, 96 dims).
#
# Rescored 2026-09-24, when each passage began to be embedded with its document title
# (ingest.embedding_text): "Services" in the vector of the services passage is the point. The
# ORDER for every query is unchanged from the original capture; the scores moved by at most 0.027.
# ---------------------------------------------------------------------------

_MATCHED_BASELINE: dict[str, list[tuple[str, float]]] = {
    "What is the clinic name?": [
        (_ABOUT, 0.635107),
        (_PRICING, 0.142857),
        (_SERVICES, 0.124274),
    ],
    "What dental services do you offer?": [
        (_SERVICES, 0.604040),
        (_ABOUT, 0.228665),
        (_PRICING, 0.154303),
    ],
    "How much is a root canal?": [
        (_PRICING, 0.385758),
        (_SERVICES, 0.335578),
        (_ABOUT, 0.171499),
    ],
}


@pytest.mark.parametrize("query", list(_MATCHED_BASELINE), ids=lambda q: q)
def test_matched_provider_retrieval_matches_baseline(db_session, monkeypatch, query):
    """With ingest and retrieval both mock, retrieve() returns the identical chunk set.

    The fix re-embeds the query with the KB's recorded provider; in the matched
    case that is still mock, so this exact baseline (ordered content + scores) must
    be reproduced after the fix. PASSES on unfixed code.
    """
    monkeypatch.setenv("VOICEOPS_EMBED_PROVIDER", "mock")
    kb = _seed_clinic_kb(db_session, org=_ORG_A)

    results = retrieve(
        db_session,
        organization_id=_ORG_A,
        knowledge_base_id=kb.id,
        query=query,
        use_cache=False,
    )

    expected = _MATCHED_BASELINE[query]
    # Exact ordered content set (deterministic mock embedding).
    assert [r.content for r in results] == [content for content, _ in expected]
    # Scores match the observed baseline (approx guards last-digit float noise).
    assert len(results) == len(expected)
    for r, (_, score) in zip(results, expected, strict=True):
        assert r.score == pytest.approx(score, rel=1e-4, abs=1e-6)
    # Every returned chunk stays scoped to org A + this KB.
    for r in results:
        row = db_session.get(DocumentChunk, r.chunk_id)
        assert row is not None
        assert row.organization_id == _ORG_A
        assert row.knowledge_base_id == kb.id


def test_matched_provider_retrieval_is_deterministic(db_session, monkeypatch):
    """Two identical retrievals return the identical ordered result (no hidden state)."""
    monkeypatch.setenv("VOICEOPS_EMBED_PROVIDER", "mock")
    kb = _seed_clinic_kb(db_session, org=_ORG_A)

    def _snapshot():
        return [
            (r.content, round(r.score, 6))
            for r in retrieve(
                db_session, organization_id=_ORG_A, knowledge_base_id=kb.id,
                query="What dental services do you offer?", use_cache=False,
            )
        ]

    assert _snapshot() == _snapshot()


# ---------------------------------------------------------------------------
# Genuinely-absent topic (Req 3.2) — covered by the gate, but no relevant chunk.
# These queries all pass is_knowledge_query (they contain "?") so retrieval RUNS,
# yet every chunk scores below min_score against the clinic KB, so retrieve()==[].
# Observed on the UNFIXED code with the deterministic mock embedding.
# ---------------------------------------------------------------------------

_ABSENT_QUERIES: list[str] = [
    "Are helicopters allowed here?",
    "Are helicopters permitted overhead?",
    "Were volcanoes erupting overnight?",
    "Are astronauts orbiting overhead?",
    "Are telescopes scanning galaxies?",
    "Are butterflies migrating southward?",
    "Are jellyfish glowing underwater?",
    "Were pirates sailing westward?",
    "Are meteors streaking overhead?",
    "Are hurricanes approaching quickly?",
    "Are geysers spraying skyward?",
    "Are comets approaching Jupiter?",
    "Are llamas grazing peacefully?",
    "Are icebergs drifting southward?",
    "Are dragons breathing fire?",
]


@pytest.mark.parametrize("query", _ABSENT_QUERIES, ids=lambda q: q)
def test_genuinely_absent_topic_returns_empty(db_session, monkeypatch, query):
    """A knowledge-gated question the KB does not answer returns [] (preserves 3.2)."""
    monkeypatch.setenv("VOICEOPS_EMBED_PROVIDER", "mock")
    kb = _seed_clinic_kb(db_session, org=_ORG_A)

    # It IS a knowledge query (gate does not skip it) — so retrieval actually runs...
    assert is_knowledge_query(query) is True
    # ...and still finds nothing relevant.
    results = retrieve(
        db_session, organization_id=_ORG_A, knowledge_base_id=kb.id,
        query=query, use_cache=False,
    )
    assert results == []


# ---------------------------------------------------------------------------
# Tenant/KB scoping (Req 3.4) — retrieval never leaks across org or KB.
# ---------------------------------------------------------------------------

_SCOPING_QUERIES: list[str] = [
    "What is the clinic name?",
    "What dental services do you offer?",
    "How much is a root canal?",
    "Do you accept insurance?",
    "What are your opening hours?",
]


@pytest.mark.parametrize("query", _SCOPING_QUERIES, ids=lambda q: q)
def test_retrieval_never_leaks_across_tenant_or_kb(db_session, monkeypatch, query):
    """For every query, retrieval stays hard-scoped to the caller's org + KB.

    Two orgs each own an identical clinic KB. Retrieval for org A / KB A returns
    only org-A/KB-A chunks; a mismatched org or KB returns nothing. PASSES on
    unfixed code (preserves Req 3.4).
    """
    monkeypatch.setenv("VOICEOPS_EMBED_PROVIDER", "mock")
    kb_a = _seed_clinic_kb(db_session, org=_ORG_A, name="A FAQ")
    kb_b = _seed_clinic_kb(db_session, org=_ORG_B, name="B FAQ")

    # Correctly scoped: any result belongs to org A + KB A only.
    res_a = retrieve(
        db_session, organization_id=_ORG_A, knowledge_base_id=kb_a.id,
        query=query, use_cache=False,
    )
    for r in res_a:
        row = db_session.get(DocumentChunk, r.chunk_id)
        assert row is not None
        assert row.organization_id == _ORG_A
        assert row.knowledge_base_id == kb_a.id

    # Wrong org for KB A -> nothing leaks.
    assert retrieve(
        db_session, organization_id=_ORG_B, knowledge_base_id=kb_a.id,
        query=query, use_cache=False,
    ) == []

    # Right org A but a KB owned by org B -> nothing leaks.
    assert retrieve(
        db_session, organization_id=_ORG_A, knowledge_base_id=kb_b.id,
        query=query, use_cache=False,
    ) == []


# ---------------------------------------------------------------------------
# Non-knowledge utterance gate (Req 3.5).
# ---------------------------------------------------------------------------

_NON_KNOWLEDGE_UTTERANCES: list[str] = [
    "okay",
    "yes please",
    "no thanks",
    "hmm",
    "sure",
    "thanks",
    "alright then",
]


@pytest.mark.parametrize("utterance", _NON_KNOWLEDGE_UTTERANCES, ids=lambda u: u)
def test_non_knowledge_utterance_is_not_gated_for_retrieval(utterance):
    """Non-knowledge utterances are classified as non-queries (preserves 3.5)."""
    assert is_knowledge_query(utterance) is False


def _signed_search(client, payload: dict):
    """POST a signed request to the internal knowledge-search endpoint.

    Uses sub-second repr(time.time()) so each signature is unique (the endpoint's
    replay cache is a module-level singleton shared across tests).
    """
    body = json.dumps(payload).encode()
    ts = repr(time.time())
    sig = compute_signature(get_settings().internal_event_secret, ts, body)
    return client.post(
        "/internal/knowledge/search",
        content=body,
        headers={"Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts},
    )


def test_search_endpoint_skips_retrieval_for_non_knowledge_utterance(client, monkeypatch):
    """The signed endpoint returns {"chunks": []} for "okay" WITHOUT running retrieve().

    retrieve() is patched to blow up if called, proving the gate short-circuits
    before retrieval (preserves Req 3.5). PASSES on unfixed code.
    """
    import app.routers.events as events_mod

    def _must_not_run(*args, **kwargs):
        raise AssertionError("retrieve() must not run for a non-knowledge utterance")

    monkeypatch.setattr(events_mod, "retrieve", _must_not_run)

    resp = _signed_search(
        client,
        {"organization_id": _ORG_A, "knowledge_base_id": "kb-anything", "query": "okay", "top_k": 3},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"chunks": []}


# ---------------------------------------------------------------------------
# Backend failure (Req 3.6, control-plane side) — a genuine failure is NOT
# masked as a silent empty result; it surfaces as an error so the caller-facing
# path (RagClient -> worker except branch) can degrade gracefully.
# ---------------------------------------------------------------------------

def test_search_endpoint_propagates_backend_failure(client, monkeypatch):
    """When retrieve() genuinely fails, the endpoint errors (it does not return []).

    This preserves the distinction between "backend failed" (an error the runtime
    turns into a graceful deflection) and "topic absent" (a legitimate empty
    result). PASSES on unfixed code.
    """
    import app.routers.events as events_mod

    def _backend_down(*args, **kwargs):
        raise RuntimeError("knowledge backend unavailable")

    monkeypatch.setattr(events_mod, "retrieve", _backend_down)

    with pytest.raises(RuntimeError):
        _signed_search(
            client,
            {
                "organization_id": _ORG_A,
                "knowledge_base_id": "kb-anything",
                "query": "What are your opening hours?",
                "top_k": 3,
            },
        )
