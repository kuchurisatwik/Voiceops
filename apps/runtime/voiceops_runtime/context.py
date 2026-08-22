"""Context assembler (R3, 05-ai/memory-architecture).

Builds the bounded LLM context for a turn from distinct memory sources — recent
messages + conversation summary + relevant customer facts + task/workflow state +
retrieved knowledge. It deliberately NEVER sends the full transcript: older turns
are represented by the summary, and only a small window of recent messages is
included, to keep input tokens low (ADR-0003) and time-to-first-token fast
(ADR-0006).

Pure and side-effect free: given the parts, it returns the assembled messages.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ContextParts:
    system_prompt: str
    recent_messages: list[dict] = field(default_factory=list)   # [{"role","text"}]
    conversation_summary: str | None = None
    customer_facts: list[str] = field(default_factory=list)
    workflow_state: str | None = None
    retrieved_knowledge: list[str] = field(default_factory=list)


def _role(msg_role: str) -> str:
    return "user" if msg_role == "caller" else "assistant"


def assemble_context(parts: ContextParts, *, max_recent: int = 6) -> list[dict]:
    """Compose OpenAI-style messages: a system block (summary + facts + workflow +
    knowledge) followed by only the last ``max_recent`` conversation messages."""
    system_sections: list[str] = [parts.system_prompt.strip()]

    if parts.conversation_summary:
        system_sections.append(f"Conversation so far: {parts.conversation_summary.strip()}")
    if parts.customer_facts:
        facts = "; ".join(f.strip() for f in parts.customer_facts if f.strip())
        if facts:
            system_sections.append(f"Known customer facts: {facts}")
    if parts.workflow_state:
        system_sections.append(f"Current task state: {parts.workflow_state.strip()}")
    if parts.retrieved_knowledge:
        # Grounding: the model must answer business facts only from these.
        knowledge = "\n- ".join(k.strip() for k in parts.retrieved_knowledge if k.strip())
        if knowledge:
            system_sections.append(
                "Approved knowledge (answer business facts ONLY from this):\n- " + knowledge
            )

    messages = [{"role": "system", "content": "\n\n".join(system_sections)}]
    # Only the most recent window — older turns live in the summary, not here.
    for msg in parts.recent_messages[-max_recent:]:
        messages.append({"role": _role(msg["role"]), "content": msg["text"]})
    return messages
