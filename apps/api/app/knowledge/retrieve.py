"""Retrieval: relevance gate -> embed query -> minimum chunks -> bounded context.

RAG is strategy 4 (ADR-0004) and is NOT run on every turn: ``is_knowledge_query``
gates it so only knowledge-style questions trigger retrieval. Retrieval is
strictly tenant/agent/KB scoped. Results are the minimum top-k, capped for a
bounded context window. Repeated queries are cached.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.knowledge.embeddings import EmbeddingProvider, cosine_similarity, default_embedding_provider
from app.models import DocumentChunk

# Lightweight relevance gate: knowledge-style intents. Multilingual (ADR-0001).
_KNOWLEDGE_HINTS = (
    "policy", "cancel", "refund", "insurance", "cost", "price", "charge", "fee",
    "document", "bring", "prepare", "service", "treatment", "offer", "available",
    "how", "what", "why", "which", "do you", "can i", "kya", "kaise", "enti", "ela",
)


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
    """Tiny per-process retrieval cache keyed on (org, kb, normalized query)."""

    def __init__(self) -> None:
        self._store: dict[tuple[str, str, str], list[RetrievedChunk]] = {}

    def key(self, org: str, kb: str, query: str) -> tuple[str, str, str]:
        return (org, kb, " ".join(query.lower().split()))

    def get(self, k):
        return self._store.get(k)

    def put(self, k, v):
        self._store[k] = v

    def clear(self):
        self._store.clear()


_cache = _Cache()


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
    embedder = embedder or default_embedding_provider()
    cache_key = _cache.key(organization_id, knowledge_base_id, query)
    if use_cache:
        cached = _cache.get(cache_key)
        if cached is not None:
            return cached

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
        score = cosine_similarity(query_vec, json.loads(chunk.embedding_json))
        if score >= min_score:
            scored.append(RetrievedChunk(chunk.id, chunk.document_id, chunk.content, score))
    scored.sort(key=lambda c: c.score, reverse=True)
    result = scored[:top_k]
    if use_cache:
        _cache.put(cache_key, result)
    return result


def clear_cache() -> None:
    _cache.clear()
