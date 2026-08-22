"""RAG ingestion + retrieval (R3, 05-ai/rag-architecture)."""
from app.knowledge.embeddings import MockEmbedding, cosine_similarity
from app.knowledge.ingest import chunk_text, clean_text, ingest_document
from app.knowledge.retrieve import clear_cache, is_knowledge_query, retrieve
from app.models import Document, DocumentChunk, DocumentStatus, KnowledgeBase

_POLICY = (
    "Our cancellation policy allows free cancellation up to 24 hours before the "
    "appointment. Refunds are processed within five business days. "
    "We accept most major insurance providers. "
    "Please bring a valid photo ID and your insurance card to your visit."
)


def _kb_and_doc(db, org="org-1", language="en-IN"):
    kb = KnowledgeBase(organization_id=org, name="Clinic FAQ")
    db.add(kb)
    db.flush()
    doc = Document(organization_id=org, knowledge_base_id=kb.id, title="Policies",
                   source="text", language=language, status=DocumentStatus.PENDING.value)
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return kb, doc


# --- Embeddings + cleaning + chunking --------------------------------------

def test_embedding_similar_text_scores_higher():
    e = MockEmbedding()
    q = e.embed("what is your refund policy")
    close = e.embed("refunds are processed within five business days")
    far = e.embed("the weather in the mountains is cold")
    assert cosine_similarity(q, close) > cosine_similarity(q, far)


def test_clean_and_chunk():
    assert clean_text("a\r\n\r\n\r\nb   c") == "a\n\nb c"
    chunks = chunk_text(_POLICY, max_chars=80)
    assert len(chunks) >= 2
    assert all(len(c) <= 120 for c in chunks)  # roughly bounded by max_chars


# --- Ingestion --------------------------------------------------------------

def test_ingest_creates_ready_document_with_chunks(db_session):
    _, doc = _kb_and_doc(db_session)
    ingest_document(db_session, doc, _POLICY)
    assert doc.status == DocumentStatus.READY.value
    assert doc.chunk_count > 0
    chunks = db_session.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).all()
    assert len(chunks) == doc.chunk_count
    assert all(c.embedding_json for c in chunks)


def test_ingest_empty_document_errors(db_session):
    _, doc = _kb_and_doc(db_session)
    ingest_document(db_session, doc, "   \n\n  ")
    assert doc.status == DocumentStatus.ERROR.value
    assert doc.error == "no_content_after_cleaning"


def test_reingest_replaces_chunks(db_session):
    _, doc = _kb_and_doc(db_session)
    ingest_document(db_session, doc, _POLICY)
    first = doc.chunk_count
    ingest_document(db_session, doc, "Short new content about parking availability.")
    remaining = db_session.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).count()
    assert remaining == doc.chunk_count
    assert doc.chunk_count != first or remaining >= 1


# --- Relevance gate ---------------------------------------------------------

def test_relevance_gate():
    assert is_knowledge_query("what is your refund policy?") is True
    assert is_knowledge_query("do you accept insurance") is True
    assert is_knowledge_query("okay") is False
    assert is_knowledge_query("yes please") is False


# --- Retrieval --------------------------------------------------------------

def test_retrieval_returns_relevant_chunk(db_session):
    clear_cache()
    _, doc = _kb_and_doc(db_session)
    ingest_document(db_session, doc, _POLICY)
    results = retrieve(db_session, organization_id="org-1", knowledge_base_id=doc.knowledge_base_id,
                       query="what is your refund policy", use_cache=False)
    assert results
    assert "refund" in results[0].content.lower()


def test_retrieval_is_tenant_scoped(db_session):
    clear_cache()
    _, doc = _kb_and_doc(db_session, org="org-1")
    ingest_document(db_session, doc, _POLICY)
    # A different tenant retrieves nothing from org-1's knowledge base.
    results = retrieve(db_session, organization_id="org-2", knowledge_base_id=doc.knowledge_base_id,
                       query="refund policy", use_cache=False)
    assert results == []


def test_retrieval_cache_returns_same_result(db_session):
    clear_cache()
    _, doc = _kb_and_doc(db_session)
    ingest_document(db_session, doc, _POLICY)
    kb = doc.knowledge_base_id
    first = retrieve(db_session, organization_id="org-1", knowledge_base_id=kb, query="insurance accepted?")
    second = retrieve(db_session, organization_id="org-1", knowledge_base_id=kb, query="insurance accepted?")
    assert first is second  # served from cache (same object)
