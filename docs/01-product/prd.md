# VoiceOps — Product Requirements Document (v1.0)

- **Status:** Current (supersedes docs/_legacy PRD v0.1)
- **Date:** 2026-08-22
- **Related:** `vision.md`, `roadmap.md`, all ADRs in `04-decisions/`

This PRD is the product source of truth. Where it touches a decision, it defers
to the relevant ADR rather than restating it. It does not lock the product to a
single vendor beyond the defaults recorded in ADR-0002.

## 1. Summary

VoiceOps is a multi-tenant SaaS platform for creating and operating AI voice
agents for Indian businesses, launching with dental/medical clinics. Agents
handle inbound calls (and limited outbound reminders/callbacks) in Telugu, Hindi,
and Indian English including code-switching, complete deterministic business
actions, and hand off to humans when needed — at a fleet cost of ≤ INR 5/min.

## 2. Goals & non-goals

**Goals**
- Non-developers create production-ready voice agents through guided configuration.
- Reliable inbound calling in Indian languages with sub-second time-to-first-audio.
- Deterministic business actions via tools, permissions, and workflows.
- Full operational visibility: transcript, recording, outcome, latency, quality, cost.
- Strong multi-tenant isolation and auditable access (sensitive health data).
- Provider-agnostic STT/TTS/LLM/telephony.
- Fleet economics at or below the ADR-0003 cost band.

**Non-goals (MVP)**
- Training/pretraining a foundation model.
- Building a telecom carrier network or custom media infrastructure.
- Full enterprise SSO/SAML/SCIM as launch blockers.
- Full outbound campaign management at scale.
- Replacing a CRM/EHR/ERP.

## 3. Personas

Business Owner, Operations Manager, Technical Admin, Agency/Implementer,
Security Reviewer (see `vision.md` for needs and primary surfaces).

## 4. Core user journeys

- **Create & deploy an inbound agent:** account → workspace → template/blank →
  identity + hours → goals → language/voice/style → knowledge + policies → tools →
  escalation rules → assign number → test call → deploy versioned config → receive
  and monitor calls.
- **Monitor a call:** Calls → filter → open call → recording + transcript → routing
  path + tool calls → evaluation → cost → mark issue / improvement action.
- **Handle a failure:** detect → identify stage (telephony/STT/routing/LLM/tool/TTS)
  → inspect latency/error trace → determine impact → apply fix → regression → deploy
  new version.

## 5. Functional requirements

Numbering continues the tenancy → agent → knowledge → tools → telephony → calls →
billing grouping. "SHALL" is normative.

### 5.1 Workspace & tenancy
- FR-001 Isolate customer data by workspace/tenant (RLS backstop).
- FR-002 Support multiple users per workspace.
- FR-003 Record who created/changed/deployed/deleted agent configuration.
- FR-004 Enforce role-based permissions server-side.

### 5.2 Agent creation
- FR-010 Create an agent from a template or blank config.
- FR-011 Define name, purpose, business identity, operating hours.
- FR-012 Define one or more goals and expected outcomes.
- FR-013 Define behaviour, prohibited behaviour, escalation rules.
- FR-014 Configure per-language voice via a structured language → voice → provider
  mapping (ADR-0001, ADR-0002).
- FR-015 Configure response-length policy (default concise).
- FR-016 Version agent configuration; deployed versions are immutable and rollback-safe.

### 5.3 Language & conversation
- FR-020 Recognise and respond in Telugu, Hindi, Indian English, and code-switched speech.
- FR-021 Play a per-language spoken AI + recording disclosure before conversation.
- FR-022 Support barge-in (caller interruption) and prompt turn-taking.
- FR-023 Prefer concise spoken responses per the response-length policy.

### 5.4 Routing & runtime
- FR-030 Resolve each turn via the routing hierarchy (ADR-0004); record the strategy used.
- FR-031 Never send full conversation history to the LLM on every turn.
- FR-032 Never grant the LLM direct database access.
- FR-033 Meet TTFA < 800 ms target for normal responses (ADR-0006).

### 5.5 Knowledge (RAG)
- FR-040 Upload supported knowledge sources; index asynchronously; show status/errors.
- FR-041 Retrieve knowledge only when a relevance decision fires; cache repeats.
- FR-042 Scope retrieval to the correct tenant and agent.

### 5.6 Tools & actions
- FR-050 Maintain a tenant-scoped tool registry; each tool declares name, purpose,
  input/output schema, authorization, timeout, retry, idempotency, audit, cost policy.
- FR-051 Validate tool arguments and permissions server-side before execution (Tool Gateway).
- FR-052 Log every tool execution with timing, status, sanitized metadata.
- FR-053 High-risk actions require confirmation/human approval.

### 5.7 Telephony
- FR-060 Assign a phone number to an agent; show call status and direction.
- FR-061 Support human transfer and agent termination.
- FR-062 Handle provider failures without leaking internal errors to callers.

### 5.8 Calls & monitoring
- FR-070 Store call metadata, transcript, outcome, and cost subject to retention.
- FR-071 Filter/search calls; inspect a single call end-to-end.
- FR-072 Display agent, caller, duration, outcome, routing, tool usage, latency, cost, language.
- FR-073 Distinguish successful/failed/transferred/abandoned and configured outcomes.

### 5.9 Cost & billing
- FR-080 Maintain live per-call estimated cost by component (ADR-0003).
- FR-081 Enforce warning/hard/fallback budgets and runaway-behaviour guards.
- FR-082 Meter billable usage independent of provider implementation; price from config (ADR-0005).
- FR-083 Support plan limits and usage notifications.

## 6. Non-functional requirements

| Area | MVP target | Measurement |
|---|---|---|
| Voice latency | TTFA < 800 ms (normal turns) | Turn-end → first agent audio |
| Fleet cost | ≤ INR 5/min (target 3–4) | Recorded cost / connected minute |
| Availability | 99.5%+ initially | Monthly service availability |
| Tool latency | Most internal tools < 300 ms | P50/P95 tool duration |
| RAG latency | < 150 ms common retrievals | P50/P95 retrieval duration |
| Tenant isolation | Zero cross-tenant access | Automated authorization tests |
| Observability | 100% of calls correlated by IDs | Trace coverage |
| Scalability | Horizontal app scaling | Load/concurrency tests |

## 7. MVP acceptance criteria

1. A new workspace creates an agent via guided onboarding without code.
2. A deployed agent holds a two-way realtime conversation in Telugu, Hindi, and
   Indian English, including code-switching.
3. The agent answers configured questions grounded in approved knowledge.
4. The agent executes at least one business action through a validated tool.
5. The agent transfers to a human on configured conditions.
6. Every call creates a traceable, costed record with a final outcome.
7. Operators inspect transcript, recording, routing, tool calls, latency, and cost.
8. Tenant boundaries and roles are enforced by automated tests.
9. Core failures produce actionable logs/metrics/traces.
10. Usage is metered sufficiently for billing and unit economics.
11. The fleet meets the INR cost target in simulation and load tests.
12. A regression suite covers booking/FAQ/transfer/failure/ambiguous scenarios
    across the supported languages.
13. Production deploy and rollback are documented and tested.

## 8. Risks & dependencies

See `07-security/threat-risk-register.md` for the security risk register and
`10-business/unit-economics.md` for cost risk. Top product risks: Indian-language
speech quality, latency under load, provider pricing changes, telephony
registration lead time, and cross-tenant leakage (Critical).
