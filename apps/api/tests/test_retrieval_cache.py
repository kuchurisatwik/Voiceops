"""Retrieval cache scoping + invalidation, and per-process embedding-provider reuse."""
import json
import time

import pytest

from app.config import get_settings
from app.knowledge import retrieve as retrieve_mod
from app.knowledge.embeddings import (
    GeminiEmbedding,
    LocalEmbedding,
    MockEmbedding,
    clear_provider_cache,
    default_embedding_provider,
    provider_from_name,
)
from app.knowledge.ingest import ingest_document
from app.knowledge.retrieve import clear_cache, invalidate_cache, retrieve
from app.models import Document, DocumentStatus, KnowledgeBase
from app.webhooks import compute_signature

_A_TEXT = ("Apex Dental Clinic: the clinic does offer root canal treatment and dental implants. "
           "A root canal costs 8000 rupees.")
_B_TEXT = ("Bright Eyes Optical: the clinic does offer eye tests and contact lenses. "
           "An eye test costs 500 rupees.")
_QUERY = "what does the clinic offer?"


def _seed(db, org, text, kb=None):
    if kb is None:
        kb = KnowledgeBase(organization_id=org, name=f"{org} KB")
        db.add(kb)
        db.flush()
    doc = Document(organization_id=org, knowledge_base_id=kb.id, title="Info", source="text",
                   status=DocumentStatus.PENDING.value)
    db.add(doc)
    db.commit()
    ingest_document(db, doc, text)
    return kb


class _CountingEmbedder:
    name, dim = "mock", 96

    def __init__(self) -> None:
        self.calls = 0
        self._inner = MockEmbedding()

    def embed(self, text):
        self.calls += 1
        return self._inner.embed(text)


@pytest.fixture(autouse=True)
def _fresh_caches():
    clear_cache()
    clear_provider_cache()
    yield
    clear_cache()
    clear_provider_cache()


# --- Cache scoping -------------------------------------------------------------------

def test_cache_is_keyed_by_org_kb_top_k_and_normalised_query(db_session):
    kb_a = _seed(db_session, "org-a", _A_TEXT)
    kb_b = _seed(db_session, "org-b", _B_TEXT)

    a1 = retrieve(db_session, organization_id="org-a", knowledge_base_id=kb_a.id, query=_QUERY)
    b1 = retrieve(db_session, organization_id="org-b", knowledge_base_id=kb_b.id, query=_QUERY)
    assert a1 and b1
    assert "root canal" in a1[0].content.lower() and "eye" in b1[0].content.lower()
    assert {c.chunk_id for c in a1}.isdisjoint({c.chunk_id for c in b1})

    # Same question, whitespace/case differences -> served from the cache (same object)...
    same = retrieve(db_session, organization_id="org-a", knowledge_base_id=kb_a.id,
                    query="  WHAT does the clinic offer? ")
    assert same is a1
    # ...but never the other tenant's entry, even for its own KB id.
    assert retrieve(db_session, organization_id="org-b", knowledge_base_id=kb_a.id, query=_QUERY) == []
    # A different top_k is a different key.
    assert retrieve(db_session, organization_id="org-a", knowledge_base_id=kb_a.id, query=_QUERY, top_k=1) is not a1


def test_cache_entries_are_invalidated_when_a_kb_changes(db_session):
    kb = _seed(db_session, "org-a", _A_TEXT)
    before = retrieve(db_session, organization_id="org-a", knowledge_base_id=kb.id, query="do you offer braces?")
    assert not any("braces" in c.content.lower() for c in before)
    _seed(db_session, "org-a", "We also offer metal braces and clear aligners for teenagers.", kb=kb)
    after = retrieve(db_session, organization_id="org-a", knowledge_base_id=kb.id, query="do you offer braces?")
    assert after is not before and any("braces" in c.content.lower() for c in after)

    # Explicit invalidation drops only the named tenant/KB.
    other = _seed(db_session, "org-b", _B_TEXT)
    cached_b = retrieve(db_session, organization_id="org-b", knowledge_base_id=other.id, query=_QUERY)
    assert invalidate_cache("org-a", kb.id) >= 1
    assert retrieve(db_session, organization_id="org-b", knowledge_base_id=other.id, query=_QUERY) is cached_b
    fresh = retrieve(db_session, organization_id="org-a", knowledge_base_id=kb.id, query="do you offer braces?")
    assert fresh is not after


