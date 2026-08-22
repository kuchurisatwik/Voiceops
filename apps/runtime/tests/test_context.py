"""Context assembler (R3): bounded context, never the full transcript."""
from voiceops_runtime.context import ContextParts, assemble_context


def _long_history(n: int) -> list[dict]:
    return [{"role": "caller" if i % 2 == 0 else "agent", "text": f"msg {i}"} for i in range(n)]


def test_system_block_includes_all_sources():
    parts = ContextParts(
        system_prompt="You are a clinic assistant.",
        recent_messages=[{"role": "caller", "text": "hi"}],
        conversation_summary="Caller asked about hours.",
        customer_facts=["prefers Telugu", "returning patient"],
        workflow_state="BOOKING: awaiting date",
        retrieved_knowledge=["Free cancellation up to 24 hours before."],
    )
    msgs = assemble_context(parts)
    system = msgs[0]["content"]
    assert msgs[0]["role"] == "system"
    assert "Conversation so far" in system
    assert "prefers Telugu" in system and "returning patient" in system
    assert "Current task state: BOOKING" in system
    assert "answer business facts ONLY from this" in system
    assert "Free cancellation" in system


def test_only_recent_window_is_included_not_full_transcript():
    parts = ContextParts(system_prompt="sys", recent_messages=_long_history(20))
    msgs = assemble_context(parts, max_recent=6)
    # 1 system + at most 6 conversation messages (older turns excluded).
    assert len(msgs) == 1 + 6
    assert msgs[1]["content"] == "msg 14"   # window starts at the last 6
    assert msgs[-1]["content"] == "msg 19"


def test_roles_mapped_to_openai_style():
    parts = ContextParts(system_prompt="sys",
                         recent_messages=[{"role": "caller", "text": "q"}, {"role": "agent", "text": "a"}])
    msgs = assemble_context(parts)
    assert msgs[1] == {"role": "user", "content": "q"}
    assert msgs[2] == {"role": "assistant", "content": "a"}


def test_empty_optional_sections_are_omitted():
    parts = ContextParts(system_prompt="sys only", recent_messages=[{"role": "caller", "text": "hi"}])
    system = assemble_context(parts)[0]["content"]
    assert system == "sys only"  # no summary/facts/workflow/knowledge sections
