"""Unit tests for the embedding-provider binding fix — clinic-info-lookup-empty-transfer-fix (Task 4).

These are permanent unit tests for the primitives introduced by the fix (design
"Fix Implementation" + "Testing Strategy -> Unit Tests"). They pin the behaviour of the
individual functions the fix relies on, complementing the exploration test
(``test_knowledge_provider_mismatch_bug.py``) and the preservation suite
(``test_knowledge_preservation.py``):

  * ``provider_from_name`` rebuilds the exact provider recorded on a knowledge base
    (name + dimension) and enforces the Gemini API-key requirement.
  * ``ingest_document`` records the KB's ``embed_provider`` / ``embed_dim`` on first ingest,
    keeps them stable on a matched re-ingest, and refuses a conflicting-provider re-ingest
    (ERROR status, existing chunks preserved).
  * ``retrieve`` binds the query embedder to the KB's recorded provider, so it returns
    relevant chunks even when the ambient ``VOICEOPS_EMBED_PROVIDER`` differs, and raises
    ``EmbeddingDimensionMismatch`` (with a logged diagnostic) on an irreconcilable
    legacy-KB dimension mismatch instead of silently returning [].
  * ``cosine_similarity`` keeps its numeric contract for equal-length vectors.

The ``local`` and ``gemini`` providers are only ever *constructed* here (type/name/dim
assertions) — never invoked — so no ~400 MB sentence-transformers download and no network
call happen during the test run.

Validates: Requirements 2.1, 2.2, 2.3, 2.4, 3.4, 3.6
"""
from __future__ import annotations

import logging

import pytest

from app.knowledge.embeddings import (
    EmbeddingDimensionMismatch,
    GeminiEmbedding,
    LocalEmbedding,
    MockEmbedding,
    cosine_similarity,
    provider_from_name,
)
from app.knowledge.ingest import ingest_document
from app.knowledge.retrieve import clear_cache, retrieve
from app.models import Document, DocumentChunk, DocumentStatus, KnowledgeBase

_ORG = "org-binding"

# One document per covered question, keyword-rich so a matched-provider mock retrieval
# clears min_score (mirrors the seed data used by the exploration/preservation suites).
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
]


def _kb(db, *, org: str = _ORG, name: str = "Clinic FAQ") -> KnowledgeBase:
    kb = KnowledgeBase(organization_id=org, name=name)
    db.add(kb)
    db.flush()
    return kb


def _doc(db, kb: KnowledgeBase, *, title: str, org: str = _ORG) -> Document:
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
    return doc


def _seed_clinic_kb(db, *, org: str = _ORG, embedder=None) -> KnowledgeBase:
    """Seed a populated, correctly-scoped clinic KB. Defaults to the mock provider (96 dims)."""
    clear_cache()
    kb = _kb(db, org=org)
    for title, body in _CLINIC_DOCS:
        doc = _doc(db, kb, title=title, org=org)
        ingest_document(db, doc, body, embedder=embedder)
    db.commit()
    db.refresh(kb)
    return kb


# ---------------------------------------------------------------------------
# provider_from_name — reconstruct the exact provider recorded on a KB.
# ---------------------------------------------------------------------------

def test_provider_from_name_mock_returns_mock_provider_dim_96():
    p = provider_from_name("mock")
    assert isinstance(p, MockEmbedding)
    assert p.name == "mock"
    assert p.dim == 96


def test_provider_from_name_local_returns_local_provider_dim_384_without_loading_model():
    # Construct only — do NOT call .embed(), which would download the ~400 MB model.
    p = provider_from_name("local")
    assert isinstance(p, LocalEmbedding)
    assert p.name == "local"
    assert p.dim == 384
    # The heavy model must stay lazy (unloaded) after mere construction.
    assert p._model is None


def test_provider_from_name_gemini_without_api_key_raises_clear_value_error(monkeypatch):
    # Ensure the key is genuinely absent for this assertion.
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        provider_from_name("gemini")


def test_provider_from_name_gemini_empty_api_key_raises(monkeypatch):
    # An empty (but present) env var is treated the same as missing.
    monkeypatch.setenv("GEMINI_API_KEY", "")
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        provider_from_name("gemini")


def test_provider_from_name_gemini_with_api_key_returns_gemini_provider_dim_768(monkeypatch):
    # Construct only — no network call is made until .embed() is invoked.
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key-for-construction-only")
    p = provider_from_name("gemini")
    assert isinstance(p, GeminiEmbedding)
    assert p.name == "gemini"
    assert p.dim == 768


# ---------------------------------------------------------------------------
# ingest_document — records the KB's embed_provider / embed_dim (source of truth).
# ---------------------------------------------------------------------------

def test_ingest_records_kb_embed_provider_and_dim(db_session):
    kb = _kb(db_session)
    doc = _doc(db_session, kb, title="About")
    ingest_document(db_session, doc, _CLINIC_DOCS[0][1])  # default provider == mock
    db_session.refresh(kb)

    assert doc.status == DocumentStatus.READY.value
    assert kb.embed_provider == "mock"
    assert kb.embed_dim == 96


def test_ingest_matched_reingest_keeps_recorded_provider(db_session):
    kb = _kb(db_session)
    doc = _doc(db_session, kb, title="About")
    ingest_document(db_session, doc, _CLINIC_DOCS[0][1])
    ingest_document(db_session, doc, "Updated clinic details, still embedded by mock.")
    db_session.refresh(kb)

    assert doc.status == DocumentStatus.READY.value
    assert (kb.embed_provider, kb.embed_dim) == ("mock", 96)


