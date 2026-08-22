# VoiceOps — Delivery Roadmap (fine-tuned plan)

This roadmap reflects the clean rewrite (ADR-0007) against the new plan. Each
phase states its goal, deliverables, exit criteria, and dependencies. Phases are
sequential on the core path; external, paperwork-gated work (India telephony
registration) starts early.

Legend for engineering guardrails carried through every phase:
- Every architecture change → an ADR.
- Every production-affecting change → tests (unit + integration).
- Each increment → lint, type-check, tests pass before the next.

---

## Phase R0 — Foundation (rewrite baseline)

**Goal:** A fresh, multi-tenant control-plane skeleton with enforced isolation,
CI/CD, secrets, and the cost/pricing foundation — before any voice.

Deliverables:
- New app package layout; fresh migration baseline.
- Tenancy: `organization_id` from token only + Postgres RLS backstop.
- Auth (JWT, bcrypt, weak-secret boot guard), RBAC hierarchy, append-only audit.
- Redis-backed shared stores (rate limiter, replay cache, counters) behind interfaces.
- `provider_configs` + pricing-as-config + `ProviderCostCalculator` (pure, unit-tested).
- docker-compose (Postgres+pgvector, Redis), CI (secret scan, lint, SAST, tests).

**Exit criteria:** signup → workspace → draft agent; cross-tenant isolation test
passes in CI; secrets from secret manager with secret-scanning enforced; cost
calculator converts sample usage to INR from configured rates; staging deploy
wired.

**Dependencies:** none internal. Kicks off India telephony registration (TRAI/DLT).

---

## Phase R1 — First Working Voice Agent (streaming, India-language)

**Goal:** A real inbound call in Telugu/Hindi/Indian English that holds a natural,
low-latency two-way conversation and leaves a traceable, costed record.

Deliverables:
- Streaming provider interfaces (STT/TTS/LLM/Telephony) + Sarvam adapters (STT,
  Bulbul v3 TTS, Sarvam LLM), config-selected, credentials gated.
- LiveKit Agents runtime; single inbound India number.
- Streaming pipeline: incremental STT → routing decision → streamed LLM (when
  used) → chunk-level TTS → playback, with barge-in. TTFA < 800 ms target.
- Per-language spoken AI + recording disclosure (Q-004).
- Structured language → voice → provider mapping on agent config.
- Response-length policy (default 1–2 short sentences).
- Live per-call cost state; fine-grained lifecycle events + OTel spans.
- Durable call record + transcript (with language) + recording metadata.

**Exit criteria:** calling the number greets with per-language disclosure, holds a
two-way conversation, and produces an immutable deployed agent version; operator
can open transcript + recording + latency + cost; every call correlated by
organization/agent/call/session ID; TTFA and cost/min measured and recorded.

**Dependencies:** R0; India number provisioned; Sarvam + telephony credentials.

---

## Phase R2 — Routing, Business Actions & Tools

**Goal:** The agent answers cheaply via the routing hierarchy and completes a
deterministic business action, all audited and cost-bounded.

Deliverables:
- Agent Orchestrator implementing the full routing hierarchy (ADR-0004).
- Deterministic responders (hours, static policy) + structured business-state lookups.
- Tool Registry + Tool Gateway (authz → schema → idempotency → timeout → audit → cost).
- First-class Calendar tool + Human Transfer; generic Webhook tool.
- Goal/outcome tracking (`goals`, `goal_results`).
- Cost runtime: CostController, CostEstimator, CostBudgetPolicy, UsageEventRecorder;
  loop/amplification guards (tool loops, LLM retries, TTS regen, fallback repeats).

**Exit criteria:** the agent books an appointment via the calendar tool through the
Tool Gateway (auth + schema + idempotency + audit), transfers to a human on
configured conditions, unauthorized tool use is blocked server-side, and cost
guards demonstrably stop runaway behaviour; routing strategy per turn is recorded.

**Dependencies:** R1 runtime; Tool Gateway.

---

## Phase R3 — Knowledge & Memory

