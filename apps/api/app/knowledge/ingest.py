"""Ingestion pipeline: document -> extract -> clean -> chunk -> embed -> store.

Runs off the hot path (worker/async in production). Sets the document status so
operators can see progress/errors. Chunks are small, self-contained passages so
retrieval can fetch the minimum relevant context.
"""
from __future__ import annotations

import json
import re

from sqlalchemy.orm import Session

from app.knowledge.embeddings import EmbeddingProvider, default_embedding_provider
from app.knowledge.retrieve import invalidate_cache
from app.models import Document, DocumentChunk, DocumentStatus, KnowledgeBase

_MAX_CHUNK_CHARS = 500
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?।])\s+")


def clean_text(raw: str) -> str:
    """Normalize whitespace; strip control chars. (Extraction is upstream.)"""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def chunk_text(text: str, *, max_chars: int = _MAX_CHUNK_CHARS) -> list[str]:
    """Split into small passages on sentence boundaries, packing up to max_chars."""
    sentences = [s.strip() for s in _SENTENCE_SPLIT.split(text) if s.strip()]
    chunks: list[str] = []
    buf = ""
    for sentence in sentences:
        if buf and len(buf) + 1 + len(sentence) > max_chars:
            chunks.append(buf)
            buf = sentence
        else:
            buf = f"{buf} {sentence}".strip()
    if buf:
        chunks.append(buf)
    return chunks


def ingest_document(
    db: Session,
    document: Document,
    raw_text: str,
    *,
    embedder: EmbeddingProvider | None = None,
) -> Document:
    """Extract→clean→chunk→embed→store for one document; updates its status.

    Idempotent-ish: re-ingesting replaces the document's existing chunks. Any cached
    retrieval results for the knowledge base are dropped so the next query sees the
    new content.
    """
    embedder = embedder or default_embedding_provider()
    document.status = DocumentStatus.INDEXING.value
    document.error = None
    db.flush()
    invalidate_cache(document.organization_id, document.knowledge_base_id)

    try:
        # Bind the embedding provider to the knowledge base. A KB is embedded by
        # exactly ONE provider so retrieval can rebuild the identical provider and
        # the query vector always matches the stored chunk vectors (eliminates the
        # ingest/retrieve drift that silently returned empty lookups). This runs
        # BEFORE the destructive delete below so a provider conflict never removes
        # the document's existing chunks.
        kb = (
            db.query(KnowledgeBase)
            .filter(
                KnowledgeBase.id == document.knowledge_base_id,
                KnowledgeBase.organization_id == document.organization_id,
            )
            .first()
        )
        if kb is not None:
            if kb.embed_provider is None:
                # First ingest into this KB: record the source of truth.
                kb.embed_provider = embedder.name
                kb.embed_dim = embedder.dim
            elif (kb.embed_provider, kb.embed_dim) != (embedder.name, embedder.dim):
                # The KB was already embedded by a different provider. Mixing
                # providers would corrupt retrieval, so fail this document loudly
                # (SAFE option) instead of silently writing incompatible chunks.
                document.status = DocumentStatus.ERROR.value
                document.error = (
                    "embed_provider_mismatch: "
                    f"kb=<{kb.embed_provider}/{kb.embed_dim}> "
                    f"chunk=<{embedder.name}/{embedder.dim}>"
                )
                db.commit()
                return document

        # Replace any previous chunks for this document (re-index).
        db.query(DocumentChunk).filter(DocumentChunk.document_id == document.id).delete()

        cleaned = clean_text(raw_text)
        pieces = chunk_text(cleaned)
        if not pieces:
            document.status = DocumentStatus.ERROR.value
            document.error = "no_content_after_cleaning"
            document.chunk_count = 0
            db.commit()
            return document

        for idx, piece in enumerate(pieces):
            db.add(
                DocumentChunk(
                    organization_id=document.organization_id,
                    document_id=document.id,
                    knowledge_base_id=document.knowledge_base_id,
                    chunk_index=idx,
                    content=piece,
                    embedding_json=json.dumps(embedder.embed(piece)),
                    language=document.language,
                )
            )
        document.chunk_count = len(pieces)
        document.status = DocumentStatus.READY.value
        db.commit()
        return document
    except Exception as err:  # noqa: BLE001 - surface ingestion failure as status
        db.rollback()
        document.status = DocumentStatus.ERROR.value
        document.error = f"{type(err).__name__}: {err}"[:500]
        db.commit()
        return document
