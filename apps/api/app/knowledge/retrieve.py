"""Retrieval: relevance gate -> embed query -> minimum chunks -> bounded context.

RAG is strategy 4 (ADR-0004) and is NOT run on every turn: ``is_knowledge_query``
gates it so only knowledge-style questions trigger retrieval. Retrieval is
strictly tenant/agent/KB scoped. Results are the minimum top-k, capped for a
bounded context window. Repeated queries are served from a bounded per-process
cache keyed by (organization, knowledge base, top_k, normalised query) that is
invalidated whenever a knowledge base's documents change.
"""
from __future__ import annotations

import json
import logging
import threading
from collections import OrderedDict
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.knowledge.embeddings import (
    EmbeddingDimensionMismatch,
    EmbeddingProvider,
    cosine_similarity,
    default_embedding_provider,
    provider_from_name,
)
from app.models import DocumentChunk, KnowledgeBase

logger = logging.getLogger(__name__)

# Lightweight relevance gate: knowledge-style intents. Multilingual (ADR-0001).
_KNOWLEDGE_HINTS = (
    "policy", "cancel", "refund", "insurance", "cost", "price", "charge", "fee",
    "document", "bring", "prepare", "service", "treatment", "offer", "available",
    "how", "what", "why", "which", "do you", "can i", "kya", "kaise", "enti", "ela",
)

_CACHE_MAX_ENTRIES = 2048


@dataclass
class RetrievedChunk:
    chunk_id: str
    document_id: str
    content: str
    score: float


def is_knowledge_query(text: str) -> bool:
    """Cheap gate: is this a knowledge-style question worth retrieving for?"""
    low = f" {text.lower().strip()} "
    if "?" in text:
        return True
    return any(hint in low for hint in _KNOWLEDGE_HINTS)


class _Cache:
    """Bounded (LRU) per-process retrieval cache.

    Keys carry the tenant and knowledge base, so two organizations asking the same
    question can never see each other's chunks, and ``top_k`` so a wider request is
    never answered from a narrower cached one.
    """

    def __init__(self, max_entries: int = _CACHE_MAX_ENTRIES) -> None:
        self._store: OrderedDict[tuple[str, str, int, str], list[RetrievedChunk]] = OrderedDict()
        self._max = max_entries
        self._lock = threading.Lock()

    @staticmethod
    def key(org: str, kb: str, query: str, top_k: int = 3) -> tuple[str, str, int, str]:
        return (org, kb, int(top_k), " ".join(query.lower().split()))

    def get(self, k):
        with self._lock:
            value = self._store.get(k)
            if value is not None:
                self._store.move_to_end(k)
            return value

    def put(self, k, v) -> None:
        with self._lock:
            self._store[k] = v
            self._store.move_to_end(k)
            while len(self._store) > self._max:
                self._store.popitem(last=False)

    def invalidate(self, org: str, kb: str | None = None) -> int:
        with self._lock:
            doomed = [k for k in self._store if k[0] == org and (kb is None or k[1] == kb)]
            for k in doomed:
                del self._store[k]
            return len(doomed)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def __len__(self) -> int:
        return len(self._store)


_cache = _Cache()


def _resolve_query_embedder(
    db: Session, *, organization_id: str, knowledge_base_id: str
) -> EmbeddingProvider:
    """Pick the embedder for the *query* so it matches the stored chunk vectors.

    Precedence (see task 3.4):
      1. Caller-supplied ``embedder`` wins — handled by the caller (preserves existing
         callers/tests). This helper is only reached when none was passed.
      2. The KB's *recorded* provider: look up the KnowledgeBase (org + KB scoped, matching
         the retrieval scoping convention) and, if it recorded an ``embed_provider`` at
         ingest time, rebuild that exact provider via ``provider_from_name``. This is the
         core fix — the query vector now matches the stored chunk vectors regardless of the
         ambient ``VOICEOPS_EMBED_PROVIDER``.
      3. Legacy fallback: no KB row, or a KB with no recorded provider (ingested before this
         fix) -> the ambient ``default_embedding_provider()`` (previous behavior).
    """
    kb = (
        db.query(KnowledgeBase)
        .filter(
            KnowledgeBase.id == knowledge_base_id,
            KnowledgeBase.organization_id == organization_id,
        )
        .first()
    )
    if kb is not None and kb.embed_provider:
        return provider_from_name(kb.embed_provider)
    return default_embedding_provider()


def retrieve(
    db: Session,
    *,
    organization_id: str,
    knowledge_base_id: str,
    query: str,
    top_k: int = 3,
    min_score: float = 0.05,
    embedder: EmbeddingProvider | None = None,
    use_cache: bool = True,
) -> list[RetrievedChunk]:
    """Return the top-k most relevant chunks for a query, tenant/KB scoped."""
    cache_key = _cache.key(organization_id, knowledge_base_id, query, top_k)
    if use_cache:
        cached = _cache.get(cache_key)
        if cached is not None:
            return cached

    # Resolve the query embedder: an explicit argument wins; otherwise bind to the KB's
    # recorded provider so the query vector matches the stored chunk vectors.
    if embedder is None:
        embedder = _resolve_query_embedder(
            db, organization_id=organization_id, knowledge_base_id=knowledge_base_id
        )

    query_vec = embedder.embed(query)
    # Candidate set is hard-filtered to the tenant + knowledge base first.
    candidates = (
        db.query(DocumentChunk)
        .filter(
            DocumentChunk.organization_id == organization_id,
            DocumentChunk.knowledge_base_id == knowledge_base_id,
        )
        .all()
    )
    scored: list[RetrievedChunk] = []
    for chunk in candidates:
        stored_vec = json.loads(chunk.embedding_json)
        # Fail loud on a residual dimension mismatch instead of letting cosine_similarity
        # silently return 0.0 (which masked provider drift as "no content found"). The
        # worker's except branch around lookup_clinic_info catches this and keeps the call
        # alive (Req 3.6). Raising here (before the cache write) also avoids poisoning the
        # cache with a bad/empty result.
        if len(stored_vec) != len(query_vec):
            msg = (
                "embedding dimension mismatch for "
                f"knowledge_base_id={knowledge_base_id}: query dim={len(query_vec)} "
                f"!= stored chunk dim={len(stored_vec)} (chunk_id={chunk.id})"
            )
            logger.error(msg)
            raise EmbeddingDimensionMismatch(msg)
        score = cosine_similarity(query_vec, stored_vec)
        if score >= min_score:
            scored.append(RetrievedChunk(chunk.id, chunk.document_id, chunk.content, score))
    scored.sort(key=lambda c: c.score, reverse=True)
    result = scored[:top_k]
    if use_cache:
        _cache.put(cache_key, result)
    return result


def invalidate_cache(organization_id: str, knowledge_base_id: str | None = None) -> int:
    """Drop cached results for a knowledge base (or a whole tenant) after its content changed."""
    return _cache.invalidate(organization_id, knowledge_base_id)


def clear_cache() -> None:
    _cache.clear()