def test_cache_is_bounded(db_session):
    small = retrieve_mod._Cache(max_entries=2)
    for i in range(5):
        small.put(small.key("org", "kb", f"q{i}"), [])
    assert len(small) == 2 and small.get(small.key("org", "kb", "q0")) is None
    assert small.get(small.key("org", "kb", "q4")) == []


# --- Signed endpoint uses the cache, scoped per tenant ------------------------------------

def _signed_search(client, payload):
    body = json.dumps(payload).encode()
    ts = repr(time.time())
    sig = compute_signature(get_settings().internal_event_secret, ts, body)
    return client.post("/internal/knowledge/search", content=body,
                       headers={"Content-Type": "application/json", "X-Signature": sig, "X-Timestamp": ts})


def test_internal_search_caches_per_tenant(client, monkeypatch):
    session = client.app.state.session_factory()
    try:
        kb_a = _seed(session, "org-a", _A_TEXT)
        kb_b = _seed(session, "org-b", _B_TEXT)
        kb_a_id, kb_b_id = kb_a.id, kb_b.id
    finally:
        session.close()
    clear_cache()
    counter = _CountingEmbedder()
    monkeypatch.setattr(retrieve_mod, "provider_from_name", lambda name: counter)

    first = _signed_search(client, {"organization_id": "org-a", "knowledge_base_id": kb_a_id, "query": _QUERY})
    assert first.status_code == 200 and "root canal" in first.json()["chunks"][0]["content"].lower()
    assert counter.calls == 1
    repeat = _signed_search(client, {"organization_id": "org-a", "knowledge_base_id": kb_a_id, "query": _QUERY})
    assert repeat.json() == first.json() and counter.calls == 1  # cache hit: no re-embedding
    other = _signed_search(client, {"organization_id": "org-b", "knowledge_base_id": kb_b_id, "query": _QUERY})
    assert "eye" in other.json()["chunks"][0]["content"].lower() and counter.calls == 2
    # Tenant B can never read tenant A's cached chunks by naming A's knowledge base.
    assert _signed_search(client, {"organization_id": "org-b", "knowledge_base_id": kb_a_id,
                                   "query": _QUERY}).json() == {"chunks": []}


# --- Provider reuse -----------------------------------------------------------------------

def test_provider_from_name_returns_the_same_instance_per_process(monkeypatch):
    mock = provider_from_name("mock")
    assert mock is provider_from_name("mock") and isinstance(mock, MockEmbedding)
    assert provider_from_name("") is mock and provider_from_name("unknown") is mock

    local = provider_from_name("local")
    assert local is provider_from_name("local") and isinstance(local, LocalEmbedding) and local._model is None

    monkeypatch.setenv("GEMINI_API_KEY", "key-one")
    gem = provider_from_name("gemini")
    assert isinstance(gem, GeminiEmbedding) and provider_from_name("gemini") is gem
    # A rotated key builds a fresh client; a missing key still fails loudly, never a stale client.
    monkeypatch.setenv("GEMINI_API_KEY", "key-two")
    assert provider_from_name("gemini") is not gem
    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        provider_from_name("gemini")


def test_default_embedding_provider_reuses_the_cached_instance(monkeypatch):
    monkeypatch.setenv("VOICEOPS_EMBED_PROVIDER", "mock")
    assert default_embedding_provider() is default_embedding_provider() is provider_from_name("mock")


def test_local_model_is_loaded_once_even_under_concurrency(monkeypatch):
    loads = []

    class _Vec(list):
        def tolist(self):
            return [0.0] * 384

    class FakeSentenceTransformer:
        def __init__(self, name):
            loads.append(name)
            time.sleep(0.05)

        def encode(self, text, normalize_embeddings=True):
            return _Vec()

    import sys
    import threading
    import types

    fake_module = types.ModuleType("sentence_transformers")
    fake_module.SentenceTransformer = FakeSentenceTransformer
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_module)

    local = provider_from_name("local")
    threads = [threading.Thread(target=lambda: local.embed("hello")) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert loads == [LocalEmbedding._MODEL_NAME]
