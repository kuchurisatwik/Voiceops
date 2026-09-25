"""Knowledge endpoints — manage knowledge bases + documents, and test retrieval.

Tenant-scoped and RBAC-gated. Uploading a document ingests it (clean → chunk →
embed → store) and reports status/errors. In production this ingestion runs on an
async worker; here it runs inline for simplicity and immediate feedback.
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.db import get_db
from app.deps import Principal, get_principal, require_role
from app.knowledge.ingest import ingest_document
from app.knowledge.retrieve import invalidate_cache, is_knowledge_query, retrieve
from app.models import Document, DocumentStatus, KnowledgeBase
from app.schemas import (
    DocumentCreate,
    DocumentOut,
    KnowledgeBaseCreate,
    KnowledgeBaseOut,
    KnowledgeSearchRequest,
    RetrievedChunkOut,
)

router = APIRouter(prefix="/v1/knowledge-bases", tags=["knowledge"])

_MANAGER = ("owner", "admin", "agent_manager")


def _get_owned_kb(db: Session, principal: Principal, kb_id: str) -> KnowledgeBase:
    kb = (
        db.query(KnowledgeBase)
        .filter(KnowledgeBase.id == kb_id, KnowledgeBase.organization_id == principal.organization_id)
        .first()
    )
    if kb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge base not found")
    return kb


@router.post("", response_model=KnowledgeBaseOut, status_code=status.HTTP_201_CREATED)
def create_kb(
    payload: KnowledgeBaseCreate,
    principal: Principal = Depends(require_role(*_MANAGER)),
    db: Session = Depends(get_db),
) -> KnowledgeBase:
    kb = KnowledgeBase(
        organization_id=principal.organization_id,  # from token, not client
        agent_id=payload.agent_id,
        name=payload.name,
    )
    db.add(kb)
    db.commit()
    db.refresh(kb)
    record_audit(
        db, action="knowledge_base.create", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="knowledge_base", resource_id=kb.id,
    )
    return kb


@router.get("", response_model=list[KnowledgeBaseOut])
def list_kbs(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[KnowledgeBase]:
    return (
        db.query(KnowledgeBase)
        .filter(KnowledgeBase.organization_id == principal.organization_id)
        .order_by(KnowledgeBase.created_at.desc())
        .all()
    )


@router.delete("/{kb_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_kb(
    kb_id: str,
    principal: Principal = Depends(require_role(*_MANAGER)),
    db: Session = Depends(get_db),
) -> None:
    """Delete a knowledge base and all its documents and chunks.

    Guards: must belong to the caller's tenant (404 if not found or wrong org).
    Cascades: deletes all documents and their chunks for this KB so no orphan
    embeddings are left in the store. Audited.
    """
    kb = _get_owned_kb(db, principal, kb_id)

    # Cascade-delete all chunks for this KB first (no FK cascade in SQLite).
    from app.models import DocumentChunk  # local import avoids circular on models
    db.query(DocumentChunk).filter(DocumentChunk.knowledge_base_id == kb_id).delete()

    # Delete all documents for this KB.
    db.query(Document).filter(
        Document.knowledge_base_id == kb_id,
        Document.organization_id == principal.organization_id,
    ).delete()

    db.delete(kb)
    db.commit()
    invalidate_cache(principal.organization_id, kb_id)
    record_audit(
        db, action="knowledge_base.delete", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="knowledge_base", resource_id=kb_id,
    )


@router.post("/{kb_id}/documents", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def upload_document(
    kb_id: str,
    payload: DocumentCreate,
    principal: Principal = Depends(require_role(*_MANAGER)),
    db: Session = Depends(get_db),
) -> Document:
    kb = _get_owned_kb(db, principal, kb_id)
    doc = Document(
        organization_id=principal.organization_id,
        knowledge_base_id=kb.id,
        title=payload.title,
        source=payload.source or "text",
        language=payload.language,
        category=payload.category,
        status=DocumentStatus.PENDING.value,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    # Ingest inline (async worker in production). Status/errors are set here.
    ingest_document(db, doc, payload.text)
    db.refresh(doc)
    record_audit(
        db, action="document.upload", outcome="success" if doc.status == "ready" else "failure",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="document", resource_id=doc.id,
    )
    return doc


@router.delete("/{kb_id}/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    kb_id: str,
    document_id: str,
    principal: Principal = Depends(require_role(*_MANAGER)),
    db: Session = Depends(get_db),
) -> None:
    """Remove a document and its chunks from a knowledge base (audited)."""
    _get_owned_kb(db, principal, kb_id)
    doc = (
        db.query(Document)
        .filter(
            Document.id == document_id,
            Document.knowledge_base_id == kb_id,
            Document.organization_id == principal.organization_id,
        )
        .first()
    )
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    from app.models import DocumentChunk  # local import avoids circular on models
    db.query(DocumentChunk).filter(DocumentChunk.document_id == document_id).delete()
    db.delete(doc)
    db.commit()
    invalidate_cache(principal.organization_id, kb_id)
    record_audit(
        db, action="document.delete", outcome="success",
        organization_id=principal.organization_id, actor_id=principal.user_id,
        resource_type="document", resource_id=document_id,
    )


@router.get("/{kb_id}/documents", response_model=list[DocumentOut])
def list_documents(
    kb_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[Document]:
    _get_owned_kb(db, principal, kb_id)
    return (
        db.query(Document)
        .filter(Document.knowledge_base_id == kb_id, Document.organization_id == principal.organization_id)
        .order_by(Document.created_at.desc())
        .all()
    )


@router.post("/{kb_id}/search", response_model=list[RetrievedChunkOut])
def search_kb(
    kb_id: str,
    payload: KnowledgeSearchRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[RetrievedChunkOut]:
    """Test retrieval against a knowledge base (relevance-gated, tenant-scoped)."""
    _get_owned_kb(db, principal, kb_id)
    if not is_knowledge_query(payload.query):
        return []  # gate: not a knowledge-style query → no retrieval
    hits = retrieve(
        db, organization_id=principal.organization_id, knowledge_base_id=kb_id,
        query=payload.query, top_k=payload.top_k, use_cache=False, whole_rules=True,
    )
    return [RetrievedChunkOut(chunk_id=h.chunk_id, document_id=h.document_id,
                              content=h.content, score=round(h.score, 4)) for h in hits]
