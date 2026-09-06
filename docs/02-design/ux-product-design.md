# UX / Product Design — Screen Inventory

- **Related:** [`user-flows.md`](user-flows.md), [`design-system.md`](design-system.md),
  [`../01-product/prd.md`](../01-product/prd.md),
  [feature specs](../01-product/feature-specs/README.md)

This document defines the screen inventory for the VoiceOps control plane: what
each screen is for and its key content. It is downstream of the
[PRD](../01-product/prd.md) and stays consistent with the
[feature specs](../01-product/feature-specs/README.md).

## Design principle: screens render state, the backend owns rules

Every screen maps to one or more **API resources** and renders their state. UI
permissions and validation are **advisory only** — authorization, tenant
isolation, business logic, and cost/budget enforcement live in the backend
(FR-004; [ADR-0004](../04-decisions/ADR-0004-routing-hierarchy.md),
[ADR-0007](../04-decisions/ADR-0007-clean-rewrite.md)). A screen must never
implement a rule that belongs server-side.

## Screen inventory

| Screen | Purpose | Key content | Maps to |
|---|---|---|---|
| **Auth** | Sign up, sign in, and workspace selection. | Login/signup forms, workspace picker, invite acceptance. | Auth / `User`, `Organization` |
| **Overview** | The owner's daily front-desk summary, readable without training. | Greeting + status strip (receptionist active, languages, plan, missing phone number); four plain-language tiles (calls answered, appointments booked, handled without staff, spend vs target); "Needs your attention" (setup gaps, callbacks, failed calls, agent reviews); calls over time (stacked: AI / staff / failed); how calls ended; languages callers used; busiest hours (IST); what callers wanted (goals); recent calls; spend; all agents. Empty workspace shows a 4-step setup checklist; an empty period auto-widens to 30 days with a notice; a "How to read this" glossary is one click away. | `GET /v1/analytics/business` (+ `business`, `languages`, `hours`, `setup`, `plan`), `GET /v1/analytics/agents` |
| **Agents** | List and manage agents. | Agent list with status (Active/Draft/Paused/Failed), assigned number, quick actions. | `Agent`, `AgentVersion` |
| **Create Agent** | Guided wizard to create and deploy an agent. | Steps: identity/hours → goals → behaviour/escalation → language & voice → knowledge → tools → phone → review & deploy. | [`agent-builder.md`](../01-product/feature-specs/agent-builder.md) |
| **Agent Detail** | Operational control center for one agent. | Header with status, number, Test/Pause/Edit; tabs — Overview, Configuration, Workflow, Tools, Knowledge, Calls, Analytics. | `Agent`, `AgentVersion`, `Goal` |
| **Workflow Builder** | Define deterministic business logic visually. | Node canvas (Start, Greeting, Intent, Condition, Knowledge Search, Tool Call, Goal Check, Human Transfer, End); node config; versioning. | Workflow definition/version |
| **Knowledge** | Manage business information sources. | Source list, upload, ingestion status/errors, agent scoping. | [`knowledge-management.md`](../01-product/feature-specs/knowledge-management.md) |
| **Integrations** | Connect tools and external systems. | Tool cards (name, purpose, status, permissions, Test, logs); Calendar, Human Transfer, generic Webhook. | [`tools-integrations.md`](../01-product/feature-specs/tools-integrations.md) |
| **Phone Numbers** | Which numbers callers dial, and whether anyone answers them. | Header explains the model (one number, one agent); a summary line ("2 numbers in service · 1 answering calls"); a row per number with the number grouped for reading aloud (+91 11 4000 0000 / +91 98480 12345), provider and date added, a **live status derived from reality, not the status column** — a number attached to a draft or paused agent reads "Not answering" with the reason — an inline agent picker, and Release. Empty state explains what a number is for, how to get one, and offers a browser demo call instead. Adding validates E.164 client-side, can assign an agent in the same step, and a number already on the workspace is refused with an explanation (409) rather than a 500; re-adding a released number puts it back in service. | `GET/POST /v1/phone-numbers`, `POST /v1/phone-numbers/{id}/{assign,release}` |
| **Calls** | Monitor conversations. | Searchable/filterable call list; agent, caller, duration, outcome, cost. | [`calls-monitoring.md`](../01-product/feature-specs/calls-monitoring.md) |
| **Call Detail** | Inspect one call end-to-end. | Recording + transcript, per-turn timeline (routing strategy, tool calls, RAG, transfers, latency, errors), cost breakdown, outcome, language. | `Call`, `Event`, `cost_events` |
| **Analytics (Performance)** | Measure how fast the receptionist answers and why. | Time to first audio p50/p95 vs the 1 s target, share under 1 s, stage profile (transcript wait, model first token, tools, speech first byte, first clause), per-day series, results by worker configuration / agent / model / tool, slowest turns linking to calls. | `GET /v1/analytics/latency`, `turn.summary` + `call.config` events |
| **Billing** | What this period will be invoiced, and whether the plan still fits. | Header states the plan and period; "Estimated bill this period" = plan fee + overage, with the minute bundle as a progress bar (amber and the true share once it is exceeded) and the arithmetic spelled out (2,100 min × ₹7); "Cost to serve" carries the provider cost, cost per minute and the margin behind the plan (operator-facing, explicitly not charged to the tenant); plan cards compare like for like — price, per-included-minute rate, bundle, overage rate and **the total at this period's actual usage** — with "Best at this usage" and one sentence of guidance naming the cheapest plan and the saving; invoices table with the minutes each covered, and an empty state that says when invoices appear. Only the owner sees switch/close-period actions. | `GET /v1/billing/{plans,subscription,usage,invoices}` |
| **Settings** | Workspace and security controls. | Members/RBAC, API keys, audit log, data retention. | `Organization`, RBAC, audit, retention |
| **Test Call** | Validate an agent before/after deploy. | Launch a test conversation, see live transcript + routing + cost, no real caller. | Runtime session (ephemeral) |

## Cross-cutting UX rules

- **State coverage.** Every screen handles normal, **loading**, **empty**, and
  **error** states (shared definition of done in the
  [feature specs](../01-product/feature-specs/README.md)).
- **Error attribution.** Runtime errors identify the affected component —
  telephony, STT, LLM, TTS, tool, RAG, or database.
- **Safety.** Destructive actions, sensitive tools, and human escalation require
  explicit confirmation or policy controls; secrets and raw credentials are never
  shown.
- **India-language display.** Transcripts and content may be Telugu, Hindi, or
  code-mixed; see script-rendering guidance in [`design-system.md`](design-system.md)
  ([ADR-0001](../04-decisions/ADR-0001-language-scope.md)).

## Acceptance criteria

1. Every screen maps to a defined backend resource or configuration.
2. No screen implements authorization or business rules that belong in the backend.
3. A user can trace a call caller → agent → transcript → tools/RAG → outcome → cost
   across Calls and Call Detail.
4. Permission-restricted actions are hidden or blocked in the UI and enforced by
   the backend.
