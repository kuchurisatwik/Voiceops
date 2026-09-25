"""Retrieval that hands the model the whole rule, not the sentence that scored best.

Measured with scripts/live_agent_demo.py on a clinic's cancellation policy: the old chunker packed
sentences across paragraphs up to 500 characters, so a surgical-refund rule shared one vector with
a minors' consent rule, and a paragraph that never repeats the word "cancellation" ranked fourth
for "what is your cancellation policy" - behind the opening hours. These pin the three changes:
paragraphs kept whole, each passage embedded with the document it belongs to, and a match widened
to the rule around it.
"""
from __future__ import annotations

import pytest

from app.knowledge.ingest import chunk_sections, chunk_text, clean_text, embedding_text, ingest_document
from app.knowledge.retrieve import clear_cache, is_knowledge_query, retrieve
from app.models import Document, DocumentStatus, KnowledgeBase

# Hard-wrapped with a heading, the way text arrives from a PDF or a pasted email.
POLICY = """Appointment, cancellation and refund policy

Cancellations made more than 24 hours before the appointment time receive a full refund of
any advance paid. Cancellations made less than 4 hours before the appointment retain the
full consultation fee.

For surgical procedures the advance is non-refundable if cancelled within 72 hours of the
scheduled time. Rescheduling a surgical procedure once, with more than 72 hours notice,
carries no charge.

Patients under the age of 18 must be accompanied by a parent or legal guardian."""


def _doc(db, kb, title, org="org-1"):
    doc = Document(organization_id=org, knowledge_base_id=kb.id, title=title, source="text",
                   language="en-IN", status=DocumentStatus.PENDING.value)
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


def _kb(db, org="org-1"):
    kb = KnowledgeBase(organization_id=org, name="Clinic")
    db.add(kb)
    db.commit()
    db.refresh(kb)
    return kb


# --- chunking -------------------------------------------------------------------------------------

def test_paragraphs_are_never_packed_together():
    pieces = chunk_text(clean_text(POLICY))
    assert len(pieces) == 3
    assert not any("surgical" in p and "under the age" in p for p in pieces)


def test_a_hard_wrapped_sentence_is_one_sentence_again():
    pieces = chunk_text(clean_text(POLICY))
    assert any("Rescheduling a surgical procedure once, with more than 72 hours notice, carries no charge."
               in p for p in pieces)


def test_the_heading_is_carried_and_nothing_written_is_lost():
    sections = chunk_sections(clean_text(POLICY))
    assert all(heading == "Appointment, cancellation and refund policy" for heading, _ in sections)
    text = " ".join(piece for _, piece in sections)
    for word in clean_text(POLICY).split():
        assert word in text, f"{word!r} was dropped by the chunker"


def test_a_short_unpunctuated_last_line_is_kept_as_text():
    assert chunk_text("We are open every day.\n\nNo parking on Sundays") == \
        ["We are open every day.", "No parking on Sundays"]


def test_a_long_paragraph_is_still_split_between_sentences():
    long = " ".join(f"Rule number {i} applies to every visit without exception." for i in range(20))
    pieces = chunk_text(long, max_chars=200)
    assert len(pieces) > 1 and all(len(p) <= 200 for p in pieces)


def test_the_vector_knows_which_document_a_passage_is_from():
    assert embedding_text("Refund policy", "", "For surgery it is non-refundable.") == \
        "Refund policy\n\nFor surgery it is non-refundable."
    assert embedding_text("Policies", "Cancellations", "Call us.") == "Policies - Cancellations\n\nCall us."
    # A heading already at the top of the passage is not repeated, and a title equal to it once.
    assert embedding_text("Cancellations", "Cancellations", "Cancellations\n\nCall us.") == \
        "Cancellations\n\nCall us."


# --- whole rules ----------------------------------------------------------------------------------

def test_a_short_document_is_handed_over_whole(db_session):
    clear_cache()
    kb = _kb(db_session)
    ingest_document(db_session, _doc(db_session, kb, "Cancellation policy"), POLICY)
    hits = retrieve(db_session, organization_id="org-1", knowledge_base_id=kb.id,
                    query="refund if I cancel", use_cache=False, whole_rules=True)
    assert "72 hours" in hits[0].content and "24 hours" in hits[0].content


def test_without_whole_rules_a_match_is_just_its_passage(db_session):
    clear_cache()
    kb = _kb(db_session)
    ingest_document(db_session, _doc(db_session, kb, "Cancellation policy"), POLICY)
    hits = retrieve(db_session, organization_id="org-1", knowledge_base_id=kb.id,
                    query="guardian for patients under the age of 18", use_cache=False, top_k=1)
    assert "guardian" in hits[0].content and "72 hours" not in hits[0].content


def test_a_long_document_gives_the_match_and_its_neighbours(db_session):
    clear_cache()
    kb = _kb(db_session)
    paragraphs = [f"Rule {i}: " + ("section filler text " * 12) + f"marker{i}." for i in range(8)]
    ingest_document(db_session, _doc(db_session, kb, "Long handbook"), "\n\n".join(paragraphs))
    hits = retrieve(db_session, organization_id="org-1", knowledge_base_id=kb.id,
                    query="marker4", use_cache=False, top_k=1, whole_rules=True)
    text = hits[0].content
    assert "marker3." in text and "marker4." in text and "marker5." in text
    assert "marker0." not in text and "marker7." not in text


def test_two_matches_in_one_document_become_one_passage_and_another_takes_the_place(db_session):
    clear_cache()
    kb = _kb(db_session)
    ingest_document(db_session, _doc(db_session, kb, "Cancellation policy"), POLICY)
    ingest_document(db_session, _doc(db_session, kb, "Opening hours"),
                    "We are open Monday to Saturday from 10 AM to 7 PM for every appointment.")
    hits = retrieve(db_session, organization_id="org-1", knowledge_base_id=kb.id,
                    query="cancellation appointment", use_cache=False, top_k=2, whole_rules=True)
    assert len(hits) == 2
    assert len({h.document_id for h in hits}) == 2, "the same policy was handed over twice"


def test_whole_rules_are_cached_apart_from_plain_matches(db_session):
    clear_cache()
    kb = _kb(db_session)
    ingest_document(db_session, _doc(db_session, kb, "Cancellation policy"), POLICY)
    plain = retrieve(db_session, organization_id="org-1", knowledge_base_id=kb.id,
                     query="guardian under 18", top_k=1)
    whole = retrieve(db_session, organization_id="org-1", knowledge_base_id=kb.id,
                     query="guardian under 18", top_k=1, whole_rules=True)
    assert plain[0].content != whole[0].content


# --- the gate -------------------------------------------------------------------------------------

@pytest.mark.parametrize("question", [
    "is rescheduling free",
    "can my 15 year old come alone",
    "is there a warranty on mattresses",
    "సోఫా ధర ఎంత",
    "మీరు ఏ కంపెనీలతో పని చేస్తారు",
    "क्या ईएमआई मिलती है",
])
def test_a_spoken_question_passes_the_gate(question):
    assert is_knowledge_query(question)


@pytest.mark.parametrize("filler", ["okay", "yes please", "no thanks", "hmm", "sure", "సరే", "ठीक है"])
def test_filler_still_does_not(filler):
    assert not is_knowledge_query(filler)
