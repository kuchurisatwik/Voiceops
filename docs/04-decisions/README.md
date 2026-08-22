# Architecture Decision Records (ADRs)

Each ADR captures one significant decision: its context, the decision, and its
consequences. ADRs are immutable once accepted — a new decision supersedes an
old one with a new ADR rather than editing history.

| ADR | Title | Status |
|---|---|---|
| [ADR-0001](ADR-0001-language-scope.md) | Language scope: Telugu, Hindi, Indian English + code-switching | Accepted |
| [ADR-0002](ADR-0002-provider-stack.md) | Provider stack: Sarvam STT / Bulbul v3 TTS / Sarvam LLM | Accepted |
| [ADR-0003](ADR-0003-cost-target.md) | Fleet cost target ≤ INR 5 per connected minute | Accepted |
| [ADR-0004](ADR-0004-routing-hierarchy.md) | Turn routing hierarchy (LLM is last resort) | Accepted |
| [ADR-0005](ADR-0005-pricing-as-config.md) | Provider pricing as configuration + usage accounting | Accepted |
| [ADR-0006](ADR-0006-streaming-runtime.md) | Streaming realtime pipeline for TTFA < 800 ms | Accepted |
| [ADR-0007](ADR-0007-clean-rewrite.md) | Clean rewrite of the codebase against the new plan | Accepted |

## Superseded PRD decisions

The original PRD (v0.1) recorded resolved decisions Q-001..Q-009. The following
are changed by ADRs in this set:

- **Q-002** (English only) → superseded by ADR-0001.
- **Q-005** (Deepgram / GPT-4.1 mini / Cartesia) → superseded by ADR-0002.

All other v0.1 decisions (Q-001 vertical, Q-004 disclosure, Q-006 tools,
Q-007 retention, Q-008 billing) remain in force unless a future ADR changes them.
