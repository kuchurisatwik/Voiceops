# ADR-0004: Turn routing hierarchy — the LLM is the last resort

- **Status:** Accepted
- **Date:** 2026-08-22

## Context

Calling a language model on every conversational turn is the single biggest
driver of both cost (ADR-0003) and latency (ADR-0006). Most clinic turns are
answerable deterministically ("Are you open today?"), from structured data
("What's my appointment time?"), via a tool ("Book me for Tuesday"), or from
approved documents ("What's your cancellation policy?"). Only genuinely open,
judgement-style turns need an LLM.

## Decision

Every turn is resolved through this ordered hierarchy. The first strategy that
can confidently answer wins; the runtime stops there.

1. **Deterministic response** — greetings, business hours, static policy answers
   from agent configuration.
2. **Structured business-state lookup** — read-only facts from the platform's own
   state (e.g. appointment status, task/slot state).
3. **Tool call** — a deterministic business action or external lookup through the
   Tool Gateway (e.g. book appointment, order status).
4. **RAG retrieval** — a grounded answer from approved knowledge, retrieved only
   when needed.
5. **Fast LLM** — the low-cost default model, for open conversational turns.
6. **Fallback (stronger) model** — only when a defined policy reason applies
   (e.g. repeated low-confidence, complex escalation) and within `fallback_budget`.

Illustrative mapping:

| Caller intent | Strategy |
|---|---|
| "Are you open today?" | 1 — business-hours config |
| "What's the status of order 1234?" | 3 — order-lookup tool |
| "What is your refund policy?" | 4 — RAG |
| "Can you help me choose between two slots?" | 5 — fast LLM |
| Complex failure / escalation | 6 — fallback per policy |

## Consequences

- An Agent Orchestrator implements the hierarchy and records which strategy
  answered each turn (for cost, quality, and eval).
- The LLM must never be given direct database access; structured lookups and
  actions go through business-state services and the Tool Gateway.
- Full conversation history is never sent to the LLM on every turn; context is
  assembled from recent messages + summary + relevant memory + workflow state +
  retrieved knowledge (see `05-ai/memory-architecture.md`).
- RAG is not run on every message; a relevance decision gates it, with caching.
- Prefer simple deterministic workflows over unnecessary agentic behaviour.
