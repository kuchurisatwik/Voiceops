"""Bug condition exploration test — clinic-info-lookup-empty-transfer-fix.

Property 1 (Bug Condition): Answerable questions return empty on provider/dimension
mismatch.

WHY THIS TEST EXISTS
--------------------
The voice receptionist transfers callers to a human when asked routine questions the
clinic knowledge base can actually answer (clinic name, services, pricing). The confirmed
root cause (see design.md): the stored chunks and the query are embedded by two
*independently selected* providers. When those providers differ, their vectors have
different lengths (mock = 96, local = 384, gemini = 768). ``cosine_similarity`` silently
returns ``0.0`` for any length mismatch, so every chunk scores ``0.0``, every score falls
below ``min_score`` (0.05), and ``retrieve()`` returns ``[]`` — indistinguishable from
"the knowledge base has no relevant content".

WHAT THIS TEST ASSERTS
----------------------
This is an *exploratory* bug-condition test written BEFORE the fix. It encodes the
Expected Behavior (design ``expectedBehavior``): for a covered question against a
populated, correctly-scoped knowledge base, ``retrieve()`` MUST return a NON-empty,
relevant, tenant/KB-scoped result.

  * ``test_bug_mismatch_returns_empty_for_answerable_questions`` — the core Bug-Condition
    property. It MUST FAIL on the current (unfixed) code: retrieval returns ``[]`` for
    answerable questions when the query and stored chunks were embedded at different
    dimensions. That failure CONFIRMS the bug. After the fix (task 3.5) this same test
    passes.
  * ``test_cosine_similarity_silently_zero_on_dimension_mismatch`` — documents the
    silent-zero masking defect directly. PASSES on unfixed code.
  * ``test_matched_provider_control_returns_content`` — matched-provider control. PASSES
    on unfixed code, proving ``min_score`` is not the culprit when providers agree.

REPRODUCTION STRATEGY
---------------------
Chunks are ingested with the mock provider (96 dims). To simulate the retrieval-time
provider drift that the root cause describes ("both read ``VOICEOPS_EMBED_PROVIDER`` from
the ambient environment, with no binding between the two"), we monkeypatch ONLY
``app.knowledge.retrieve.default_embedding_provider`` to return a different-dimension mock
embedder. This is exactly the ambient-provider call the later fix replaces with the KB's
recorded provider, so the same test validates the fix once it lands.

Validates: Requirements 1.1, 1.2, 1.3, 1.4
"""
from __future__ import annotations

import pytest

from app.knowledge.embeddings import MockEmbedding, cosine_similarity
from app.knowledge.ingest import ingest_document
from app.knowledge.retrieve import clear_cache, retrieve
from app.models import Document, DocumentChunk, DocumentStatus, KnowledgeBase

# --- Fixtures / seed data ---------------------------------------------------

_ORG = "org-mismatch"

# Keyword-rich clinic content (mirrors the real seed_demo_clinic.py documents). Each
# document strongly overlaps one covered question so that WHEN providers match the mock
# cosine score comfortably clears ``min_score`` (0.05) — see the matched-provider control.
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

# Covered questions (design "Examples") paired with a distinctive keyword that a relevant
# chunk must contain. This is the concrete input space the scoped property generalises over.
_COVERED_QUESTIONS: list[tuple[str, str]] = [
    ("What is the clinic name?", "clinic"),
    ("What dental services do you offer?", "services"),
    ("How much is a root canal?", "canal"),
]

# The mismatched query dimensions to generalise over: local (384) and gemini (768) while
# the stored chunks are mock (96).
_MISMATCH_DIMS: list[int] = [384, 768]


def _seed_clinic_kb(db) -> KnowledgeBase:
    """Seed a populated, correctly-scoped clinic KB embedded by the mock provider (96 dims)."""
    clear_cache()
    kb = KnowledgeBase(organization_id=_ORG, name="Clinic FAQ")
    db.add(kb)
    db.flush()
    for title, body in _CLINIC_DOCS:
        doc = Document(
            organization_id=_ORG,
            knowledge_base_id=kb.id,
            title=title,
            source="text",
            language="en-IN",
            status=DocumentStatus.PENDING.value,
        )
        db.add(doc)
        db.flush()
        # No explicit embedder: ingest uses default_embedding_provider() == mock (96 dims),
        # matching the design's isBugCondition setup.
        ingest_document(db, doc, body)
    db.commit()
    return kb


# --- Property 1: Bug Condition (MUST FAIL on unfixed code) ------------------

