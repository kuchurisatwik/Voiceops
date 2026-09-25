"""What the receptionist knows about the business it answers for.

A demo agent is built from a form, so its service catalogue and business profile are derived at
creation and stored on the workflow. An agent created in the console is built a piece at a time -
a name, a knowledge base, some jobs - and nothing ever derived them. The result was that the two
kinds of agent behaved differently on the same question: a demo answered "what services do you
provide?" from its catalogue, instantly and exactly, while a real agent fell through to retrieval
and read back whichever passage happened to contain the word "services".

Deriving here, at the point the runtime asks for an agent's config, means every agent gets the same
treatment however it was made, with no migration and nothing to keep in sync. Anything stored
explicitly on the workflow still wins: this only fills what is missing.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import Document, DocumentChunk

# Enough of the knowledge base to describe a business, and no more: this is read on the path that
# starts a call, and the profile is bounded again by the runtime before it reaches the model.
_MAX_DOCUMENTS = 40
_MAX_CHARS_PER_CATEGORY = 4_000


def knowledge_categories(db: Session, organization_id: str, knowledge_base_id: str) -> dict[str, str]:
    """``category -> text`` for one knowledge base, in the shape the demo form produces.

    Chunks rather than documents, because the chunk table is what actually holds the text.
    """
    if not knowledge_base_id:
        return {}
    rows = (
        db.query(Document.id, Document.category)
        .filter(Document.organization_id == organization_id,
                Document.knowledge_base_id == knowledge_base_id)
        .limit(_MAX_DOCUMENTS)
        .all()
    )
    if not rows:
        return {}
    category_by_doc = {doc_id: (category or "general") for doc_id, category in rows}
    chunks = (
        db.query(DocumentChunk.document_id, DocumentChunk.content)
        .filter(DocumentChunk.document_id.in_(list(category_by_doc)))
        .all()
    )
    out: dict[str, list[str]] = {}
    for document_id, content in chunks:
        if not content:
            continue
        out.setdefault(category_by_doc.get(document_id, "general"), []).append(str(content))
    return {key: " ".join(parts)[:_MAX_CHARS_PER_CATEGORY] for key, parts in out.items() if parts}


def derived_workflow_context(db: Session, organization_id: str, knowledge_base_id: str | None,
                             business_name: str) -> dict:
    """``{"services", "profile", "next_step"}`` from the agent's knowledge base; empty when none.

    Uses exactly the functions the demo uses, so the two paths cannot drift apart. ``next_step`` is
    what the receptionist offers after an answer ("book" an appointment, or have the team
    "callback"); derived here, it reaches agents that were set up before it existed.
    """
    from app.role_templates import next_step_for, suggest_pack
    from app.services.demo_service import derive_services, profile_text

    categories = knowledge_categories(db, organization_id, knowledge_base_id or "")
    if not categories:
        # No notes, but a name can still say what the business is ("SecureShield Insurance"): only
        # then is a next step set; an agent with nothing configured stays without a workflow.
        pack = suggest_pack("", name=business_name or "")
        return {"next_step": next_step_for(pack)} if pack else {}
    out: dict = {"next_step": next_step_for(suggest_pack(" ".join(categories.values()), name=business_name or ""))}
    services = derive_services(categories)
    if services:
        out["services"] = services
    profile = profile_text(business_name or "", categories)
    if profile:
        out["profile"] = profile
    return out


def with_derived_context(workflow: dict | None, derived: dict) -> dict | None:
    """Fill only what the stored workflow does not already say."""
    if not derived:
        return workflow
    merged = dict(workflow or {})
    for key, value in derived.items():
        if key == "next_step" and merged.get("goal") == "lead_qualification":
            continue        # the tenant's own lead goal already means "have the team call back"
        if not merged.get(key):
            merged[key] = value
    return merged or None