def test_ingest_conflicting_provider_errors_and_preserves_existing_chunks(db_session):
    """A re-ingest with a different provider is refused (ERROR) and must not delete chunks.

    The conflict check runs BEFORE the destructive re-index delete, so the document's
    existing (correctly-embedded) chunks survive a rejected conflicting ingest.
    """
    kb = _kb(db_session)
    doc = _doc(db_session, kb, title="About")
    ingest_document(db_session, doc, _CLINIC_DOCS[0][1])  # mock / 96
    original_count = doc.chunk_count
    original_ids = {
        c.id
        for c in db_session.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).all()
    }
    assert original_count > 0

    # Same provider name ("mock") but a different dimension (768) is a genuine conflict.
    ingest_document(db_session, doc, "Some new content", embedder=MockEmbedding(dim=768))
    db_session.refresh(kb)

    assert doc.status == DocumentStatus.ERROR.value
    assert doc.error is not None and "embed_provider_mismatch" in doc.error
    # KB source-of-truth is untouched by the rejected conflict.
    assert (kb.embed_provider, kb.embed_dim) == ("mock", 96)
    # Existing chunks were NOT deleted or corrupted by the rejected ingest.
    surviving = db_session.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).all()
    assert {c.id for c in surviving} == original_ids
    assert len(surviving) == original_count


# ---------------------------------------------------------------------------
# retrieve — binds the query embedder to the KB's recorded provider.
# ---------------------------------------------------------------------------

def test_retrieve_uses_kb_recorded_provider_despite_different_ambient_provider(
    db_session, monkeypatch
):
    """retrieve() returns relevant chunks even when the ambient default provider differs.

    The KB was seeded by mock (96 dims). We force the retrieve module's ambient default to
    a DIFFERENT-dimension provider (768). Because retrieval binds to the KB's recorded
    provider via ``provider_from_name``, the query is still embedded at 96 dims and matches
    the stored chunks — so a covered question returns relevant content instead of []. If
    retrieval had (incorrectly) used the ambient 768-dim default, this would raise
    EmbeddingDimensionMismatch instead of returning content.
    """
    kb = _seed_clinic_kb(db_session)  # recorded provider == mock / 96
    assert (kb.embed_provider, kb.embed_dim) == ("mock", 96)

    # Ambient/default provider drifts to a different dimension (simulates VOICEOPS_EMBED_PROVIDER
    # being set to a different provider on the serving process).
    monkeypatch.setattr(
        "app.knowledge.retrieve.default_embedding_provider",
        lambda: MockEmbedding(dim=768),
    )

    results = retrieve(
        db_session,
        organization_id=_ORG,
        knowledge_base_id=kb.id,
        query="What dental services do you offer?",
        use_cache=False,
    )

    assert results, "retrieve() should return content using the KB's recorded provider"
    joined = " ".join(r.content.lower() for r in results)
    assert "services" in joined
    # Stays tenant/KB scoped (Req 3.4).
    for r in results:
        row = db_session.get(DocumentChunk, r.chunk_id)
        assert row is not None
        assert row.organization_id == _ORG
        assert row.knowledge_base_id == kb.id


def test_retrieve_raises_dimension_mismatch_on_legacy_kb(db_session, monkeypatch, caplog):
    """A legacy KB (no recorded provider) with an irreconcilable dim mismatch fails loud.

    Stored chunks are 96-dim (mock). We null out the KB's recorded provider to simulate a
    legacy KB ingested before the fix, then force the ambient default to a 768-dim provider.
    The legacy fallback embeds the query at 768, which cannot be reconciled with the 96-dim
    chunks — retrieve() raises EmbeddingDimensionMismatch (and logs the KB id + both dims)
    instead of letting cosine_similarity silently return 0.0.
    """
    kb = _seed_clinic_kb(db_session)  # 96-dim mock chunks
    # Simulate a legacy KB: no recorded provider -> retrieval takes the ambient fallback.
    kb.embed_provider = None
    kb.embed_dim = None
    db_session.commit()

    monkeypatch.setattr(
        "app.knowledge.retrieve.default_embedding_provider",
        lambda: MockEmbedding(dim=768),
    )

    clear_cache()
    with caplog.at_level(logging.ERROR, logger="app.knowledge.retrieve"):
        with pytest.raises(EmbeddingDimensionMismatch):
            retrieve(
                db_session,
                organization_id=_ORG,
                knowledge_base_id=kb.id,
                query="What is the clinic name?",
                use_cache=False,
            )

    # The diagnostic names the KB and both dimensions (query 768 vs stored 96).
    assert "dimension mismatch" in caplog.text.lower()
    assert kb.id in caplog.text
    assert "768" in caplog.text
    assert "96" in caplog.text


# ---------------------------------------------------------------------------
# cosine_similarity — numeric contract for equal-length vectors is unchanged.
# ---------------------------------------------------------------------------

def test_cosine_similarity_identical_normalized_vectors_is_one():
    v = [0.6, 0.8]  # already L2-normalised (0.36 + 0.64 == 1.0)
    assert cosine_similarity(v, v) == pytest.approx(1.0)


def test_cosine_similarity_orthogonal_vectors_is_zero():
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


def test_cosine_similarity_known_intermediate_value():
    # angle between [1,0] and [1,1] is 45deg -> cos == 1/sqrt(2) ~= 0.70710678
    assert cosine_similarity([1.0, 0.0], [1.0, 1.0]) == pytest.approx(0.7071067811865476)


def test_cosine_similarity_opposite_vectors_is_negative_one():
    assert cosine_similarity([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(-1.0)
