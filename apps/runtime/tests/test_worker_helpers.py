"""Pure helpers inside the LiveKit worker that can be exercised without a call.

The worker module imports the LiveKit stack; these tests skip when it is not installed.
"""
from __future__ import annotations

import asyncio

import pytest

worker = pytest.importorskip("voiceops_runtime.worker")


def _collect(gen):
    async def run():
        return [c async for c in gen]
    return asyncio.run(run())


def test_late_first_token_gets_an_acknowledgement_and_the_full_answer():
    """Regression: the wait must not cancel the model stream (asyncio.wait_for did, and the
    turn ended after "One moment.")."""
    async def slow():
        await asyncio.sleep(0.25)
        yield "We are open"
        yield " until 7 PM."

    assert _collect(worker._with_ack(slow(), "One moment.", 50)) == ["One moment. ", "We are open", " until 7 PM."]


def test_prompt_first_token_is_forwarded_without_an_acknowledgement():
    async def fast():
        yield "Yes,"
        yield " we do."

    assert _collect(worker._with_ack(fast(), "One moment.", 300)) == ["Yes,", " we do."]


def test_empty_stream_yields_nothing():
    async def empty():
        if False:  # pragma: no cover - makes this an async generator
            yield ""

    assert _collect(worker._with_ack(empty(), "One moment.", 50)) == []


def test_chunk_text_reads_strings_and_chat_chunks():
    class Delta:
        content = "hi"

    class Chunk:
        delta = Delta()

    assert worker._chunk_text("plain") == "plain"
    assert worker._chunk_text(Chunk()) == "hi"
    assert worker._chunk_text(object()) == ""


def test_digits_keeps_the_last_ten():
    assert worker._digits("+91 98480 12345") == "9848012345"
    assert worker._digits(None) == ""


def test_overlapping_stt_fragments_are_deduplicated():
    text = "I want Want to Book a root canal for for tomorrow At At 4 PM"
    assert worker._dedupe_words(text) == "I want to Book a root canal for tomorrow At 4 PM"
    assert worker._dedupe_words("no no that is all") == "no that is all"  # a repeated word is still one word


def test_tool_call_markup_from_the_model_is_never_spoken():
    async def bad():
        yield "\n<tool_call>lookup_clinic_info\n"
        yield "<arg_key>query</arg_key><arg_value>hours</arg_value></tool_call>"

    assert _collect(worker._spoken_model_stream(bad(), "What day would you prefer?")) == ["What day would you prefer?"]


def test_prose_from_the_model_passes_through_once_proven():
    async def good():
        yield "We are "
        yield "open until 7 PM "
        yield "on <b>weekdays</b>."

    out = _collect(worker._spoken_model_stream(good(), "fallback"))
    assert "".join(out) == "We are open until 7 PM on weekdays."


def test_empty_model_answer_becomes_the_fallback():
    async def empty():
        yield ""

    assert _collect(worker._spoken_model_stream(empty(), "How can I help?")) == ["How can I help?"]


def test_legacy_tool_instructions_are_dropped_from_tenant_prompts():
    prompt = ("You are the warm, efficient AI voice receptionist for Satwik Dental Clinic. Reply in the SAME "
              "language the caller speaks. Never invent facts; always use lookup_clinic_info for anything about "
              "hours. Use book_appointment to confirm, then read back the booking ID. Never give medical advice.")
    persona = worker._persona_from_prompt(prompt)
    assert persona.startswith("You are the warm, efficient AI voice receptionist for Satwik Dental Clinic.")
    assert "lookup_clinic_info" not in persona and "booking ID" not in persona
    assert persona.endswith("Never give medical advice.")


def test_profile_combines_config_and_knowledge_without_repeating_itself():
    about = ["Satwik Dental Clinic is on the 2nd floor of Sai Plaza, Kondapur. We are open Monday to Saturday 9 AM "
             "to 8 PM.", "We accept UPI, cards and cash."]
    profile = worker._build_profile("Satwik Dental Clinic", ["general dentistry", "braces"], {"hours": "9 AM to 8 PM"},
                                    about, extra="Family-run since 2010.")
    assert profile.startswith("Business: Satwik Dental Clinic. Services: general dentistry, braces. "
                              "Hours: 9 AM to 8 PM")
    assert "Family-run since 2010." in profile and "We accept UPI" in profile
    assert len(worker._build_profile("X", [], {}, ["word " * 400])) <= 900
