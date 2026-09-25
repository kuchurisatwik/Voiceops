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
import re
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

# Lightweight relevance gate: knowledge-style intents.
#
# This list said "multilingual" while containing only ASCII. Sarvam transcribes a Telugu caller
# into Telugu script, not into romanised Telugu, so "ఎంత" never matched "enta" and every knowledge
# question on a Telugu or Hindi call was dropped before retrieval ran - the caller was told we do
# not have the information, however well the knowledge base covered it. Measured on the furniture
# profile of scripts/live_agent_demo.py: 4 of 4 non-English questions returned nothing.
#
# The English half was thin for a different reason: the "?" escape above only fires on typed text,
# and STT does not emit a question mark, so on a call the *shape* of the question has to match
# here. "is there a warranty on mattresses" matched nothing and was dropped too.
#
# Being generous costs little: retrieval is the caller's own question, the relevance threshold in
# retrieve() still returns nothing for a query the knowledge base does not answer, and on the
# runtime path the engine has already classified the utterance as a question before it asks
# (worker.search_knowledge, "question intents only") - this gate is the second filter, not the
# first. Letting a non-question through wastes one embedding; dropping a question loses the answer.
_KNOWLEDGE_HINTS = (
    # Topics a caller asks about
    "policy", "cancel", "refund", "insurance", "cost", "price", "charge", "fee", "rate",
    "document", "bring", "prepare", "service", "treatment", "offer", "available",
    "warranty", "guarantee", "deliver", "timing", "hours", "open", "close", "address",
    "location", "emi", "instal", "discount", "payment", "accept", "cover",
    # Question shapes, for the transcript of a spoken question with no question mark
    "how", "what", "why", "which", "when", "where", "who",
    "do you", "does", "did you", "are you", "is there", "are there", "is it", "any ",
    "can i", "could i", "can you", "tell me", "i want to know",
    # Hindi, in Devanagari as the transcriber produces it, and romanised
    "क्या", "कैसे", "कितना", "कितने", "कब", "कहाँ", "कहां", "कौन", "बता", "मिलता", "हैं क्या",
    "kya", "kaise", "kitna", "kitne", "kab", "kahan",
    # Telugu, in Telugu script as the transcriber produces it, and romanised
    "ఏమి", "ఏంటి", "ఎంత", "ఎలా", "ఎప్పుడు", "ఎక్కడ", "ఎవరు", "ఉందా", "ఉన్నాయా", "చెప్ప", "ఇస్తారా",
    "తెరుస్తారు", "ధర", "సమయం",
    "enti", "enta", "ela", "eppudu", "ekkada",
)

_CACHE_MAX_ENTRIES = 2048

# Match small, hand over whole. A small passage is what finds the right place in a document; the
# model needs the rule around it. A policy's exceptions sit in the paragraphs next to its main
# rule ("full refund more than 24 hours ahead" / "surgery: non-refundable within 72 hours"), and
# how those rank against each other is a coin toss in a second language - measured, the surgical
# exception came third for a Telugu question, 0.007 behind a sentence about walk-ins. A model
# handed only the first rule answers with confidence and is wrong.
_WHOLE_DOCUMENT_CHARS = 1200    # a short document - a clinic's policy page - goes over whole
_NEIGHBOURS = 1                 # in a longer one, the paragraph before and after the match


@dataclass
class RetrievedChunk:
    chunk_id: str
    document_id: str
    content: str
    score: float


# Devanagari and Telugu. A hint list cannot cover these: Telugu marks the question on the verb,
# and the verb ending runs to dozens of forms - "చేస్తారు", "ఇస్తారు", "తెరుస్తారు", "ఉంటారా" - so
# enumerating them is a losing game. "మీరు ఏ కంపెనీలతో పని చేస్తారు" reached this gate with no listed word in it.
_INDIC = ((0x0900, 0x097F), (0x0C00, 0x0C7F))
_YES_NO_OPENER = re.compile(r"^(?:is|are|am|was|were|do|does|did|can|could|will|would|should|shall|may|"
                            r"might|have|has)\b")


def _has_indic_script(text: str) -> bool:
    return any(any(lo <= ord(ch) <= hi for lo, hi in _INDIC) for ch in text)


def is_knowledge_query(text: str) -> bool:
    """Cheap gate: is this a knowledge-style question worth retrieving for?"""
    low = f" {text.lower().strip()} "
    if "?" in text:
        return True
    # More than a two-word acknowledgement, written in a script the caller speaks: let the
    # relevance threshold decide rather than a word list. Hindi and Telugu fillers are one or two
    # words ("सरे", "अलागु", "ठीक है"), so the short ones are still gated out here.
    if _has_indic_script(low) and len(low.split()) > 2:
        return True
    # A spoken yes/no question starts with its verb and arrives with no question mark: "is
    # rescheduling free", "can my son come alone". The runtime has already decided it is a
    # question before asking; dropping it here left the model to answer a policy it never saw.
    if _YES_NO_OPENER.match(low.strip()):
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
    whole_rules: bool = False,
) -> list[RetrievedChunk]:
    """Return the top-k most relevant chunks for a query, tenant/KB scoped.

    ``whole_rules`` returns each match with the text around it (see ``_with_context``): what a
    model answering a caller needs, rather than what scored best in isolation.
    """
    cache_key = _cache.key(organization_id, knowledge_base_id,
                           query + ("\x00whole" if whole_rules else ""), top_k)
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
    result = _with_context(scored, candidates, top_k) if whole_rules else scored[:top_k]
    if use_cache:
        _cache.put(cache_key, result)
    return result


def _with_context(scored: list[RetrievedChunk], candidates: list, top_k: int) -> list[RetrievedChunk]:
    """The best matches, each widened to the rule it belongs to, without repeating any text.

    A short document is returned whole; a long one as the matched paragraph and its neighbours.
    Two matches in the same short document become one passage, and the next-best match from
    elsewhere takes the freed place, so the model still gets ``top_k`` distinct passages.
    """
    by_doc: dict[str, list[tuple[int, str]]] = {}
    position: dict[str, int] = {}
    for chunk in candidates:
        by_doc.setdefault(chunk.document_id, []).append((chunk.chunk_index, chunk.content))
        position[chunk.id] = chunk.chunk_index
    for rows in by_doc.values():
        rows.sort(key=lambda row: row[0])

    out: list[RetrievedChunk] = []
    covered: dict[str, set[int]] = {}
    for hit in scored:
        if len(out) >= top_k:
            break
        rows = by_doc.get(hit.document_id, [])
        whole = sum(len(text) for _, text in rows) <= _WHOLE_DOCUMENT_CHARS
        at = position.get(hit.chunk_id, 0)
        wanted = {i for i, _ in rows if whole or abs(i - at) <= _NEIGHBOURS}
        seen = covered.setdefault(hit.document_id, set())
        fresh = wanted - seen
        if not fresh:
            continue                      # already handed over as part of a better match
        seen |= fresh
        text = "\n\n".join(content for i, content in rows if i in fresh)
        out.append(RetrievedChunk(hit.chunk_id, hit.document_id, text, hit.score))
    return out


def invalidate_cache(organization_id: str, knowledge_base_id: str | None = None) -> int:
    """Drop cached results for a knowledge base (or a whole tenant) after its content changed."""
    return _cache.invalidate(organization_id, knowledge_base_id)


def clear_cache() -> None:
    _cache.clear()
