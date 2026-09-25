r"""Re-embed knowledge bases with the embedding provider configured now.

A knowledge base records the provider that embedded it, and retrieval rebuilds that exact provider
so query and chunk vectors always match. That is what makes changing providers safe - and also what
means an existing knowledge base keeps using its old one until it is re-indexed here.

Why you would: the default `mock` provider tokenises on ``[a-z0-9]+``, so Hindi and Telugu text
embeds to an all-zero vector and scores 0.00 against everything. Measured on a 12-question set
(scripts/retrieval_bench.py), mock returned **nothing at all** for every non-English question.

    python scripts/reindex_knowledge.py --dry-run        # what would change
    VOICEOPS_EMBED_PROVIDER=local python scripts/reindex_knowledge.py --apply

Re-indexing rewrites chunks, so it is done one document at a time and a failure leaves the rest
alone. The original text is re-read from the stored chunks, which is the only copy we keep.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import SessionLocal  # noqa: E402
from app.knowledge.embeddings import default_embedding_provider  # noqa: E402
from app.knowledge.ingest import ingest_document  # noqa: E402
from app.models import Document, DocumentChunk, KnowledgeBase  # noqa: E402


def document_text(db, document: Document) -> str:
    """The document's text, reassembled from its chunks in order."""
    rows = (
        db.query(DocumentChunk.content)
        .filter(DocumentChunk.document_id == document.id)
        .order_by(DocumentChunk.chunk_index.asc())
        .all()
    )
    return "\n\n".join(c for (c,) in rows if c)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    ap.add_argument("--organization", default="", help="limit to one organization id")
    ap.add_argument("--only-stale", action="store_true",
                    help="skip knowledge bases already on the configured provider")
    args = ap.parse_args()

    embedder = default_embedding_provider()
    print(f"configured provider: {embedder.name} ({embedder.dim} dimensions)")

    db = SessionLocal()
    done = skipped = failed = 0
    try:
        kbs = db.query(KnowledgeBase)
        if args.organization:
            kbs = kbs.filter(KnowledgeBase.organization_id == args.organization)
        for kb in kbs.all():
            current = (kb.embed_provider, kb.embed_dim)
            if args.only_stale and current == (embedder.name, embedder.dim):
                skipped += 1
                continue
            documents = db.query(Document).filter(Document.knowledge_base_id == kb.id).all()
            if not documents:
                skipped += 1
                continue
            label = f"{kb.id[:8]} {(kb.name or '')[:24]:26} {current[0] or '(none)'}/{current[1] or 0}"
            if args.dry_run:
                print(f"  would re-index {label} -> {embedder.name}/{embedder.dim} "
                      f"({len(documents)} document{'s' if len(documents) != 1 else ''})")
                done += 1
                continue

            texts = {d.id: document_text(db, d) for d in documents}
            # The knowledge base is bound to one provider; clear the binding so the first
            # document re-binds it, rather than tripping the mismatch guard.
            kb.embed_provider, kb.embed_dim = None, None
            db.flush()
            ok = True
            for document in documents:
                text = texts.get(document.id, "")
                if not text.strip():
                    continue
                try:
                    ingest_document(db, document, text, embedder=embedder)
                except Exception as err:  # noqa: BLE001 - one bad document must not stop the rest
                    ok = False
                    print(f"  FAILED {label} doc={document.id[:8]}: {type(err).__name__}: "
                          f"{str(err)[:120]}")
            db.commit()
            done += ok
            failed += (not ok)
            if ok:
                print(f"  re-indexed {label} -> {embedder.name}/{embedder.dim}")
    finally:
        db.close()

    verb = "would re-index" if args.dry_run else "re-indexed"
    print(f"\n{verb} {done} knowledge base(s); {skipped} skipped; {failed} failed")
    if args.dry_run:
        print("nothing was written. Re-run with --apply to keep these changes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
