# VoiceOps Documentation

This is the canonical documentation set for VoiceOps, a multi-tenant SaaS platform
for creating and operating AI voice agents ("AI employees") for Indian businesses.

All documents in this set share the same vocabulary and reference the same
architecture decisions (see `04-decisions/`). Where an older document conflicts,
the version in this numbered structure wins. Superseded documents live in
`docs/_legacy/` for history only and must not be treated as current.

## Structure

| Folder | Contents |
|---|---|
| `01-product/` | Vision, PRD, roadmap, feature specifications |
| `02-design/` | UX/product design, user flows, design system |
| `03-architecture/` | System, AI voice-agent, data, deployment, cost/performance architecture |
| `04-decisions/` | Architecture Decision Records (ADRs) |
| `05-ai/` | Agent architecture, prompt spec, RAG, memory, tool spec, AI evaluation |
| `06-api/` | API specification, webhook/event spec, database/data model |
| `07-security/` | Security architecture, threat/risk register, access control, incident response, data retention |
| `08-compliance/` | Privacy, DPA, subprocessors, SOC 2 readiness controls |
| `09-devops/` | Development guide, deployment, CI/CD, runbooks, feature guide, cost breakdown, verification report, go-live runbook |
| `10-business/` | Pricing, unit economics, capacity planning |

## Reading order for newcomers

1. `01-product/vision.md` — what and why
2. `01-product/roadmap.md` — the delivery plan
3. `04-decisions/` — the decisions that shape everything
4. `03-architecture/system-architecture.md` — how it fits together
5. `05-ai/agent-architecture.md` — how a call actually runs

## Canonical facts (single source of truth)

These facts are referenced across all documents. Change them here and in the
relevant ADR only — never redefine them in individual specs.

- **Market:** India-first.
- **Languages:** Telugu, Hindi, Indian English, plus Telugu-English and
  Hindi-English code-switching.
- **Launch vertical:** dental / medical clinics.
- **Primary providers:** Sarvam STT, Sarvam Bulbul v3 TTS, Sarvam LLM, LiveKit
  Agents runtime, telephony behind a SIP-capable provider abstraction.
- **Cost target (fleet average, per connected call minute):**
  - Target: INR 3–4/min
  - Warning: INR 4–4.5/min
  - Hard limit: INR 5/min
  - Individual calls may exceed the average only when a fallback policy permits it.
- **Core runtime principle:** never call the LLM on every turn. Resolve turns
  through the routing hierarchy (deterministic → business-state → tool → RAG →
  fast LLM → policy-gated fallback).
- **Latency target:** time-to-first-audio (TTFA) < 800 ms for normal responses.
- **Provider pricing is configuration, never hard-coded.**

## Glossary

- **TTFA** — Time To First Audio: elapsed time from the caller finishing a turn
  to the first byte of agent audio played back.
- **Routing hierarchy** — the ordered strategy for answering a turn as cheaply
  and deterministically as possible before resorting to an LLM.
- **Fast LLM** — the default low-cost model used only when cheaper strategies
  cannot answer.
- **Fallback LLM** — a stronger, more expensive model used only when a defined
  policy reason permits it.
- **Tool Gateway** — the single authoritative service that validates
  authorization, input schema, idempotency, timeout, and cost for every tool
  call. The LLM never touches a database directly.
- **Cost runtime** — the set of components (CostController, CostEstimator,
  CostBudgetPolicy, UsageEventRecorder, ProviderCostCalculator) that track and
  bound per-call spend.
- **Provider abstraction** — the STTProvider / TTSProvider / LLMProvider /
  TelephonyProvider interfaces that decouple business logic from vendors.
- **Control plane** — the FastAPI service that owns durable state (tenancy,
  agents, calls, billing). It is the system of record.
- **Runtime** — the realtime worker (LiveKit Agents) that owns only live call
  session state and emits durable events to the control plane.
- **Code-switching** — mixing two languages within one utterance (e.g.
  Telugu-English), which the STT, LLM, and TTS layers must all handle.