**Goal:** The agent answers clinic questions grounded in approved knowledge and
remembers returning callers — without RAG on every turn.

Deliverables:
- Knowledge model (`knowledge_bases`, `documents`, `document_chunks`) + ingestion
  worker (extract → clean → chunk → embed → store) with status/errors.
- pgvector retrieval with metadata filtering, relevance gating, and caching.
- Memory model: session memory, customer memory, conversation summary, task/workflow state.
- Context assembler: recent + summary + relevant customer facts + workflow state + retrieved knowledge.

**Exit criteria:** a clinic uploads a source, sees ingestion status, and the agent
answers a configured question grounded in it (tenant/agent-scoped); RAG runs only
when the relevance decision fires; customer memory persists per retention policy
and is tenant-isolated; the LLM never receives the full transcript.

**Dependencies:** R1 runtime; pgvector; async worker pipeline.

---

## Phase R4 — Operations, Observability & Cost Validation

**Goal:** Operators can monitor, diagnose, and cost every call; the fleet cost
target is validated.

Deliverables:
- Call dashboard (search/filter, end-to-end inspection: timeline, routing, tools,
  RAG, transfers, errors, cost breakdown).
- Analytics (usage, outcomes, latency percentiles, cost/min, fallback rate).
- OpenTelemetry + Prometheus/Grafana + Sentry (or equivalent); full lifecycle events.
- Usage metering → billing inputs.
- Cost simulator (1/3/5/10-min × Telugu/Hindi/Indian English/mixed).
- Load/concurrency harness (1/5/10/25/50) recording CPU, memory, latency,
  provider rate-limit behaviour, failure rate.

**Exit criteria:** dashboard supports end-to-end inspection; failures produce
actionable logs/metrics/traces; usage meters billing and unit economics; the cost
simulator and load tests show the fleet at or below the INR target band.

**Dependencies:** R1–R3 emit the events/usage this consumes.

---

## Phase R5 — Commercial SaaS

**Goal:** Onboard and bill real clinics safely.

Deliverables:
- Plans + billing (monthly subscription + included minutes + per-minute overage,
  metered from `usage_events`); `subscriptions`, `invoices`.
- Workspace roles; customer onboarding; security center.
- Retention/deletion controls (recordings 90d, transcripts 1yr, memory until
  deleted) running on schedule.
- Production support + incident processes.
- Compliance checkpoint: India DPDP Act + SOC 2 readiness before production clinics.

**Exit criteria:** all MVP acceptance criteria met; regression suite covers
booking/FAQ/transfer/failure/ambiguous scenarios across languages; deploy +
rollback documented and tested; retention/deletion runs on schedule; fleet cost
within target.

**Dependencies:** all prior phases.

**Status (in progress):**
- ✅ Plans as configuration + subscriptions (ADR-0008); usage metered from
  completed calls into `usage_events`; immutable invoice generation (fee +
  overage). Billing API: plans / subscription / usage / invoices.
- ✅ Retention & deletion: scheduled purge (recordings 90d, transcripts 1yr) via
  `scripts/run_retention.py`, plus India-DPDP right-to-erasure endpoint.
- ✅ Workspace roles: member management (invite / role change / remove) with
  last-owner lockout guards.
- ⬜ Pending: payment-provider integration at the invoice boundary; production
  support/incident processes; SOC 2 readiness + DPDP compliance checkpoint before
  onboarding production clinics.

---

## External track (starts in R0)

India telephony provisioning — TRAI compliance and DLT registration for a
business number — has external lead time and must begin during R0 even though it
is first consumed in R1.

**Telephony adapter status:** the LiveKit telephony adapter is code-complete
behind a testable control-client seam (answer/play/hangup state machine, room
management), with the LiveKit SDK + WebRTC media loaded lazily for a live
deployment. It is unblocked in code; going live needs a provisioned SIP number +
LiveKit deployment credentials. Sarvam STT/TTS/LLM adapters are wired and
TTS/LLM are live-proven.
