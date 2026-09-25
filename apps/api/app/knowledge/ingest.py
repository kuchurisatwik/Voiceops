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

# 500 characters of English is ~98 tokens, inside the 128 the local MiniLM embedder reads; Hindi
# at the same length is ~141 and its last tenth is never embedded. Measured, kept, and noted in
# docs/optimization/changelog.md rather than silently shrinking every English passage.
_MAX_CHUNK_CHARS = 500
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?।])\s+")
_PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n")
# Inside a paragraph a newline is a line wrap from a PDF or an email - except before a list item.
_LINE_WRAP = re.compile(r"[ \t]*\n(?![ \t]*(?:[-*\u2022]|\d+[.)])\s)[ \t]*")
_LIST_ITEM = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)])\s")
_HEADING_MAX_WORDS = 10


def clean_text(raw: str) -> str:
    """Normalize whitespace; strip control chars. (Extraction is upstream.)"""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _pack_sentences(paragraph: str, max_chars: int) -> list[str]:
    """One paragraph as passages of up to ``max_chars``, split only between sentences."""
    sentences = [s.strip() for s in _SENTENCE_SPLIT.split(paragraph) if s.strip()]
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


def _heading_like(line: str) -> bool:
    """A short line with no closing punctuation: the name of the paragraphs under it."""
    line = line.strip()
    return (bool(line) and len(line.split()) <= _HEADING_MAX_WORDS and not _LIST_ITEM.match(line)
            and not line.endswith((".", "!", "?", "।", ",", ";")))


def chunk_sections(text: str, *, max_chars: int = _MAX_CHUNK_CHARS) -> list[tuple[str, str]]:
    """``(heading, passage)`` pairs: the document as its author divided it.

    A paragraph is the unit. Sentences from different paragraphs are never packed into one
    passage: that is what put a minors' consent rule and a surgical refund rule into a single
    vector, where a question about either scored poorly against both. A paragraph longer than
    ``max_chars`` is split between sentences, as before. Hard line wraps inside a paragraph are
    joined, so a sentence broken across two PDF lines stays one sentence.

    A heading is kept in the text (at the top of the passage that follows it, so nothing a tenant
    wrote is ever dropped) and is also returned alongside every passage under it, for the
    embedding to carry.
    """
    blocks = [b for b in _PARAGRAPH_BREAK.split(text) if b.strip()]
    out: list[tuple[str, str]] = []
    heading = carry = ""
    for i, block in enumerate(blocks):
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if len(lines) == 1 and i + 1 < len(blocks) and _heading_like(lines[0]):
            heading = carry = lines[0]
            continue
        if len(lines) > 1 and _heading_like(lines[0]) and lines[1][:1].isupper():
            heading = carry = lines[0]
            lines = lines[1:]
        paragraph = _LINE_WRAP.sub(" ", "\n".join(lines)).strip()
        pieces = _pack_sentences(paragraph, max_chars)
        if carry and pieces:
            pieces[0] = f"{carry}\n\n{pieces[0]}"
            carry = ""
        out.extend((heading.rstrip(":").strip(), piece) for piece in pieces)
    if carry:
        out.append(("", carry))
    return out


def chunk_text(text: str, *, max_chars: int = _MAX_CHUNK_CHARS) -> list[str]:
    """The passages of ``text`` (see ``chunk_sections``)."""
    return [piece for _, piece in chunk_sections(text, max_chars=max_chars)]


def embedding_text(title: str | None, heading: str, passage: str) -> str:
    """What gets embedded for a passage: the passage, introduced by where it sits.

    The stored text is the passage alone - the profile, the service catalogue and the spoken
    answer all read it. Only the vector learns the context. Without it, the paragraph "For
    surgical procedures the advance is non-refundable if cancelled within 72 hours" never says
    "cancellation policy", and ranked fourth for "what is your cancellation policy" - behind the
    opening hours.
    """
    context: list[str] = []
    for part in (title or "", heading):
        part = part.strip().rstrip(":")
        if part and part.lower() not in (c.lower() for c in context) and not passage.startswith(part):
            context.append(part)
    return (" - ".join(context) + "\n\n" + passage) if context else passage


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
        sections = chunk_sections(cleaned)
        pieces = [piece for _, piece in sections]
        if not pieces:
            document.status = DocumentStatus.ERROR.value
            document.error = "no_content_after_cleaning"
            document.chunk_count = 0
            db.commit()
            return document

        for idx, (heading, piece) in enumerate(sections):
            db.add(
                DocumentChunk(
                    organization_id=document.organization_id,
                    document_id=document.id,
                    knowledge_base_id=document.knowledge_base_id,
                    chunk_index=idx,
                    content=piece,
                    embedding_json=json.dumps(embedder.embed(embedding_text(document.title, heading, piece))),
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
