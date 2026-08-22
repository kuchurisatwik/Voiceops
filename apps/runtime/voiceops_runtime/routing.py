"""Agent Orchestrator + routing hierarchy (R2, ADR-0004).

Core rule: never call the LLM on every turn. Each turn is resolved through an
ordered hierarchy, and the first strategy that can confidently answer wins:

  1. deterministic   — greetings, business hours, static policy (from config)
  2. business_state  — read-only platform facts (added later)
  3. tool            — a business action/lookup via the Tool Gateway (added later)
  4. rag             — grounded answer from approved knowledge (added later)
  5. fast_llm        — the low-cost default model, for open turns
  6. fallback_llm    — stronger model, only when policy permits

This module is pure (no I/O): responders are given the turn text + language and
return an answer string or None. The Orchestrator tries them in priority order
and, if none answers, routes to the LLM. It records which strategy answered so
the runtime can emit it and account cost/quality per turn.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol


class RoutingStrategy(StrEnum):
    DETERMINISTIC = "deterministic"
    BUSINESS_STATE = "business_state"
    TOOL = "tool"
    RAG = "rag"
    FAST_LLM = "fast_llm"
    FALLBACK_LLM = "fallback_llm"


@dataclass(frozen=True)
class RoutingDecision:
    """The outcome of routing one turn.

    ``response`` is set only when a non-LLM strategy resolved the turn; for the
    LLM strategies it is None and the runtime streams the model instead.
    """

    strategy: str
    response: str | None = None
    reason: str = ""

    @property
    def needs_llm(self) -> bool:
        return self.strategy in (RoutingStrategy.FAST_LLM, RoutingStrategy.FALLBACK_LLM)


class Responder(Protocol):
    """A strategy that may answer a turn without the LLM."""

    strategy: str

    def try_answer(self, text: str, language: str) -> str | None: ...


# --- Deterministic responder (config-driven, no LLM) ------------------------

# Keyword sets are intentionally multilingual (ADR-0001): English + common
# Hindi/Telugu romanized forms, so deterministic answers fire across languages.
_HOURS_KEYWORDS = ("hour", "open", "timing", "close", "khula", "baje", "unnara", "gante", "gantalaku")
_CLOSING_KEYWORDS = ("bye", "goodbye", "thanks", "thank you", "dhanyavaad", "dhanyavaadalu")
_GREETING_KEYWORDS = ("hello", "hi ", "namaste", "namaskaram")


@dataclass
class DeterministicConfig:
    """Static, config-driven knowledge an agent can answer without any model."""

    business_hours: str | None = None            # e.g. "Monday to Saturday, 9 AM to 6 PM"
    closing: str | None = None                   # reply to thanks/bye
    # FAQs: each is (match keywords, answer). First keyword match wins.
    faqs: list[tuple[tuple[str, ...], str]] = field(default_factory=list)


class DeterministicResponder:
    strategy = RoutingStrategy.DETERMINISTIC.value

    def __init__(self, config: DeterministicConfig) -> None:
        self._config = config

    def try_answer(self, text: str, language: str) -> str | None:
        low = f" {text.lower().strip()} "
        cfg = self._config

        # Business hours.
        if cfg.business_hours and any(k in low for k in _HOURS_KEYWORDS):
            return cfg.business_hours

        # Configured FAQs (exact keyword contains).
        for keywords, answer in cfg.faqs:
            if any(k.lower() in low for k in keywords):
                return answer

        # Closing (thanks / bye) — only when there's no other intent to serve.
        if cfg.closing and any(k in low for k in _CLOSING_KEYWORDS):
            return cfg.closing

        return None


# --- Tool responder (routes to the Tool Gateway) ----------------------------

# A tool executor runs a tool via the control plane's Tool Gateway and returns
# its result dict: {"status": "...", "output": {...}, ...}. In production this
# posts to the signed /internal/tools/execute endpoint; tests inject a fake.
ToolExecutor = Callable[[str, dict], dict]


@dataclass
class ToolIntent:
    """Maps a caller intent to a gateway tool call and a spoken confirmation."""

    keywords: tuple[str, ...]
    tool_name: str
    build_args: Callable[[str], dict]
    on_success: Callable[[dict], str]


class ToolResponder:
    """Strategy 3: resolve a turn by invoking a business tool via the gateway.

    Sits above the LLM in the hierarchy (ADR-0004). If a tool intent matches and
    the gateway call succeeds, the caller hears a deterministic confirmation
    built from the tool's sanitized output. On failure it returns None so the
    turn falls through (to the LLM or human transfer).
    """

    strategy = RoutingStrategy.TOOL.value

    def __init__(self, executor: ToolExecutor, intents: Iterable[ToolIntent]) -> None:
        self._executor = executor
        self._intents = list(intents)

    def try_answer(self, text: str, language: str) -> str | None:
        low = f" {text.lower().strip()} "
        for intent in self._intents:
            if any(k.lower() in low for k in intent.keywords):
                result = self._executor(intent.tool_name, intent.build_args(text))
                if result.get("status") == "succeeded":
                    return intent.on_success(result.get("output") or {})
                return None  # tool denied/failed → fall through to LLM/human
        return None


# --- RAG responder (strategy 4) ---------------------------------------------

# A retriever takes the caller's text and returns a grounded answer string, or
# None when nothing relevant is found. In production it calls the control plane's
# relevance-gated /knowledge-bases/{id}/search; tests inject a fake.
Retriever = Callable[[str], "str | None"]


class RagResponder:
    """Strategy 4: answer from approved knowledge (RAG), grounded, no free LLM.

    Sits between tools and the fast LLM (ADR-0004). If the retriever returns a
    grounded answer it is spoken directly; otherwise the turn falls through to the
    LLM. Retrieval is relevance-gated and tenant/agent-scoped on the control-plane
    side, so this responder stays a thin, testable seam.
    """

    strategy = RoutingStrategy.RAG.value

    def __init__(self, retriever: Retriever) -> None:
        self._retriever = retriever

    def try_answer(self, text: str, language: str) -> str | None:
        return self._retriever(text)


# A chunk retriever returns the relevant knowledge chunks for a query (or []).
ChunkRetriever = Callable[[str], list[str]]
# A grounded answerer turns (query, chunks) into a spoken answer using the LLM
# with the context assembler (grounded generation).
GroundedAnswerer = Callable[[str, list[str]], str]


class GroundedRagResponder:
    """Strategy 4 (generation-grounded): retrieve chunks, then have the LLM
    answer grounded ONLY in them. Falls through (None) when nothing is retrieved.

    This is the accurate variant of RAG: unlike the extractive ``RagResponder``
    (which reads a chunk verbatim), it produces a natural spoken answer while
    staying grounded in approved knowledge (prompt-specification grounding rules).
    """

    strategy = RoutingStrategy.RAG.value

    def __init__(self, retriever: ChunkRetriever, answerer: GroundedAnswerer) -> None:
        self._retriever = retriever
        self._answerer = answerer

    def try_answer(self, text: str, language: str) -> str | None:
        chunks = self._retriever(text)
        if not chunks:
            return None
        return self._answerer(text, chunks)


# --- Orchestrator -----------------------------------------------------------

class Orchestrator:
    """Resolves a turn through the responder hierarchy, falling back to the LLM."""

    def __init__(self, responders: Iterable[Responder] | None = None) -> None:
        self._responders: list[Responder] = list(responders or [])

    def route(self, text: str, language: str) -> RoutingDecision:
        for responder in self._responders:
            answer = responder.try_answer(text, language)
            if answer:
                return RoutingDecision(strategy=responder.strategy, response=answer)
        # Nothing cheaper could answer → the fast LLM handles the open turn.
        return RoutingDecision(strategy=RoutingStrategy.FAST_LLM.value)
