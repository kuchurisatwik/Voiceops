# ADR-0003: Fleet cost target ≤ INR 5 per connected minute

- **Status:** Accepted
- **Date:** 2026-08-22

## Context

Unit economics decide whether the product is viable. Voice-agent calls incur
variable cost across telephony, STT, TTS, LLM tokens, tools, and infrastructure.
Without an explicit, measured budget, LLM-heavy behaviour quietly makes calls
unprofitable. The business needs a hard ceiling and a healthy operating band.

## Decision

Internal variable cost per connected call minute, measured as a **fleet-level
average**:

| Band | INR / connected minute |
|---|---|
| Target | 3–4 |
| Warning | 4–4.5 |
| Hard limit | 5 |

Rules:

- The target is a **fleet average**, not a per-call cap. Individual calls may
  exceed it, but only when an explicit fallback policy permits (ADR-0004).
- Each active call maintains a live estimated cost state broken down by component:
  `telephony_cost`, `stt_cost`, `tts_cost`, `llm_input_cost`, `llm_output_cost`,
  `tool_cost`, `infra_allocation`, `total_estimated_cost`.
- The runtime exposes and enforces `target_per_minute`, `warning_threshold`,
  `hard_limit`, and `fallback_budget`.
- The system must actively prevent runaway spend: repeated tool loops, repeated
  RAG retrieval, excessive LLM retries, excessive TTS regeneration, infinite
  workflow loops, and repeated provider fallback are all bounded and audited.

## Consequences

- A cost runtime is required (CostController, CostEstimator, CostBudgetPolicy,
  UsageEventRecorder, ProviderCostCalculator) — see `03-architecture/cost-performance-architecture.md`.
- Cost must be observable per component and per minute, in traces and metrics.
- Cost optimisation must never override speech quality or the latency target
  (ADR-0006). When they conflict, the fallback policy decides explicitly.
- A cost simulator and load tests validate the target before production onboarding.