@pytest.mark.parametrize("mismatch_dim", _MISMATCH_DIMS, ids=lambda d: f"query{d}d")
@pytest.mark.parametrize("question,keyword", _COVERED_QUESTIONS, ids=lambda q: q if isinstance(q, str) else q)
def test_bug_mismatch_returns_empty_for_answerable_questions(
    db_session, monkeypatch, mismatch_dim, question, keyword
):
    """For all covered questions, retrieve() SHALL return a non-empty, relevant, scoped result.

    EXPECTED on UNFIXED code: this assertion FAILS because retrieve() returns [] — the
    query (mismatch_dim) and stored chunks (96) have different lengths, cosine_similarity
    returns 0.0 for every chunk, and all scores fall below min_score. The failure confirms
    the bug (design isBugCondition == true, expectedBehavior violated).
    """
    # Ingest happens with the mock provider (96 dims) via the ingest module's own default.
    monkeypatch.setenv("VOICEOPS_EMBED_PROVIDER", "mock")
    kb = _seed_clinic_kb(db_session)

    # Simulate the retrieval-time provider drift that is the root cause: the server serving
    # retrieval resolves default_embedding_provider() to a *different* dimension than the
    # one that seeded the KB. Patch ONLY the retrieve module's binding.
    monkeypatch.setattr(
        "app.knowledge.retrieve.default_embedding_provider",
        lambda: MockEmbedding(dim=mismatch_dim),
    )

    results = retrieve(
        db_session,
        organization_id=_ORG,
        knowledge_base_id=kb.id,
        query=question,
        use_cache=False,
    )

    # expectedBehavior: NON-empty result.
    assert results, (
        f"BUG: retrieve({question!r}) returned [] with 96-dim chunks and a "
        f"{mismatch_dim}-dim query, even though a relevant chunk exists in the KB."
    )
    # expectedBehavior: contains a relevant chunk.
    joined = " ".join(r.content.lower() for r in results)
    assert keyword in joined, (
        f"BUG: retrieve({question!r}) returned chunks with no {keyword!r} content: {joined!r}"
    )
    # expectedBehavior: every returned chunk stays tenant/KB scoped.
    for r in results:
        row = db_session.get(DocumentChunk, r.chunk_id)
        assert row is not None
        assert row.organization_id == _ORG
        assert row.knowledge_base_id == kb.id


# --- Masking defect: cosine silently returns 0.0 (PASSES on unfixed code) ---

@pytest.mark.parametrize("mismatch_dim", _MISMATCH_DIMS, ids=lambda d: f"{d}d")
@pytest.mark.parametrize("question,_keyword", _COVERED_QUESTIONS, ids=lambda q: q if isinstance(q, str) else q)
def test_cosine_similarity_silently_zero_on_dimension_mismatch(mismatch_dim, question, _keyword):
    """Documents the silent-zero root cause: cosine_similarity(768/384-dim, 96-dim) == 0.0.

    This is the masking defect that turns a configuration error into a phantom
    "no content found". It PASSES on unfixed code (documenting the flaw) and the fix does
    not change cosine_similarity's numeric contract for unequal-length vectors.
    """
    vec_stored = MockEmbedding(dim=96).embed(question)
    vec_query = MockEmbedding(dim=mismatch_dim).embed(question)

    assert len(vec_stored) == 96
    assert len(vec_query) == mismatch_dim
    assert cosine_similarity(vec_query, vec_stored) == 0.0


# --- Matched-provider control (PASSES on unfixed code) ----------------------

@pytest.mark.parametrize("question,keyword", _COVERED_QUESTIONS, ids=lambda q: q if isinstance(q, str) else q)
def test_matched_provider_control_returns_content(db_session, monkeypatch, question, keyword):
    """Control: when chunks and query both use mock (96 dims), retrieve() is non-empty.

    Proves min_score (0.05) is NOT the culprit — a covered question comfortably clears the
    threshold once the providers agree. PASSES on unfixed code.
    """
    monkeypatch.setenv("VOICEOPS_EMBED_PROVIDER", "mock")
    kb = _seed_clinic_kb(db_session)

    # Matched provider: retrieval also embeds with mock (96 dims).
    monkeypatch.setattr(
        "app.knowledge.retrieve.default_embedding_provider",
        lambda: MockEmbedding(dim=96),
    )

    results = retrieve(
        db_session,
        organization_id=_ORG,
        knowledge_base_id=kb.id,
        query=question,
        use_cache=False,
    )

    assert results, f"control: retrieve({question!r}) should be non-empty when providers match"
    joined = " ".join(r.content.lower() for r in results)
    assert keyword in joined
